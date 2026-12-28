# SPDX-License-Identifier: Apache-2.0
"""Check archived paired work and timing logs without loading the C extension."""

from collections import Counter, defaultdict
from itertools import chain
from pathlib import Path
from statistics import median
import sys

from prep_streams import check_binding, holdout, long_runs, streams
from preparation import Preparation, U, WORD, fresh, snapshot
from root_summary import ledger

HERE = Path(__file__).parent
POLICIES = ("exact", "last", "index")
FIELDS = ("static", "early", "fresh", *POLICIES, "held", "static_last", "early_last", "static_held",
          "plain_move", "fresh_move", "last_move", "index_move", "held_move",
          "last_wide", "held_wide", "held_unit")


def records(name):
    lines = (HERE / ("prep-" + name + ".log")).read_text().splitlines()
    fields = lines[0].split() if lines else []
    if fields[-1:] != ["binding"]:
        raise ValueError(f"{name}: expected full batch bindings, regenerate the log")
    for line in lines[1:]:
        yield {k: v if k in ("stream", "path", "binding") else int(v)
               for k, v in zip(fields, line.split(), strict=True)}


def bill(batch, label, i, size, caches, row):
    fresh_route = fresh(batch.count, batch.bits, batch.shape)
    check_binding(batch, fresh_route, row["binding"])
    assert (row["first"], row["n"], row["depth"], row["hits"], row["path"]) == (
        batch.first, batch.count, batch.shape[0], sum(batch.bits), fresh_route.path)
    out = {"fresh": fresh_route.costs}
    for mode, state in caches.items():
        plan = state.prepare(batch.count, batch.bits, batch.shape)
        check_binding(batch, plan, row["binding"])
        c = out[mode] = plan.costs
        if mode == "exact" and label.startswith("fixed"):
            if not i:
                c["copy"] += snapshot(len(batch.bits))
            if i == size-1:
                c["close"] += WORD
        if i == size-1:
            c.update(state.close())
    for arm, c in out.items():
        assert row[arm] == c.total()
    return out


def series(j):
    name = "single" if j == 1 else "tall"
    jobs = chain(records("work-" + name), records("new-" + name))
    held = records("held-" + name)
    reference = {}
    for label, inputs in chain(streams(j), holdout(j)):
        caches = {mode: Preparation(mode) for mode in POLICIES}
        costs = defaultdict(Counter)
        rows = []
        for i, b in enumerate(inputs):
            r, h = next(jobs), next(held)
            assert r["stream"] == h["stream"] == label and r["batch"] == h["batch"] == i
            paid = bill(b, label, i, len(inputs), caches, r)
            if h["binding"] != r["binding"]:
                raise ValueError(f"held record mismatch at {label} batch {i}")
            path = r["path"]
            for arm, c in paid.items():
                costs[arm].update(c)
            assert h["total"] == sum(h[k] for k in (
                "install", "probe", "retain", "clear", "release", "other"))
            if path == "dispatch":
                assert r["starts"] == h["starts"] and h["install"] in (0, r["install"])
            else:
                assert not r["install"] and not h["install"]
            common = r["after"] + r["other"] + r["control"]
            diff = r["last"] - r["fresh"]
            net = {k: common + r["install"] + c.total() for k, c in paid.items()}
            net.update(held=common + h["total"], static=r["static"], early=r["early"],
                       static_last=r["static"] + diff, early_last=r["early"] + diff,
                       plain_move=r["replace"], plain=r["plain"], body=common,
                       count=r["n"], starts=r["starts"], hits=r["hits"])
            # Same binding lifetime for static. Omit the native configuration
            # on installs and clear Stream's extra audit field on every use.
            if path == "dispatch":
                native_only = 2 * (U.local_op(3) + U.local_op(4))
                common_static = r["static"] - r["fresh"] - r["install"] + native_only
                net["static_held"] = (common_static + h["total"] + 2 * WORD
                                      - (native_only if h["install"] else 0))
            else:
                net["static_held"] = net["held"]
            for k in ("fresh", "last", "index", "held"):
                net[k + "_move"] = net[k] + r["replace"]
            for k in ("last", "held"):
                net[k + "_wide"] = net[k] + r["wide"]
            net["held_unit"] = net["held"] + r["unit"]
            rows.append(net)
            for mode in POLICIES:
                costs[mode + "_events"].update(hit=bool(paid[mode]["restore"]),
                    miss=bool(paid[mode]["build"]), invalid=bool(paid[mode]["invalidate"]))
            costs["held"].update({k: v for k, v in h.items()
                                  if k not in ("stream", "batch", "starts", "binding")})
        if label.startswith(("alt", "fixed", "reverse")) or label == "shuffle":
            family = "new" if label.startswith("fixed_new") else "initial"
            totals = tuple(sum(r[k] for r in rows) for k in
                           ("plain", "starts", "body", "count", "plain_move"))
            assert reference.setdefault(family, totals) == totals
        yield label, rows, costs
    assert next(jobs, None) is next(held, None) is None


