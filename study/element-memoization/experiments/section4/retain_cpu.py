# SPDX-License-Identifier: Apache-2.0
"""Paired CPU with the previous runner. Use one process per shape and suite."""

from importlib import import_module
import sys
from time import process_time_ns

from entry_cpu import timed
from retain_inputs import changing, samples, short_jobs

MAIN = (("alt512", "next0_512"), ("alt128", "next0_128"),
        ("shuffle", "new_shuffle128"), ("draws", "new_draws128"))
SHORT = (("runs58", "short_runs58"), ("draws58", "short_draws58"),
         ("draws114", "short_draws114"), ("shuffle512", "new_shuffle512"))

SUITES = {"": MAIN, "--first": MAIN, "--boundary": SHORT,
          "--shuffle": MAIN[2:3], "--draws": MAIN[3:]}


def profile(j, suite):
    first_only = suite == "--first"
    assert "_tail_source" not in sys.modules
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns() - t
    from entry import Emit, Span
    from hybrid import Hybrid
    from retain import Retain
    print("python", sys.version.split()[0], "import_ns", loading, flush=True)
    data = dict(samples(j))
    data.update(short_jobs(j))
    data["keep_new_shuffle512"] = changing(j, "shuffle")
    choices = {"span": Span, "emit": Emit, "hybrid": Hybrid, "retain": Retain}
    arms = ([] if first_only else ["recursive", "raw"]) + list(choices)
    shifted = arms[len(arms)//2:] + arms[:len(arms)//2]
    repeats = 4 if first_only else 1
    for label, key in SUITES[suite]:
        jobs = data["keep_" + key]
        if not first_only and (label.startswith("alt") or label == "shuffle512"):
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
    if (not __debug__ or len(sys.argv) not in (2, 3) or sys.argv[1] not in ("single", "tall")
            or (len(sys.argv) == 3 and sys.argv[2] not in SUITES)):
        sys.exit("python3 -B retain_cpu.py single|tall [--first|--boundary|--shuffle|--draws]")
    profile(1 if sys.argv[1] == "single" else 3, sys.argv[2] if len(sys.argv) == 3 else "")
