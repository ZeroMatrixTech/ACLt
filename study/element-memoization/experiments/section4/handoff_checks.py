# SPDX-License-Identifier: Apache-2.0
"""Observe the full quote sequence, chosen floor, payload, and retained fields."""

from collections import Counter
from itertools import product
import sys

from action_checks import check_payload
from before import key
from count_checks import Observed
from count_inputs import Draws, Job, Runs, SEED, SHAPES, plain
from handoff import Direct, Fused
from handoff_inputs import samples
from prep_compare import fresh
from prep_held import VOLATILE
from quote_compare import traced


class WatchDirect(Direct):
    def __init__(self):
        super().__init__()
        self.actions = Observed()
        self.floor = self.actions.floor


class WatchFused(Fused):
    def __init__(self):
        super().__init__()
        self.floor = []

    def __call__(self, floor, *args):
        self.floor.append(floor)
        return super().__call__(floor, *args)


def verify(s, job, expected, reference, expose=None):
    ref, calls, floor = reference
    actual = []
    s.floor.clear()
    s.observe = lambda *event: actual.append(event)
    try:
        b, path, g, c = s.begin(job, expose=expose)
    finally:
        del s.observe
    assert b == expected and path == ref.path
    assert calls == actual and floor == s.floor
    assert c["q_trace"] == (2+len(calls) if calls else 0)
    assert c["record"] == (0 if not calls else ref.costs["record"] if expose else 5)
    for k in ("route", "lengths", "budget", "shape", "compare", "fixed", "limits",
              "next", "select", "publish"):
        assert c[k] == ref.costs[k], (k, c, ref.costs)
    if path == "dispatch":
        assert key(g) == key(ref.gate)
        result = g.run(b.first, b.bits, b.shape)
        assert g.bits is b.bits
        if not isinstance(result[1], dict):
            assert not result[1].pending
        s.finish(c)
        assert g.summary is None and set(vars(g)).isdisjoint(VOLATILE)
    else:
        assert (g and g.summary) == (ref.gate and ref.gate.summary)
        assert not c["lookup"] and not c["clear"]
    return c


def boundary(cls):
    s = cls()
    paths = Counter()
    quotes = zeros = misses = 0

    def flip(bits):
        bits[-1] = not bits[-1]

    for j, n, h in product((1, 3), (58, 59, 113, 114, 128), range(101)):
        job = Job(17, n, SHAPES[j], Runs(h, 100-h, SEED+h))
        b, = plain([job])
        for edit in (None, flip):
            if edit:
                edit(b.bits)
            ref = traced(b)
            c = verify(s, job, b, ref, edit)
            assert bool(c["r_invalid"]) == bool(edit)
            paths[ref[0].path] += 1
            quotes += len(ref[1])
            zeros += sum(v == 0 for _, _, v in ref[1])
            misses += sum(v is None for _, _, v in ref[1])
    assert set(paths) == {"plain-small", "plain-entry", "plain-price", "whole", "dispatch"}
    assert zeros and misses
    s.close()
    assert s.parts is None
    print(cls.__name__, "checks", paths.total(), "quotes", quotes,
          "zero", zeros, "misses", misses, *sorted(paths.items()))


def transitions(cls):
    s = cls()
    events = Counter()
    for depth, outer, h in product((2, 3, 5, 4), (0, 3, 2), (0, 50, 51, 72, 73, 100)):
        job = Job(53, 500, (depth, outer, True), Runs(h, 100-h, SEED+h))
        b, = plain([job])
        events.update(verify(s, job, b, traced(b)))
    assert events["refresh"] and events["invalidate"]
    for source in (None, Draws(SEED, 0), Draws(SEED, 101), Runs(100, 101, SEED)):
        job = Job(55, 500, SHAPES[1], source)
        for edit in (lambda bits: None, lambda bits: bits.extend([True, False]), None):
            b, = plain([job])
            if edit:
                edit(b.bits)
            verify(s, job, b, traced(b), edit)
    s.close()
    assert s.parts is None
    print(cls.__name__, "refresh fee", events["refresh"], "invalidate fee",
          events["invalidate"], "exposure and resize checked")


def lifecycle():
    s = Fused()
    job = Job(1, 128, SHAPES[1])

    def rejected(call):
        try:
            call()
        except ValueError:
            return
        raise AssertionError("invalid use accepted")

    rejected(lambda: s.begin(job._replace(shape=(3, 2, False))))
    b, path, g, c = s.begin(job)
    assert g is s and path == "dispatch"
    rejected(lambda: s.begin(job))
    rejected(s.close)
    g.run(1, b.bits, b.shape)
    s.finish(c)
    b.bits.clear()  # stale returned list must never alias the next copy
    again, _, _, cost = s.begin(job)
    assert again == next(plain([job])) and cost["refresh"]
    s.run(1, again.bits, again.shape)
    s.finish(cost)
    s.close()
    assert all(v is None or k == "opening" and v == 0 for k, v in vars(s).items())
    print("lifecycle checked, empty after close")


def live(j):
    for label, jobs in samples(j):
        if jobs[0].count != 256 or "forward" in label or "reverse" in label:
            continue
        s = Fused()
        starts = tasks = fee = 0
        for job, expected in zip(jobs, plain(jobs), strict=True):
            ref = fresh(expected.count, expected.bits, expected.shape)
            b, path, g, c = s.begin(job)
            assert b == expected and path == ref.path
            if path == "dispatch":
                assert key(g) == key(ref.gate)
                starts += check_payload(b, ref, s, g, c)
                tasks += b.count
            else:
                assert g is None
            fee += c.total()
        fee += s.close().total()
        print(label, "dispatched", tasks, "starts", starts, "bill", fee, flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["single"], ["tall"]):
        sys.exit("python3 -B handoff_checks.py [single|tall]")
    if sys.argv[1:]:
        live(1 if sys.argv[1] == "single" else 3)
    else:
        for cls in (WatchDirect, WatchFused):
            boundary(cls)
            transitions(cls)
        lifecycle()
