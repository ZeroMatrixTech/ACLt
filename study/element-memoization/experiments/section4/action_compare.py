# SPDX-License-Identifier: Apache-2.0
"""Requote each batch and compare paired costs. No pricing from outcomes."""

from collections import Counter
from itertools import chain
from pathlib import Path
import sys

from action_bound import Bound, Inline
from action_streams import cases, reserve, sources
from action_table import Actions, MODES
from action_work import FIELDS
from batch import decide
from before import key
from prep_compare import build, charges, outcome, signature
from prep_held import Installed, VOLATILE
from prep_report import POLICIES, records
from prep_streams import check_binding, holdout, parts, streams
from preparation import Preparation, WORD, fresh, snapshot
from targets import by_minimum

HERE = Path(__file__).parent
CURRENT = (*MODES, "bound", "inline", "static_bound", "static_inline")
OUTPUT = ("fresh", *POLICIES, "held", *CURRENT, "static", "static_span", "early",
          "span_move", "bound_move", "inline_move", "inline_wide", "inline_unit",
          "before_table")


def quote(b):
    # Capture the exact bill at the boundary, before building any table.
    first = []

    def builder(floor, sub, tail, summary, c):
        first.append((floor, c.copy()))
        return by_minimum(floor, sub, tail, summary, c)

    plan = decide(b.count, b.bits, b.shape, base_only=False, builder=builder)
    assert len(first) == int(plan.path == "dispatch")
    floor, cost = first[0] if first else (0, plan.costs.copy())
    return plan, floor, cost


def data(j, name, extra):
    stem = "reserve" if extra else "work"
    return read_blocks(HERE / f"actions-{stem}-{name}.log", sources(j, extra))


def read_blocks(path, inputs):
    lines = path.read_text().splitlines()
    header = ["first", "n", "depth", "hits", "path", *FIELDS, "binding"]
    if not lines or lines[0].split() != header:
        raise ValueError(f"{path}: expected work log with full bindings, regenerate it")
    blocks = {}
    expected = (part for b in chain.from_iterable(inputs) for part in parts(b))
    for line, b in zip(lines[1:], expected, strict=True):
        first, n, depth, hits, arm, *values, recorded = line.split()
        ref = fresh(b.count, b.bits, b.shape)
        if (b.first in blocks or b.count != 128 or arm != ref.path or
                tuple(map(int, (first, n, depth, hits))) != (b.first, 128, b.shape[0], sum(b.bits))):
            raise ValueError(f"{path}: unexpected or duplicate block at {b.first}")
        check_binding(b, ref, recorded)
        costs = dict(zip(FIELDS, map(int, values), strict=True))
        # Never retain mutable request bits as evidence of what the log priced.
        blocks[b.first] = recorded, Counter(costs)
    return blocks


def downstream(b, plan, blocks, old, setup, fees):
    if old is not None:
        check_binding(b, plan, old.get("binding"))
        assert (old["first"], old["n"], old["depth"], old["hits"], old["path"]) == (
            b.first, b.count, b.shape[0], sum(b.bits), plan.path)
        assert setup == old["fresh"] and old["install"] == fees[2]
        return Counter({k: old[k] for k in FIELDS})
    c = Counter()
    for part in parts(b):
        recorded, piece = blocks[part.first]
        check_binding(part, plan, recorded)
        c.update(piece)
    c["static"] += setup + fees[0]
    c["early"] += setup + fees[1]
    return c


def check_entries(entries, b, ref):
    # The per-task ledger is replayed once per common schedule. Exercise
    # every installation on the first input, including a real warm hit.
    costs = {}
    answer = None
    for name, state in entries.items():
        path, g, c = state.begin(b)
        costs[name] = c
        assert path == ref.path
        if path != "dispatch":
            assert (path, g and g.summary) == outcome(ref)
            continue
        assert key(g) == key(ref.gate)
        result = g.run(b.first, b.bits, b.shape)
        if isinstance(result[1], dict):
            check = g.receipt, result
        else:
            assert not result[1].pending
            check = g.receipt, signature(result[0]), result[2]
        if answer is None:
            answer = check
        assert answer == check
        state.finish(c)
        assert set(vars(g)).isdisjoint(VOLATILE)
        if name != "held":
            assert g.summary is None
    return costs


