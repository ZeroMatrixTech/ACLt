# SPDX-License-Identifier: Apache-2.0
"""Differential checks against actual singleton scoring and the live producer."""

from collections import Counter
from itertools import product
import sys
from unittest.mock import patch

import quote_structure as qs
from action_bound import Inline
from action_checks import check_payload
from batch import Size, bill_literal, quote, score_literal
from before import key
from cutoff import SHAPES
from prep_compare import fresh, outcome
from prep_streams import Batch
from preflight import Receipt
from quote_compare import traced
from quote_inputs import samples


def prices():
    expected = None
    parts = None
    falls = quotes = ties = zeros = 0
    original = qs.remaining

    def observe(ops, hits, saved, rewrite, fixed, costs):
        nonlocal falls
        assert expected[0].adopt >= 0 and len(expected) == 2
        second = expected[1]
        assert second.timing == "first" and second.checks == second.reads == hits
        assert second.rewrite == rewrite
        assert second.run_delta == ((1+hits)*qs.WORD + int(hits>0)*(ops+2*qs.WORD) - saved)
        falls += 1
        return original(ops, hits, saved, rewrite, fixed, costs)

    with patch.object(qs, "remaining", observe):
        for cls in qs.PRICERS.values():
            for initial in (0, 100):
                q = cls()
                first = q(7, (100, initial), Counter())
                assert first == quote(7, (100, initial), Counter())
                if isinstance(q, qs.Common):
                    if parts is None:
                        parts = q.parts
                    assert parts == q.parts
                for ops, hits in product((*range(3, 32), 63), range(101)):
                    ref = score_literal({0: Size(ops)}, 2*ops+1, (100, hits), Receipt({}), Counter())
                    expected = ref.plans
                    baseline = bill_literal(2*ops+1, ref, Counter())
                    before = falls
                    c = Counter()
                    price = q(ops, (100, hits), c)
                    assert price == baseline
                    if isinstance(q, qs.Common):
                        assert q.parts == parts
                        assert falls - before == int(expected[0].adopt >= 0)
                        assert bool(c["q_loop"]) == (ref.chosen is None)
                    ties += expected[0].adopt == 0
                    zeros += price == 0
                    quotes += 1
                assert q.close()["q_close"] > 0
                if isinstance(q, qs.Common):
                    assert q.parts is None
                if isinstance(q, qs.Columns):
                    assert not q.slots
    assert ties and zeros
    print("constant fields", *parts, "quotes", quotes, "first-use continuations", falls,
          "entry ties", ties, "price ties", zeros)


def decisions():
    paths = set()
    count = calls = 0
    for cls in qs.PRICERS.values():
        q = cls()
        bits = []
        # Mutate one list. Exercise every count on both budget boundaries.
        for n, j, h in product((58, 59, 113, 114, 256), (1, 3), range(101)):
            bits[:] = [True]*h + [False]*(100-h)
            b = Batch(0, n, SHAPES[j], bits)
            ref, prices, floor = traced(b)
            p, actual, selected = traced(b, q)
            assert outcome(p) == outcome(ref) and actual == prices and selected == floor
            paths.add(p.path)
            count += 1
            calls += len(actual)
        for depth, rounds in product((2, 5, 3, 6), (0, 1, 9, 99, 101, 112)):
            bits[:] = [bool(i % 2) for i in range(rounds)]
            b = Batch(0, 256, (depth, 1, True), tuple(bits))
            ref, prices, floor = traced(b)
            p, actual, selected = traced(b, q)
            assert outcome(p) == outcome(ref) and actual == prices and selected == floor
            count += 1
            calls += len(actual)
        q.close()
    assert paths == {"plain-small", "plain-price", "plain-entry", "whole", "dispatch"}
    print("decisions", count, "calls", calls, *sorted(paths))


def examples():
    # Keep one stream. Cold failure, different prices at one floor, exact
    # zero at size four, then a different first qualifying size.
    q = qs.Scalar()
    for h in (0, 1, 50, 51, 72, 73):
        b = Batch(0, 256, SHAPES[1], [True]*h + [False]*(100-h))
        ref, expected, target = traced(b)
        plan, calls, floor = traced(b, q)
        assert outcome(plan) == outcome(ref) and calls == expected and floor == target
        print("hits", h, plan.path, "floor", floor, "prices",
              *(f"{ops}={price}" for ops, _, price in calls))
    q.close()


def live(j):
    for label, inputs in samples(j):
        if inputs[0].count != 256 or label in ("forward256", "descending256"):
            continue
        state = Inline()
        q = qs.Scalar()
        starts = tasks = fee = 0
        for b in inputs:
            ref = fresh(b.count, b.bits, b.shape)
            path, g, c = state.begin(b, pricer=q)
            q.account(c)
            assert path == ref.path
            if path == "dispatch":
                assert key(g) == key(ref.gate)
                starts += check_payload(b, ref, state, g, c)
                tasks += b.count
            else:
                assert g is None
            fee += c.total()
        fee += state.close().total() + q.close().total()
        print(label, "dispatched", tasks, "starts", starts, "bill", fee, flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["single"], ["tall"]):
        sys.exit("python3 -B quote_checks.py [single|tall]")
    if len(sys.argv) == 2:
        live(1 if sys.argv[1] == "single" else 3)
    else:
        prices()
        decisions()
        examples()
