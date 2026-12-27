# SPDX-License-Identifier: Apache-2.0
"""Check emitted boundaries, ordered prices and unchanged native consumption."""

from collections import Counter
from itertools import product
from pathlib import Path
import sys

import _tail_source
from action_checks import check_payload
from action_table import actions
from before import key
from count_inputs import plain
from entry import emit
from entry_checks import alternate, boundary, fallback, lifecycle, transitions
from hybrid import Hybrid, direct
from hybrid_inputs import changing, samples
from prep_compare import Audit, build, execute, fresh
from targets import by_minimum


def tables():
    checked = pairs = 0
    for depth, outer in product(range(2, 9), range(7)):
        leaves, tail = 1 << depth, (1 << outer)-1
        ops, sub = leaves-1, (leaves >> 1)-1
        rows = {}
        for size in range(3, ops+1):
            values, low, high = direct(size, sub, tail, Counter(), True)
            assert values == emit(size, leaves, ops, outer, Counter())
            assert (values, low, high) == actions(size, sub, tail, Counter(), True)
            assert values == key(by_minimum(size, sub, tail, (100, 50), Counter()).gate)[1:]
            rows[size] = values, low, high
            checked += 1
        for values, low, high in rows.values():
            for new, (other, _, _) in rows.items():
                assert (low < new <= high) == (values == other)
                pairs += 1
    for size, capture in ((3, False), (0, True), (8, True), (10, True)):
        try:
            direct(size, 3, 3, Counter(), capture)
        except ValueError:
            continue
        raise AssertionError("invalid action request accepted")
    print("depth 2..8 outer 0..6 legal floors", checked, "ordered pairs", pairs)


def whole(j):
    """Check all four new full-width bills without summing a split ledger."""
    bank, audit = build(), Audit(Path(_tail_source.__file__).parent)
    for label, jobs in samples(j):
        if jobs[0].count != 8192:
            continue
        job, = jobs
        expected, = plain(jobs)
        s = Hybrid()
        b, path, g, c = s.begin(job)
        ref = fresh(b.count, b.bits, b.shape)
        assert b == expected and path == ref.path == "dispatch" and key(g) == key(ref.gate)
        work = execute(bank, audit, b, ref, ref)
        starts = check_payload(b, ref, s, g, c)
        assert starts == work["starts"]
        c.update(s.close())
        body = work["other"] + work["control"] + work["after"]
        print(label, "plain", work["plain"], "starts", starts, "body", body,
              "hybrid_fee", c.total(), "hybrid", body+c.total(), flush=True)


def payloads(j, changes):
    if changes:
        yield "mix_new_shuffle512", changing(j, "shuffle")
        return
    for label, jobs in samples(j):
        size = 512 if label.startswith("mix_next") else 256
        if jobs[0].count == size and "forward" not in label and "reverse" not in label:
            yield label, jobs


def live(j, changes):
    for label, jobs in payloads(j, changes):
        s = Hybrid()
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
        print(label, "hybrid", "dispatched", tasks, "starts", starts,
              "bill", fee, flush=True)


if __name__ == "__main__":
    if (not __debug__ or sys.argv[1:2] not in ([], ["single"], ["tall"])
            or sys.argv[2:] not in ([], ["--changes"], ["--whole"])):
        sys.exit("python3 -B hybrid_checks.py [single|tall [--changes|--whole]]")
    if sys.argv[2:] == ["--whole"]:
        whole(1 if sys.argv[1] == "single" else 3)
    elif sys.argv[1:]:
        live(1 if sys.argv[1] == "single" else 3, bool(sys.argv[2:]))
    else:
        tables()
        for test in (boundary, transitions, fallback, lifecycle, alternate):
            test(Hybrid)
