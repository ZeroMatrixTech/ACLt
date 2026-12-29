# SPDX-License-Identifier: Apache-2.0
"""Check all short tables and the current quote even when an entry survives."""

from collections import Counter
from itertools import product
from unittest.mock import patch
import sys

import _tail_source
import batch
from action_bound import Bound, Inline
from action_compare import quote
from action_streams import reserve
from action_table import Actions, MODES
from before import key
from cutoff import specialize
from native import One
from prep_compare import charges, fresh, outcome, signature
from prep_held import VOLATILE
from prep_streams import ALT, Batch, SHAPES
from root_arms import attach
from targets import by_minimum


def tables():
    pairs = changes = 0
    for depth, outer in product(range(2, 6), range(5)):
        sub, tail = (1 << (depth-1))-1, (1 << outer)-1
        floors = range(3, 2*sub+2)
        ref = {f: key(by_minimum(f, sub, tail, (100, 50), Counter()).gate)[1:]
               for f in floors}
        for a, b in product(floors, repeat=2):
            pairs += 1
            same = ref[a] == ref[b]
            changes += a != b and same
            for mode in MODES:
                state = Actions(mode)
                first = state(a, sub, tail, (100, 50), Counter())
                assert key(first.gate) == ((100, 50), *ref[a])
                first.gate.zero = -1  # Live return values never own stored fields.
                if mode == "span":
                    low, high, _ = state.slot
                    assert (low < b <= high) == same
                second = state(b, sub, tail, (101, 51), Counter())
                assert key(second.gate) == ((101, 51), *ref[b])
                hit = {"row": a == b, "bank": a == b, "span": same, "direct": False}
                assert bool(second.costs["restore"]) == hit[mode]
                assert state.close()["close"] and state.slot is state.shape is None
    print("depth 2..5 outer 0..4 ordered pairs", pairs, "same actions across floors", changes)


def prices():
    trace = []
    original = batch.quote

    def observe(ops, summary, c):
        price = original(ops, summary, c)
        trace.append((ops, summary, price))
        return price

    states = [Actions(m) for m in MODES]
    entries = [Inline(), Bound()]
    calls = comparisons = 0
    paths = set()
    with patch.object(batch, "quote", observe):
        def step(n, bits, shape):
            nonlocal calls, comparisons
            trace.clear()
            plan, _, paid = quote(Batch(0, n, shape, bits))
            expected = list(trace)
            paths.add(plan.path)
            for state in states:
                trace.clear()
                p = state.prepare(n, bits, shape)
                assert outcome(p) == outcome(plan) and trace == expected
                assert all(p.costs[k] == v for k, v in paid.items())
                calls += len(trace)
                comparisons += 1
            for state in entries:
                trace.clear()
                path, g, c = state.begin(Batch(0, n, shape, bits))
                assert trace == expected and path == plan.path
                assert all(c[k] == v for k, v in paid.items())
                if path == "dispatch":
                    assert key(g) == key(plan.gate)
                    g.run(0, bits, shape)
                    state.finish(c)
                elif g is not None:
                    assert g.summary == plan.gate.summary
                calls += len(trace)
                comparisons += 1

        bits = list(ALT)
        for j, n in product((1, 3), (58, 59, 113, 114, 128)):
            for h in range(101):
                bits[:] = [True]*h + [False]*(100-h)
                step(n, bits, SHAPES[j])
        fixed = tuple(ALT)
        for record in (fixed, fixed, fixed[::-1], fixed[:-1], fixed+(True,)):
            step(256, record, SHAPES[1])
    for entry in entries:
        entry.close()
    assert paths == {"plain-small", "plain-price", "plain-entry", "whole", "dispatch"}
    for state in states:
        state.close()
        for shape in ((3, 1, True), (3, 2, True), (4, 2, True)):
            result = state.prepare(256, ALT, shape)
            assert not result.costs["restore"]
            assert outcome(result) == outcome(fresh(256, ALT, shape))
            if shape[1] == 2 and state.mode != "direct":
                assert result.costs["invalidate"]
        try:
            state.prepare(128, ALT, SHAPES[0])
        except ValueError:
            pass
        else:
            raise AssertionError("mixed form accepted")
        state.close()
    print("current decisions", comparisons, "individual quote calls checked", calls, *sorted(paths))