def run(label, inputs, bank, blocks, archive):
    controls = {m: Preparation(m) for m in POLICIES}
    caches = {m: Actions(m) for m in MODES}
    entries = {"held": Installed(), "bound": Bound(), "static_bound": Bound(bank),
               "inline": Inline(), "static_inline": Inline(bank)}
    states = {**controls, **caches, **entries}
    for i, b in enumerate(inputs):
        ref, floor, prefix = quote(b)
        old = prev = None
        if archive is not None:
            old, prev = next(archive)
            check_binding(b, ref, prev.get("binding"))
            assert old["stream"] == prev["stream"] == label
            assert old["batch"] == prev["batch"] == i
        fees = charges(b.shape, ref)
        setup = ref.costs.total()
        work = downstream(b, ref, blocks, old, setup, fees)
        cost = {}
        for m, state in chain(controls.items(), caches.items()):
            r = state.prepare(b.count, b.bits, b.shape)
            assert outcome(r) == outcome(ref)
            cost[m] = r.costs
        cost.update(check_entries(entries, b, ref))
        for m in CURRENT:
            # Includes all repeated quotes up to the first qualifying size.
            assert all(cost[m][k] == v for k, v in prefix.items())
        if i + 1 == len(inputs):
            for m, state in states.items():
                cost[m].update(state.close())
        if label.startswith("fixed"):
            # Only the previous two identity shortcuts freeze the stream.
            for m in ("exact", "held"):
                if not i:
                    cost[m]["copy"] += snapshot(len(b.bits))
                if i + 1 == len(inputs):
                    cost[m]["close"] += WORD
        if old is not None:
            assert all(cost[m].total() == old[m] for m in POLICIES)
            assert cost["held"].total() == prev["total"]

        common = work["other"] + work["control"] + work["after"]
        static = work["static"] - setup - fees[0]
        net = {m: common + fees[2] + cost[m].total() for m in (*POLICIES, *MODES)}
        net.update(fresh=common+setup+fees[2], static=work["static"], early=work["early"],
                   held=common+cost["held"].total(), bound=common+cost["bound"].total(),
                   inline=common+cost["inline"].total(),
                   static_span=static+fees[0]+cost["span"].total(),
                   static_bound=static+cost["static_bound"].total(),
                   static_inline=static+cost["static_inline"].total(),
                   before_table=common+prefix.total())
        net.update(span_move=net["span"]+work["replace"],
                   bound_move=net["bound"]+work["replace"],
                   inline_move=net["inline"]+work["replace"],
                   inline_wide=net["inline"]+work["wide"],
                   inline_unit=net["inline"]+work["unit"])
        visible = dict(first=b.first, n=b.count, hits=sum(b.bits), floor=floor,
                       plain=work["plain"], starts=work["starts"], body=common,
                       quote=prefix.total(), build=setup-prefix.total(), install=fees[2],
                       move=work["replace"])
        yield visible, net, {m: c-prefix for m, c in cost.items() if m not in (*POLICIES, "held")}


def compare(j):
    name = "single" if j == 1 else "tall"
    blocks = data(j, name, False)
    extra = data(j, name, True)
    assert blocks.keys().isdisjoint(extra)
    blocks.update(extra)
    bank = build()
    previous = zip(chain(records("work-"+name), records("new-"+name)),
                   records("held-"+name), strict=True)
    total = items = 0
    for suite in (streams, holdout, cases, reserve):
        for label, inputs in suite(j):
            archive = previous if suite in (streams, holdout) else None
            rows = list(run(label, inputs, bank, blocks, archive))
            total += len(rows)
            items += sum(b.count for b in inputs)
            print("net", label, len(rows), *(f"{k}={sum(v[k] for v, _, _ in rows)}"
                  for k in ("n", "plain", "starts", "body", "quote", "build", "install", "move")),
                  *(f"{m}={sum(r[m]<0 for _, r, _ in rows)}/{sum(r[m] for _, r, _ in rows)}"
                    for m in OUTPUT), flush=True)
            for m in CURRENT:
                fees = Counter()
                for _, _, c in rows:
                    fees.update(c[m])
                hits = sum(bool(c[m]["restore"]) for _, _, c in rows)
                builds = sum(bool(c[m]["rebuild"] or c[m]["compute"]) for _, _, c in rows)
                assert hits + builds == sum(bool(v["floor"]) for v, _, _ in rows)
                print("fee", label, m, "hit", hits, "miss", builds, "total", fees.total(),
                      *(f"{k}={v}" for k, v in sorted(fees.items())))
            if label in ("up128", "up256", "grid", "distinct", "budget", "last_bit"):
                modes = ("fresh", "last", "index", "held", *MODES, "bound", "inline")
                for v, r, c in rows:
                    print("batch", label, *(f"{k}={v[k]}" for k in (
                        "first", "n", "hits", "floor", "quote", "build", "install", "body")),
                        *(f"{m}={r[m]}" for m in modes),
                        "reuse", *(m for m in (*MODES, "inline") if c[m]["restore"]))
    assert next(previous, None) is None
    print(name, "batches", total, "items", items)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B action_compare.py single|tall")
    compare(1 if sys.argv[1] == "single" else 3)
