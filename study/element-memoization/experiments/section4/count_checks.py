# SPDX-License-Identifier: Apache-2.0
"""Check quote order, invalidation and live payloads against the unmodified schedule."""

from collections import Counter
from itertools import product
import sys
from unittest.mock import patch

from action_bound import Inline
from action_checks import check_payload
from before import key
from count_inputs import Draws, Job, Runs, SEED, SHAPES, plain, samples
from count_record import Producer
from prep_compare import fresh
from quote_compare import traced
from quote_structure import Scalar


class Observed(Inline):
    def __init__(self):
        super().__init__()
        self.floor = []

    def __call__(self, floor, *args):
        self.floor.append(floor)
        return super().__call__(floor, *args)

    def verify(self, record, q, expected):
        ref, calls, floor = traced(expected)
        actual = []
        self.floor.clear()

        def watch(ops, summary, c):
            p = q(ops, summary, c)
            actual.append((ops, summary, p))
            return p

        b, path, g, c = record.begin(self, watch)
        q.account(c)
        assert b == expected and calls == actual and floor == self.floor
        assert path == ref.path
        if path == "dispatch":
            assert key(g) == key(ref.gate)
            result = g.run(b.first, b.bits, b.shape)
            assert g.bits is b.bits
            if not isinstance(result[1], dict):
                assert not result[1].pending
            self.finish(c)
            assert g.summary is None
        else:
            assert (g and g.summary) == (ref.gate and ref.gate.summary)
        return path, c, len(actual)


def decisions():
    state, q, producer = Observed(), Scalar(), Producer()
    paths = Counter()
    calls = 0
    for j, n, h in product((1, 3), (58, 59, 113, 114, 128), range(101)):
        job = Job(4, n, SHAPES[j], Runs(h, 100-h, SEED+h))
        b, = plain([job])
        for dirty in (False, True):
            owner = producer.make(job)
            if dirty:
                owner.expose().reverse()
                b.bits.reverse()
            path, c, actual = state.verify(owner, q, b)
            calls += actual
            paths[path] += 1
            assert c["record"] == (0 if n == 58 else 409 if dirty else 8)
            assert bool(c["r_invalid"]) == dirty
            assert bool(c["r_load"]) == (n != 58)
    assert set(paths) == {"plain-small", "plain-price", "plain-entry", "whole", "dispatch"}
    print("decisions", paths.total(), "calls", calls, *sorted(paths.items()))
    for length in (0, 1, 2, 9, 99, 101, 112):
        job = Job(10, 128, SHAPES[1], Draws(SEED, length))
        b, = plain([job])
        # Supplying a cached count must actually remove the consumer scan.
        with patch("batch.sum", side_effect=AssertionError, create=True):
            _, _, g, c = producer.make(job).begin(state, q)
        q.account(c)
        assert c["r_add"] == length and c["record"] == 8
        ref = fresh(b.count, b.bits, b.shape)
        if ref.path == "dispatch":
            assert key(g) == key(ref.gate)
            g.run(b.first, b.bits, b.shape)
            state.finish(c)
        else:
            assert (g and g.summary) == (ref.gate and ref.gate.summary)
    print("emissions checked without consumer sum", 0, 1, 2, 9, 99, 101, 112)
    producer.close()
    state.close()
    q.close()


def ownership():
    job = Job(17, 256, SHAPES[3])
    state, q, p = Observed(), Scalar(), Producer()
    for modify in ("none", "same", "last", "length", "clear", "again"):
        owner = p.make(job)
        b, = plain([job])
        if modify != "none":
            bits = owner.expose()
            for v in (bits, b.bits):
                if modify == "same":
                    v[-1] = v[-1]
                elif modify == "last":
                    v[-1] = not v[-1]
                elif modify == "length":
                    v.append(True)
                elif modify == "clear":
                    v.clear()
                else:
                    v[:] = [True]*73 + [False]*27
            if modify == "again":
                assert owner.expose() is bits
                bits[0] = b.bits[0] = False
        for wrong in (b.bits, list(b.bits)):
            try:
                owner._summary(wrong, Counter(), 0)
            except ValueError:
                continue
            raise AssertionError("accepted a different list")
        path, c, calls = state.verify(owner, q, b)
        assert c["record"] == (8 if modify == "none" else 9 + 4*len(b.bits))
        print(modify, "length", len(b.bits), "hits", sum(b.bits), path, "calls", calls,
              "invalidate", c["r_invalid"], "read", c["record"])
        for f in (owner.expose, lambda: owner.begin(state, q)):
            try:
                f()
            except ValueError:
                continue
            raise AssertionError("retained a consumed record")
    # Produce several batches before handing them over in the opposite order.
    # An escaped copy must neither taint the source nor alter its siblings.
    jobs = [job, job._replace(source=Draws(SEED)), job._replace(source=Runs(73, 27, SEED)), job]
    owners = [p.make(j) for j in jobs]
    expected_batches = list(plain(jobs))
    owners[0].expose().clear()
    expected_batches[0].bits.clear()
    for i in reversed(range(len(jobs))):
        _, cost, _ = state.verify(owners[i], q, expected_batches[i])
        assert cost["record"] == (9 if i == 0 else 8)
    small = job._replace(count=58)
    owner = p.make(small)
    owner.expose()
    with patch.object(owner, "_summary", side_effect=AssertionError):
        path, c, _ = state.verify(owner, q, next(plain([small])))
    assert path == "plain-small" and c["r_invalid"] and not c["record"]
    print("mixed sources in reverse order", len(jobs), "dirty short batch skipped summary")
    # Arbitrary repeated unit and a nonpositive run count. Price emitted bits.
    with patch("count_record.pattern", return_value=([False, True, True], 7)):
        other = Producer()
        b = b._replace(bits=[False, True, True]*7)
        state.verify(other.make(job), q, b)
        other.close()
    negative = job._replace(source=Runs(-2, 100, SEED))
    expected, = plain([negative])
    state.verify(p.make(negative), q, expected)
    # Opaque caller lists retain the old scan, including in-place changes.
    for h in (50, 51, 72, 73):
        expected.bits[:] = [True]*h + [False]*(100-h)
        ref, calls, floor = traced(expected)
        assert ref.costs["record"] == 409
        print("opaque", h, "floor", floor, *(f"{n}={v}" for n, _, v in calls))
    p.close()
    state.close()
    q.close()


def live(j):
    for label, jobs in samples(j):
        if jobs[0].count != 256 or label in ("forward256", "reverse256"):
            continue
        p, state, q = Producer(), Inline(), Scalar()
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
        sys.exit("python3 -B count_checks.py [single|tall]")
    if sys.argv[1:]:
        live(1 if sys.argv[1] == "single" else 3)
    else:
        decisions()
        ownership()