def long_records(j):
    # Reprice only freshly reproduced, fully bound work. Root totals serve
    # as a cross-check, never as the source for a new input.
    name = "single" if j == 1 else "tall"
    (label, inputs), = long_runs(j)
    prior = ledger()
    caches = {m: Preparation(m) for m in POLICIES}
    for i, (b, r) in enumerate(zip(inputs, records("long-" + name), strict=True)):
        assert (r["stream"], r["batch"]) == (label, i)
        bill(b, label, i, len(inputs), caches, r)
        total = r["fresh"] + r["install"] + r["other"] + r["control"] + r["after"]
        assert total == prior[b.first, b.count, sum(b.bits)]["fused"]
        yield b, r, total


def archived(j):
    for b, r, total in long_records(j):
        print("archive", b.first, "fresh", total,
              *(f"{m}={total+r[m]-r['fresh']}" for m in POLICIES))


def timing(name, source):
    groups = defaultdict(list)
    lines = (HERE / f"prep-{source}-{name}.log").read_text().splitlines()
    if source == "cpu":
        cc, = [float(line.split()[-1]) for line in (HERE / "prep-build.log").read_text().splitlines()
               if line.startswith("_tail_source ")]
        native_ms = cc + int(lines[1].split()[1]) / 1e6
        static_ms = int(lines[2].split()[1]) / 1e6
    for line in lines:
        if line.startswith(("python ", "import ", "static ")):
            continue
        label, batches, tasks, times, *pairs = line.split()
        groups[label, batches, tasks, times].append(
            {k: int(v)/int(times)/1e6 for k, v in (s.split("=") for s in pairs)})
    assert len(groups) == {"cpu": 6, "setup": 17, "timed": 5}[source]
    for (label, batches, tasks, times), trials in groups.items():
        a, b, c, d = trials
        if source == "timed":
            assert all(list(t) == list(a)[i:]+list(a)[:i] for i, t in enumerate(trials))
        else:
            assert list(a) == list(b)[::-1] and list(c) == list(d)[::-1]
            assert list(c) == list(a)[len(a)//2:] + list(a)[:len(a)//2]
        print(source, name, label, batches, tasks, "median_ms",
              *(f"{k}={median(t[k] for t in trials):.3f}" for k in a),
              "faster_than_fresh",
              *(f"{k}={sum(t[k]<t['fresh'] for t in trials)}/4" for k in a if k != "fresh"))
        if source == "cpu":
            print("with_build_ms", name, label,
                  *(f"{k}={median(t[k] for t in trials)+fee:.3f}" for k, fee in
                    (("recursive", 0), ("static", static_ms), ("fresh", native_ms),
                     ("last", native_ms), ("index", native_ms))))
        if source != "setup":
            print("faster_than_plain", source, name, label,
                  *(f"{k}={sum(t[k]<t['recursive'] for t in trials)}/4"
                    for k in a if k != "recursive"))


def report():
    for j, name in ((1, "single"), (3, "tall")):
        archived(j)
        for label, rows, costs in series(j):
            print("net", name, label, len(rows),
                  *(f"{k}={sum(r[k] for r in rows)}" for k in ("count", "plain", "starts", "body")),
                  *(f"{k}={sum(r[k]<0 for r in rows)}/{sum(r[k] for r in rows)}" for k in FIELDS))
            for mode in (*POLICIES, "held"):
                print("bill", name, label, mode,
                      *(f"{k}={v}" for k, v in sorted(costs[mode + "_events"].items())),
                      *(f"{k}={v}" for k, v in sorted(costs[mode].items())))
            if label == "grid":
                for r in rows:
                    print("grid", name, *(f"{k}={r[k]}" for k in (
                        "hits", "fresh", "exact", "last", "index", "held")))
        for source in ("setup", "cpu", "timed"):
            timing(name, source)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    report()
