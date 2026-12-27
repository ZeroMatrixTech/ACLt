# SPDX-License-Identifier: Apache-2.0
"""Time the whole stream or the same stream with one real payload per batch."""

from importlib import import_module
import sys
from time import process_time_ns

from count_cpu import run
from count_record import Producer
from handoff_inputs import samples
from joint_pricing import Walk
from static_cpu import execute


def timed(jobs, arm, module, first_only):
    from action_bound import Inline
    from handoff import Direct, Fused
    if arm in ("recursive", "raw"):
        assert not first_only
        return run(jobs, arm, module, False)
    separate = arm == "walk"
    if separate:
        producer, q, state = Producer(), Walk(), Inline()
    else:
        state = (Direct if arm == "direct" else Fused)()
    values = []
    for job in jobs:
        if separate:
            b, path, g, c = producer.make(job).begin(state, q)
            q.account(c)
        else:
            b, path, g, c = state.begin(job)
        numbers = range(b.first, b.first + (1 if first_only else b.count))
        if path != "dispatch":
            assert g is None
            values.extend(execute(None, "recursive", numbers, b.shape, b.bits))
            continue
        for i in numbers:
            r = g.run(i, b.bits, b.shape)
            values.append(r[1]["acc"] if isinstance(r[1], dict) else sum(r[2][0]))
        state.finish(c)
    state.close()
    if separate:
        q.close()
        producer.close()
    return values


def profile(j, first_only):
    assert "_tail_source" not in sys.modules
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns() - t
    import_module("handoff")
    print("python", sys.version.split()[0], "import_ns", loading, flush=True)
    data = dict(samples(j))
    arms = ([] if first_only else ["recursive", "raw"]) + ["walk", "direct", "fused"]
    shifted = arms[len(arms)//2:] + arms[:len(arms)//2]
    repeats = 4 if first_only else 1
    for label, key in (("alt128", "next0_128"), ("alt256", "next0_256"),
                       ("shuffle", "new_shuffle128"), ("draws", "new_draws128")):
        jobs = data["trial_" + key]
        if not first_only and label.startswith("alt"):
            jobs = jobs[:8]
        expected = None
        for order in (arms, arms[::-1], shifted, shifted[::-1]):
            times = {}
            for arm in order:
                t = process_time_ns()
                for _ in range(repeats):
                    values = timed(jobs, arm, module, first_only)
                times[arm] = process_time_ns() - t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(label, len(jobs), len(expected), repeats,
                  *(f"{k}={v}" for k, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--first"])):
        sys.exit("python3 -B handoff_cpu.py single|tall [--first]")
    profile(1 if sys.argv[1] == "single" else 3, bool(sys.argv[2:]))
