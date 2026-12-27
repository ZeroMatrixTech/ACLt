# SPDX-License-Identifier: Apache-2.0
"""Paired CPU observations. Materialize all records inside the timed interval."""

from importlib import import_module
import sys
from time import process_time_ns

from batch import decide
from count_inputs import changing, draws, fixed, plain
from count_record import Producer
from quote_cpu import timed
from quote_structure import Scalar
from static_cpu import execute
from targets import by_minimum


class Setup:
    """Stop at a freshly built minimum for every preparation-only arm."""

    def begin(self, b, *, pricer, _record=None):
        p = decide(b.count, b.bits, b.shape, base_only=False, builder=by_minimum,
                   pricer=pricer, _record=_record)
        return p.path, p.gate, p.costs

    def close(self):
        pass


def run(jobs, arm, module, setup, *, pricer_type=Scalar):
    from action_bound import Inline
    if arm in ("recursive", "raw", "fresh"):
        return timed(plain(jobs), arm, module)
    state = Setup() if setup else Inline()
    q = pricer_type()
    producer = None if arm == "scan" else Producer(reread=arm == "once")
    values = []
    for item in plain(jobs) if producer is None else jobs:
        if producer is None:
            b = item
            path, g, c = state.begin(b, pricer=q)
        else:
            owner = producer.make(item)
            if arm == "exposed":
                owner.expose()
            b, path, g, c = owner.begin(state, q)
        q.account(c)
        if setup:
            values.append(path)
            continue
        numbers = range(b.first, b.first+b.count)
        if path != "dispatch":
            assert g is None
            values.extend(execute(None, "recursive", numbers, b.shape, b.bits))
            continue
        for i in numbers:
            r = g.run(i, b.bits, b.shape)
            values.append(r[1]["acc"] if isinstance(r[1], dict) else sum(r[2][0]))
        state.finish(c)
    if producer is not None:
        producer.close()
    state.close()
    q.close()
    return values


def profile(j, setup):
    assert "_tail_source" not in sys.modules
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns()-t
    import_module("action_bound")
    print("python", sys.version.split()[0], "import_ns", loading)
    arms = (["scan", "count", "once", "exposed"] if setup else
            ["recursive", "raw", "fresh", "scan", "count"])
    mid = len(arms)//2
    shifted = arms[mid:] + arms[:mid]
    data = [(f"alt{n}", fixed(j, 0, n)[:None if setup else 8]) for n in (128, 256)]
    data += [("shuffle", changing(j, 128, "shuffle")), ("draws", draws(j, 128))]
    repeats = 16 if setup else 1
    for label, jobs in data:
        expected = None
        for order in (arms, arms[::-1], shifted, shifted[::-1]):
            times = {}
            for arm in order:
                t = process_time_ns()
                for _ in range(repeats):
                    values = run(jobs, arm, module, setup)
                times[arm] = process_time_ns()-t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(label, len(jobs), sum(b.count for b in jobs), repeats,
                  *(f"{k}={v}" for k, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--setup"])):
        sys.exit("python3 -B count_cpu.py single|tall [--setup]")
    profile(1 if sys.argv[1] == "single" else 3, bool(sys.argv[2:]))
