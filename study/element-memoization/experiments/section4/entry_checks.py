# SPDX-License-Identifier: Apache-2.0
"""Exact quote order, admission, live consumption and budget-boundary regressions."""

from collections import Counter
from itertools import product
import sys
from unittest.mock import patch

from action_checks import check_payload
from action_table import actions
from batch import quote
from before import key
from count_inputs import Draws, Job, Runs, SEED, SHAPES, plain
from entry import Early, Emit, Span, emit
from entry_inputs import samples
from prep_compare import fresh
from prep_held import VOLATILE
from quote_compare import traced
from targets import by_minimum


class WatchEarly(Early):
    def __call__(self, floor, sub, tail, summary, c):
        if self.observe is not None:
            self.observe(None, summary, floor)
        return super().__call__(floor, sub, tail, summary, c)


def verify(s, job, expected, reference, expose=None):
    ref, calls, floor = reference
    actual, chosen = [], []

    def observe(ops, summary, price):
        if ops is None:
            chosen.append(price)
        else:
            actual.append((ops, summary, price))

    s.observe = observe
    try:
        b, path, g, c = s.begin(job, expose=expose)
    finally:
        del s.observe
    assert b == expected and path == ref.path and calls == actual and floor == chosen
    assert c["record"] == (0 if not calls else ref.costs["record"] if expose else 3)
    if expose or not calls:
        assert not any(c[k] for k in ("r_copy", "r_seed", "r_runs", "r_add", "r_init"))
    elif isinstance(job.source, Draws):
        assert c["r_add"] == len(b.bits)
    for k in ("route", "lengths", "budget", "compare", "fixed", "next", "select"):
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
            verify(s, job, b, ref, edit)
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
    # The first short copy has no total. An admitted copy after a resize
    # must scan the edited list; later private copies still need a real count.
    charges = []
    for n, edit in ((58, None), (58, lambda bits: bits.pop()),
                    (59, lambda bits: bits.extend([False, True])), (59, None),
                    (114, None), (114, lambda bits: None)):
        job = Job(55, n, SHAPES[1])
        b, = plain([job])
        if edit:
            edit(b.bits)
        c = verify(s, job, b, traced(b), edit)
        charges.append((c["record"], c["r_seed"]))
    assert charges == [(0, 0), (405, 0), (0, 0), (3, 14), (3, 0), (409, 0)]
    changes = 0
    for source, n, edit in product((Draws(SEED, 0), Draws(SEED), Draws(SEED, 101),
                                    Runs(1, 99, SEED)), (1, 58, 59, 114, 256),
                                   (None, lambda bits: bits.clear(),
                                    lambda bits: bits.extend([True] * 101))):
        job = Job(56, n, SHAPES[3], source)
        b, = plain([job])
        if edit:
            edit(b.bits)
        verify(s, job, b, traced(b), edit)
        changes += 1
    receipts = Counter()
    for depth, outer, h in product((2, 3, 5, 4), (0, 3, 2), (0, 50, 51, 72, 73, 100)):
        job = Job(53, 500, (depth, outer, True), Runs(h, 100-h, SEED+h))
        b, = plain([job])
        receipts.update(verify(s, job, b, traced(b)))
    assert receipts["refresh"] and receipts["invalidate"]
    s.close()
    assert all(v is None or k == "opening" and v == 0 for k, v in vars(s).items())
    print(cls.__name__, "resize", changes, "copy record/seed", charges,
          "refresh", receipts["refresh"], "invalidate", receipts["invalidate"])


def tables():
    checked = 0
    for depth, outer in product(range(2, 8), range(6)):
        leaves, tail = 1 << depth, (1 << outer)-1
        ops, sub = leaves-1, (leaves >> 1)-1
        for size in range(3, ops+1):
            values = emit(size, leaves, ops, outer, Counter())
            expected, low, high = actions(size, sub, tail, Counter(), True)
            assert values == expected and low < size <= high
            assert values == key(by_minimum(size, sub, tail, (100, 50), Counter()).gate)[1:]
            checked += 1
    print("depth 2..7 outer 0..5 all legal floors", checked)


def fallback(cls):
    # The natural screen rejects these requests before the small-size loop.
    # Force just the screen in isolation. Stop at observation of a choice,
    # before any synthetic gate can be installed or its cost reported.
    class Done(Exception):
        pass

    recovered = 0
    for h in range(16):
        s = cls()
        job = Job(55, 128, SHAPES[1], Runs(h, 100-h, SEED+h))
        real = s.cold
        events = []

        def forced(ops, summary, c):
            real(ops, summary, c)
            return quote(ops, (100, 100), Counter())

        def stop(ops, summary, price):
            if ops is None:
                raise Done
            events.append((ops, summary, price))

        with patch.object(s, "cold", forced), patch.object(s, "observe", stop):
            try:
                s.begin(job)
            except Done:
                pass
            else:
                raise AssertionError("test hook did not interrupt the forced choice")
        expected = [(n, (100, h), quote(n, (100, h), Counter())) for n in range(3, 7)]
        assert events[1:] == expected and s.slot is s.summary is None
        recovered += sum(price is None for _, _, price in expected)
        s.close()
    assert recovered
    print(cls.__name__, "forced screen only, excluded", 64, "smaller quotes", recovered, "misses")


def lifecycle(cls):
    s = cls()
    job = Job(55, 128, SHAPES[1])

    def rejected(call):
        try:
            call()
        except ValueError:
            return
        raise AssertionError("invalid entry accepted")

    rejected(lambda: s.begin(job._replace(shape=(3, 2, False))))
    b, path, g, c = s.begin(job)
    assert path == "dispatch" and g is s
    rejected(lambda: s.begin(job))
    rejected(s.close)
    g.run(55, b.bits, b.shape)
    s.finish(c)
    b.bits.clear()
    fresh_batch, = plain([job])
    verify(s, job, fresh_batch, traced(fresh_batch))
    s.close()
    print(cls.__name__, "lifecycle and alias checked")


def alternate(cls):
    # Reuse the same stream across depth changes, both with and without
    # a native kind change. Exercise the complete payload on each transition.
    s = cls()
    starts = changes = 0
    for i, (depth, outer) in enumerate(((3, 2), (3, 0), (4, 2), (5, 1), (4, 2), (3, 2))):
        job = Job(114*i, 114, (depth, outer, True))
        b, = plain([job])
        ref = fresh(b.count, b.bits, b.shape)
        actual, path, g, c = s.begin(job)
        assert b == actual and path == ref.path == "dispatch" and key(g) == key(ref.gate)
        starts += check_payload(actual, ref, s, g, c)
        changes += bool(c["invalidate"])
    s.close()
    assert changes == (2 if cls is Emit else 5)
    print(cls.__name__, "alternating shape tasks", 6*114, "starts", starts, "changes", changes)


def live(j):
    for label, jobs in samples(j):
        if jobs[0].count != 256 or "forward" in label or "reverse" in label:
            continue
        for cls in (Span, Emit):
            s = cls()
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
            print(label, cls.__name__.lower(), "dispatched", tasks, "starts", starts,
                  "bill", fee, flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["single"], ["tall"]):
        sys.exit("python3 -B entry_checks.py [single|tall]")
    if sys.argv[1:]:
        live(1 if sys.argv[1] == "single" else 3)
    else:
        tables()
        for cls in (WatchEarly, Span, Emit):
            boundary(cls)
            transitions(cls)
            fallback(cls)
            lifecycle(cls)
        for cls in (Span, Emit):
            alternate(cls)
