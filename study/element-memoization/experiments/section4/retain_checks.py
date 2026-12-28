# SPDX-License-Identifier: Apache-2.0
"""Check the real binding lifetime independently of the charged decisions."""

from collections import Counter
from itertools import product
import sys
from unittest.mock import patch

import _tail_source
from action_checks import check_payload
from action_table import actions
from before import key
from count_inputs import Job, Runs, SEED, plain
from entry_checks import boundary, fallback, lifecycle, transitions, verify
from quote_compare import traced
from retain import Retain
from retain_inputs import changing, samples


def snapshot(s):
    if s.slot is not None:
        return s.slot, s.one, s.raw, s._native, s.operation


def checked(s, job, expected, reference, expose=None, *, live=False):
    """Observe object identity and separately reconstruct the applicable interval."""
    old = snapshot(s)
    ref, _, floors = reference
    starts = 0
    if live:
        b, path, g, c = s.begin(job)
        assert b == expected and path == ref.path == "dispatch" and key(g) == key(ref.gate)
        starts = check_payload(b, ref, s, g, c)
    else:
        c = verify(s, job, expected, reference, expose)
    assert s.summary is None
    if ref.path != "dispatch":
        new = snapshot(s)
        assert new == old and (not old or all(x is y for x, y in zip(new, old)))
        return c, starts, "skip"

    depth, outer, _ = job.shape
    size, = floors
    values, lo, hi = actions(size, (1 << (depth-1))-1, (1 << outer)-1, Counter(), True)
    assert s.slot == (depth, outer, lo, hi)
    assert (s.possible, s.zero, s.one, s.two) == values and s.one in (0, 1)
    assert s.operation.__self__ is s
    assert s.operation.__func__ is (_tail_source.both if s.one else _tail_source.single)
    if old is None:
        event = "cold"
    else:
        slot, one, raw, native, operation = old
        hit = slot[:2] == job.shape[:2] and slot[2] < size <= slot[3]
        same = one == s.one
        assert (s.slot is slot) == hit
        assert (s.operation is operation) == (s._native is native) == (s.raw is raw) == same
        event = "hit" if hit else "keep" if same else "rebind"
    assert c["policy"] == 3 * (event in ("keep", "rebind"))
    assert c["kind_check"] == 4 * (event in ("keep", "rebind"))
    assert c["replace_range"] == 14 * (event == "keep")
    assert c["rewrite_actions"] == 20 * (event == "keep")
    assert c["invalidate"] == 42 * (event == "rebind")
    assert bool(c["install"]) == (event in ("cold", "rebind"))
    return c, starts, event


def ordered():
    # One representative per reachable shape and complete action tuple.
    reps = {}
    for d, outer, h in product((2, 3, 4, 5), (0, 2, 3), range(101)):
        job = Job(30+h, 128, (d, outer, True), Runs(h, 100-h, SEED+h))
        b, = plain([job])
        ref = traced(b)
        if ref[0].path == "dispatch":
            reps.setdefault((job.shape, key(ref[0].gate)[1:]), (job, b, ref))
    events = Counter()
    for a, b in product(reps.values(), repeat=2):
        s = Retain()
        checked(s, *a)
        _, _, event = checked(s, *b)
        events[event] += 1
        s.close()
        assert s.slot is None and vars(s).keys().isdisjoint(("operation", "_native", "raw"))
    assert set(events) == {"keep", "hit", "rebind"}
    print("action tuples", len(reps), "ordered pairs", events.total(), *sorted(events.items()))


def interrupted():
    # A rejected direct build must not publish half an update.
    s = Retain()
    a, b = [Job(62, 128, shape) for shape in ((3, 2, True), (3, 0, True))]
    first, other = plain([a, b])
    checked(s, a, first, traced(first))
    old = snapshot(s)
    with patch.object(s, "mode", side_effect=ValueError("build interrupted")):
        try:
            s.begin(b)
        except ValueError as exc:
            assert str(exc) == "build interrupted"
        else:
            raise AssertionError("no rebuild on shape change")
    assert snapshot(s) == old and s.summary is None
    assert checked(s, b, other, traced(other), live=True)[2] == "keep"
    s.close()
    print("interrupted build, retry and close checked")


def payloads(j):
    for label, jobs in samples(j):
        if (label.startswith("keep_next") and jobs[0].count == 512
                or label in ("keep_new_shuffle256", "keep_new_draws256")):
            yield label, jobs
    yield "keep_new_shuffle512", changing(j, "shuffle")


def live(j):
    for label, jobs in payloads(j):
        s = Retain()
        events = Counter()
        tasks = starts = fee = 0
        for job, b in zip(jobs, plain(jobs), strict=True):
            ref = traced(b)
            dispatch = ref[0].path == "dispatch"
            c, n, event = checked(s, job, b, ref, live=dispatch)
            events[event] += 1
            starts += n
            tasks += b.count * dispatch
            fee += c.total()
        fee += s.close().total()
        print(label, f"tasks={tasks}", f"starts={starts}", f"fee={fee}",
              *(f"{m}={events[m]}" for m in ("cold", "hit", "keep", "rebind", "skip")), flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["single"], ["tall"]):
        sys.exit("python3 -B retain_checks.py [single|tall]")
    if sys.argv[1:]:
        live(1 if sys.argv[1] == "single" else 3)
    else:
        for test in (boundary, transitions, fallback, lifecycle):
            test(Retain)
        interrupted()
        ordered()