def check_payload(b, ref, state, g, c):
    n, bits, starts = b.count, b.bits, 0
    control = attach(One(ref.gate), specialize(b.shape, ref.gate)[0], _tail_source)
    for i in range(b.first, b.first+n):
        result, expected = g.run(i, bits, b.shape), control.run(i, bits, b.shape)
        assert g.bits is bits and g.receipt == control.receipt and g.costs == control.costs
        if isinstance(result[1], dict):
            assert result == expected
        else:
            root, builder, out = result
            assert not builder.pending and root.occ == builder._next_occ-1
            assert signature(root) == signature(expected[0]) and builder.costs == expected[1].costs
            assert out == expected[2]
            starts += 1
    state.finish(c)
    assert g.summary is None and set(vars(g)).isdisjoint(VOLATILE)
    return starts


def full(j):
    for label, inputs in reserve(j):
        if inputs[0].count != 256:
            continue
        state = Inline()
        starts = warm = tasks = fee = 0
        for b in inputs:
            ref = fresh(b.count, b.bits, b.shape)
            path, g, c = state.begin(b)
            assert path == ref.path
            if path == "dispatch":
                assert key(g) == key(ref.gate)
                starts += check_payload(b, ref, state, g, c)
                warm += bool(c["refresh"])
                tasks += b.count
            else:
                assert g is None
            fee += c.total()
        fee += state.close().total()
        print(label, "dispatched tasks", tasks, "starts", starts, "warm", warm, "bill", fee,
              flush=True)


def live(impl):
    state = impl()
    bits = list(ALT)
    previous = None
    starts = warm = tasks = 0
    # Mutate one list. Include adjacent interval edges, changed possible
    # alone, a non-dispatch between equal tables and a different shape.
    for j, h, n in ((3, 29, 128), (3, 30, 128), (3, 31, 128), (3, 33, 128),
                    (3, 35, 128), (3, 36, 128), (3, 40, 128), (3, 45, 128),
                    (3, 50, 128), (3, 54, 128), (3, 73, 128), (1, 45, 128),
                    (1, 50, 128), (1, 51, 128), (1, 53, 128), (1, 54, 128),
                    (1, 54, 59), (1, 54, 128), (1, 73, 128), (1, 50, 58)):
        bits[:] = ALT if h == 50 else [False]*(100-h) + [True]*h
        b = Batch(2_900_000, n, SHAPES[j], bits)
        ref = fresh(n, bits, b.shape)
        path, g, c = state.begin(b)
        assert path == ref.path
        if path != "dispatch":
            if impl is Bound:
                assert state.owner is state.g is None and c["release"]
                previous = None
            else:
                assert state.slot[4].summary is None and not c["lookup"]
            continue
        assert key(g) == key(ref.gate) and g.summary == (100, h)
        current = b.shape, key(ref.gate)[1:]
        hit = previous == current
        assert bool(c["refresh"]) == hit and bool(c["install"]) != hit
        warm += hit
        previous = current
        starts += check_payload(b, ref, state, g, c)
        tasks += n
    state.close()
    if impl is Bound:
        assert state.owner is state.g is state.core.slot is None
    else:
        assert state.shape is state.slot is None
    print(impl.__name__, "live tasks", tasks, "starts", starts, "warm installations", warm)


def bill(j):
    b = Batch(2_900_000, 128, SHAPES[j], ALT)
    base, _, prefix = quote(b)
    fee = charges(b.shape, base)[2]
    print("depth", b.shape[0], "prefix", prefix.total(), "table", base.costs.total()-prefix.total(),
          "install", fee, "including installation: cold warm close")
    for mode in (*MODES, "bound", "inline"):
        state = Actions(mode) if mode in MODES else {"inline": Inline, "bound": Bound}[mode]()
        paid = []
        for _ in range(2):
            if mode not in MODES:
                _, g, c = state.begin(b)
                g.run(b.first, b.bits, b.shape)
                state.finish(c)
            else:
                c = state.prepare(b.count, b.bits, b.shape).costs
                c["install"] += fee
            paid.append(c.total())
        print(mode, *paid, state.close().total())


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["single"], ["tall"]):
        sys.exit("python3 -B action_checks.py [single|tall]")
    if len(sys.argv) == 2:
        full(1 if sys.argv[1] == "single" else 3)
        sys.exit(0)
    tables()
    prices()
    live(Bound)
    live(Inline)
    bill(1)
    bill(3)
