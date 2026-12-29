# SPDX-License-Identifier: Apache-2.0
"""Differential checks against actual Size scoring, including failed quotes."""

from collections import Counter
from itertools import product
import sys
from unittest.mock import patch

from action_bound import Inline
from action_checks import check_payload
from batch import decide, quote
from before import key
from count_checks import Observed
from count_inputs import Batch, Job, Runs, SEED, SHAPES, plain
from count_record import Producer
from joint_inputs import samples
from joint_pricing import Joint, Walk
from prep_compare import fresh, outcome
from quote_compare import bill, traced
from targets import by_minimum


def check_trace(state, q, owner, expected, reference):
    """Run the actual entry, observe all quotes, then drop the test observer."""
    ref, calls, floor = reference
    actual = []
    state.floor.clear()
    q.observe = lambda *event: actual.append(event)
    try:
        if owner is None:
            b = expected
            path, g, c = state.begin(b, pricer=q)
        else:
            b, path, g, c = owner.begin(state, q)
    finally:
        del q.observe
    q.account(c)
    assert b == expected and calls == actual and floor == state.floor
    assert path == ref.path and set(vars(q)) == {"opening", "parts"}
    assert c["q_trace"] == (2+len(calls) if calls else 0)
    if path == "dispatch":
        assert key(g) == key(ref.gate)
        result = g.run(b.first, b.bits, b.shape)
        assert g.bits is b.bits
        if not isinstance(result[1], dict):
            assert not result[1].pending
        state.finish(c)
        assert g.summary is None
    else:
        assert (g and g.summary) == (ref.gate and ref.gate.summary)
        assert not c["q_mode"] and not c["q_start"]
    return c


def boundary(cls):
    p, q, state = Producer(), cls(), Observed()
    paths = Counter()
    requests = zeros = misses = 0
    for j, n, h in product((1, 3), (58, 59, 113, 114, 128), range(101)):
        job = Job(17, n, SHAPES[j], Runs(h, 100-h, SEED+h))
        b, = plain([job])
        for dirty in (False, True):
            owner = p.make(job)
            if dirty:
                owner.expose()[-1] = b.bits[-1] = not b.bits[-1]
            ref = traced(b)
            c = check_trace(state, q, owner, b, ref)
            path, calls = ref[0].path, ref[1]
            assert c["record"] == (0 if n == 58 else 409 if dirty else 8)
            paths[path] += 1
            requests += len(calls)
            zeros += sum(v == 0 for _, _, v in calls)
            misses += sum(v is None for _, _, v in calls)
    assert set(paths) == {"plain-small", "plain-entry", "plain-price", "whole", "dispatch"}
    assert zeros and misses
    print(cls.__name__, "checks", paths.total(), "calls", requests, "zero", zeros,
          "misses", misses, *sorted(paths.items()))
    state.close()
    p.close()
    q.close()
    assert q.parts is None


def varied(cls):
    # Exercise other record lengths and shapes at the batch policy boundary.
    requests = reused = decisions = 0
    for initial in (0, 100):
        q = cls()
        for depth, single, h in product((2, 3, 4, 5, 6), (True, False),
                                        (initial, 0, 1, 3, 9, 15, 16, 29, 50, 72, 73, 100, 201)):
            bits = [True]*h + [False]*(max(100, h)-h)
            b = Batch(0, 500, (depth, 2, single), bits)
            ref, calls, floor = traced(b)
            actual, chosen = [], []

            def build(size, *args):
                chosen.append(size)
                return by_minimum(size, *args)

            q.observe = lambda *event: actual.append(event)
            trial = decide(b.count, bits, b.shape, base_only=False, builder=build, pricer=q)
            del q.observe
            q.account(trial.costs)
            assert calls == actual and chosen == floor and outcome(trial) == outcome(ref)
            assert trial.costs - bill(trial.costs) == ref.costs - bill(ref.costs)
            if chosen and chosen[0] == calls[0][0]:
                assert len(calls) == 1 and chosen == [3]
                reused += 1
            decisions += 1
            requests += len(calls)
        q.close()
    assert reused
    print(cls.__name__, "depth 2..6", decisions, "quotes", requests, "full reused", reused)


def isolated_misses(cls):
    # Real full-tree screening kept these small-size entry misses out of the
    # workload. Force loop entry in this unit test only. Ignore the route and
    # all economic results, and compare every smaller quote to the real scorer.
    smaller = recovered = 0
    witness = quote(7, (100, 100), Counter())
    for h in range(16):
        q = cls()
        events = []
        q.observe = lambda *event: events.append(event)
        original = q.cold

        def force_loop(ops, summary, c):
            original(ops, summary, c)  # capture real invariant fields
            return witness

        bits = [True]*h + [False]*(100-h)
        with patch.object(q, "cold", force_loop):
            plan = decide(128, bits, SHAPES[1], base_only=False, pricer=q, builder=by_minimum)
        expected = [(s, (100, h), quote(s, (100, h), Counter())) for s in range(3, 7)]
        assert events[1:] == expected
        failures = sum(v is None for _, _, v in expected)
        assert plan.costs["q_fall_test"] == failures
        assert plan.costs["q_recover"] == (2*failures if cls.walk else 0)
        smaller += len(expected)
        recovered += failures
        q.close()
    assert recovered
    print(cls.__name__, "isolated forced loop only, excluded", smaller, "quotes", recovered, "misses")


def examples(cls):
    q, state, p = cls(), Observed(), Producer()
    for n, h in ((58, 50), (59, 0), (59, 50), (114, 50), (128, 51), (128, 72), (128, 73)):
        job = Job(20, n, SHAPES[1], Runs(h, 100-h, SEED))
        b, = plain([job])
        ref = traced(b)
        c = check_trace(state, q, p.make(job), b, ref)
        if n == 58:
            assert q.parts is None
        if h == 0:
            assert c["q_cold"] and not c["q_full"]
        print(cls.__name__, n, h, ref[0].path, "fee", bill(c).total(), "floor", ref[2],
              *(f"{ops}={value}" for ops, _, value in ref[1]))
    p.close()
    state.close()
    q.close()


def live(j):
    for label, jobs in samples(j):
        if jobs[0].count != 256 or label in ("new_forward256", "new_reverse256"):
            continue
        p, state, q = Producer(), Inline(), Walk()
        starts = tasks = fee = 0
        for job, expected in zip(jobs, plain(jobs), strict=True):
            ref = fresh(expected.count, expected.bits, expected.shape)
            b, path, g, c = p.make(job).begin(state, q)
            q.account(c)
            assert b == expected and path == ref.path
            if path == "dispatch":
                assert key(g) == key(ref.gate)
                starts += check_payload(b, ref, state, g, c)
                tasks += b.count
            else:
                assert g is None
            fee += c.total()
        fee += p.close().total() + state.close().total() + q.close().total()
        print(label, "dispatched", tasks, "starts", starts, "bill", fee, flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["single"], ["tall"]):
        sys.exit("python3 -B joint_checks.py [single|tall]")
    if sys.argv[1:]:
        live(1 if sys.argv[1] == "single" else 3)
    else:
        for cls in (Joint, Walk):
            boundary(cls)
            varied(cls)
            isolated_misses(cls)
            examples(cls)
