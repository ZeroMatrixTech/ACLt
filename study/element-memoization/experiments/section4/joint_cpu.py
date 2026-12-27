# SPDX-License-Identifier: Apache-2.0
"""Same runner for old and joint quoting, including the record producer."""

from importlib import import_module
import sys
from time import process_time_ns

from count_cpu import run
from joint_inputs import draws, fixed, move, varied
from joint_pricing import Joint, Walk
from quote_structure import Scalar


def profile(j, setup):
    assert "_tail_source" not in sys.modules
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns()-t
    import_module("action_bound")
    print("python", sys.version.split()[0], "import_ns", loading)
    arms = (["scan"] if setup else ["recursive", "raw"]) + ["count", "joint", "walk"]
    pricers = {"joint": Joint, "walk": Walk}
    mid = len(arms)//2
    shifted = arms[mid:] + arms[:mid]
    data = [(f"alt{n}", move(fixed(j, 0, n))[:None if setup else 8]) for n in (128, 256)]
    data += [("shuffle", varied(j, 128, "shuffle")), ("draws", move(draws(j, 128)))]
    repeats = 16 if setup else 1
    for label, jobs in data:
        expected = None
        for order in (arms, arms[::-1], shifted, shifted[::-1]):
            times = {}
            for arm in order:
                price = pricers.get(arm, Scalar)
                t = process_time_ns()
                for _ in range(repeats):
                    values = run(jobs, arm, module, setup, pricer_type=price)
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
        sys.exit("python3 -B joint_cpu.py single|tall [--setup]")
    profile(1 if sys.argv[1] == "single" else 3, bool(sys.argv[2:]))
