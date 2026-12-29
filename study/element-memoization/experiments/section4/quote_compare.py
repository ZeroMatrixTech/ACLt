# SPDX-License-Identifier: Apache-2.0
"""Change quotation alone. Reuse a downstream ledger only after checking the route."""

from collections import Counter
from itertools import chain
import sys

from action_bound import Inline
from action_compare import HERE, build, data, read_blocks, run
from action_streams import cases, reserve
from action_table import Actions
from batch import decide, quote
from before import key
from prep_compare import outcome
from prep_report import records
from prep_streams import holdout, streams
from quote_inputs import samples, sources
from quote_structure import ORIGINAL, PRICERS, Scalar
from targets import by_minimum

ARMS = (*PRICERS, "local")
OUTPUT = ("fresh", "exact", "last", "index", "held", "bank", "inline", "static_inline",
          *ARMS, *("inline_" + k for k in ARMS), "bank_scalar", "static_inline_scalar",
          "scalar_wide", "scalar_move", "scalar_unit", "free_quotes", "scan_only")


def traced(b, pricer=None):
    """Test observer only. Include failed quotations and the selected floor."""
    calls = []
    floor = []

    def observe(ops, summary, c):
        price = (quote if pricer is None else pricer)(ops, summary, c)
        calls.append((ops, summary, price))
        return price

    def builder(size, sub, tail, summary, c):
        floor.append(size)
        return by_minimum(size, sub, tail, summary, c)

    p = decide(b.count, b.bits, b.shape, base_only=False, builder=builder, pricer=observe)
    if pricer is not None:
        pricer.account(p.costs)
    return p, calls, floor


def bill(c):
    return Counter({k: v for k, v in c.items() if k in ORIGINAL or k.startswith("q_")})


def measured(inputs, rows):
    states = {m: cls() for m, cls in PRICERS.items()}
    active, slots = Inline(), Actions("bank")
    immediate, stored = Scalar(), Scalar()
    for i, (b, (info, old, action_fees)) in enumerate(zip(inputs, rows, strict=True)):
        final = i == len(inputs)-1
        ref, calls, floor = traced(b)
        assert info["floor"] == (floor[0] if floor else 0)
        assert ref.costs.total() == info["quote"] + info["build"]
        fixed = ref.costs - bill(ref.costs)
        charges = {"original": bill(ref.costs)}
        net = dict(old)
        for m in ARMS:
            q = Scalar() if m == "local" else states[m]
            trial, check, threshold = traced(b, q)
            assert calls == check and threshold == floor and outcome(trial) == outcome(ref)
            if final or m == "local":
                trial.costs.update(q.close())
            charges[m] = bill(trial.costs)
            assert trial.costs - charges[m] == fixed
            delta = charges[m].total() - charges["original"].total()
            net[m] = old["fresh"] + delta
            net["inline_" + m] = old["inline"] + delta

        # Independently execute both real combined entry points. The accounting
        # below includes setup, closing, and all non-dispatch batches.
        path, g, c = active.begin(b, pricer=immediate)
        immediate.account(c)
        assert path == ref.path
        if path == "dispatch":
            assert key(g) == key(ref.gate)
            result = g.run(b.first, b.bits, b.shape)
            assert g.bits is b.bits
            if not isinstance(result[1], dict):
                assert not result[1].pending
            active.finish(c)
            assert g.summary is None
        else:
            assert (path, g and g.summary) == outcome(ref)
        d = slots.prepare(b.count, b.bits, b.shape, pricer=stored)
        stored.account(d.costs)
        assert outcome(d) == outcome(ref)
        if final:
            c.update(active.close())
            c.update(immediate.close())
            d.costs.update(slots.close())
            d.costs.update(stored.close())
        for name, costs in (("inline", c), ("bank", d.costs)):
            assert bill(costs) == charges["scalar"]
            assert costs.total() == (info["quote"] - charges["original"].total()
                                     + charges["scalar"].total() + action_fees[name].total())
        net["bank_scalar"] = info["body"] + d.costs.total() + info["install"]
        change = charges["scalar"].total() - charges["original"].total()
        assert net["bank_scalar"] == old["bank"] + change
        assert net["inline_scalar"] == info["body"] + c.total()
        for m in ("wide", "move", "unit"):
            net["scalar_" + m] = old["inline_" + m] + change
        net["static_inline_scalar"] = old["static_inline"] + change
        net["free_quotes"] = old["inline"] - charges["original"].total()
        net["scan_only"] = info["body"] + ref.costs["record"]
        info.update(calls=len(calls), record=ref.costs["record"], inline_fee=c.total())
        yield info, net, charges


def compare(j):
    name = "single" if j == 1 else "tall"
    blocks = data(j, name, False)
    for extra in (data(j, name, True), read_blocks(HERE / f"quotes-work-{name}.log", sources(j))):
        assert blocks.keys().isdisjoint(extra)
        blocks.update(extra)
    bank = build()
    previous = zip(chain(records("work-"+name), records("new-"+name)),
                   records("held-"+name), strict=True)
    reference = {p[1]: dict(t.split("=") for t in p[3:]) for p in
                 (line.split() for line in (HERE / f"actions-compare-{name}.log").read_text().splitlines())
                 if p[0] == "net"}
    seen = set()
    count = items = 0
    for suite in (streams, holdout, cases, reserve, samples):
        for label, inputs in suite(j):
            assert label not in seen
            seen.add(label)
            archive = previous if suite in (streams, holdout) else None
            previous_rows = run(label, inputs, bank, blocks, archive)
            rows = list(measured(inputs, previous_rows))
            count += len(rows)
            items += sum(b.count for b in inputs)
            totals = {k: sum(v[k] for v, _, _ in rows)
                      for k in ("n", "plain", "starts", "body", "record", "calls", "inline_fee")}
            for m in OUTPUT:
                totals[m] = f"{sum(r[m]<0 for _, r, _ in rows)}/{sum(r[m] for _, r, _ in rows)}"
            if suite is not samples:
                original = reference.pop(label)
                assert all(str(totals[k]) == v for k, v in original.items() if k in totals)
            print("net", label, len(rows), *(f"{k}={v}" for k, v in totals.items()), flush=True)
            for m in ("original", *ARMS):
                fees = Counter()
                for _, _, account in rows:
                    fees.update(account[m])
                print("fee", label, m, fees.total(), *(f"{k}={v}" for k, v in sorted(fees.items())))
            if label in ("forward128", "forward256", "budget", "block0_256"):
                for info, net, charges in rows:
                    print("batch", label, *(f"{k}={info[k]}" for k in (
                        "first", "n", "hits", "floor", "calls", "record", "body", "inline_fee")),
                        *(f"q_{m}={x.total()}" for m, x in charges.items()),
                        *(f"{k}={net[k]}" for k in ("fresh", "inline", "inline_scalar", "bank_scalar")))
    assert not reference and next(previous, None) is None
    print(name, "batches", count, "items", items)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B quote_compare.py single|tall")
    compare(1 if sys.argv[1] == "single" else 3)
