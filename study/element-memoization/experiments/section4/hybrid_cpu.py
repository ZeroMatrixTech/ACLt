# SPDX-License-Identifier: Apache-2.0
"""Paired CPU with the previous runner. Use one process per shape and suite."""

from importlib import import_module
import sys
from time import process_time_ns

from entry_cpu import timed
from hybrid_inputs import samples, short_jobs

MAIN = (("alt512", "next0_512"), ("alt128", "next0_128"),
        ("shuffle", "new_shuffle128"), ("draws", "new_draws128"))
SHORT = (("runs58", "short_runs58"), ("draws58", "short_draws58"),
         ("draws114", "short_draws114"), ("alt256", "next0_256"))


def profile(j, first_only, boundary):
    assert "_tail_source" not in sys.modules
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns() - t
    from entry import Emit, Span
    from hybrid import Hybrid
    print("python", sys.version.split()[0], "import_ns", loading, flush=True)
    data = dict(samples(j))
    data.update(short_jobs(j))
    choices = {"span": Span, "emit": Emit, "hybrid": Hybrid}
    arms = ([] if first_only else ["recursive", "raw"]) + list(choices)
    shifted = arms[len(arms)//2:] + arms[:len(arms)//2]
    repeats = 4 if first_only else 1
    for label, key in SHORT if boundary else MAIN:
        jobs = data["mix_" + key]
        if not first_only and label.startswith("alt"):
            jobs = jobs[:8]
        expected = None
        for order in (arms, arms[::-1], shifted, shifted[::-1]):
            times = {}
            for arm in order:
                cls = choices.get(arm, arm)
                t = process_time_ns()
                for _ in range(repeats):
                    values = timed(jobs, cls, module, first_only)
                times[arm] = process_time_ns() - t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(label, len(jobs), len(expected), repeats,
                  *(f"{k}={v}" for k, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--first"], ["--boundary"])):
        sys.exit("python3 -B hybrid_cpu.py single|tall [--first|--boundary]")
    profile(1 if sys.argv[1] == "single" else 3, "--first" in sys.argv, "--boundary" in sys.argv)
