# SPDX-License-Identifier: Apache-2.0
"""Paired CPU including emission, checks, current quotes, execution and close."""

from importlib import import_module
import sys
from time import process_time_ns

from count_cpu import run
from entry_inputs import samples, short_jobs
from static_cpu import execute


def timed(jobs, cls, module, first_only):
    if isinstance(cls, str):
        assert not first_only
        return run(jobs, cls, module, False)
    state = cls()
    values = []
    for job in jobs:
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
    return values


def profile(j, first_only, boundary):
    assert "_tail_source" not in sys.modules
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns() - t
    from entry import Early, Emit, Fused, Span
    print("python", sys.version.split()[0], "import_ns", loading, flush=True)
    data = dict(samples(j))
    choices = {"fused": Fused, "early": Early, "span": Span, "emit": Emit}
    arms = list(choices) if first_only else ["recursive", "raw", "fused", "span", "emit"]
    shifted = arms[len(arms)//2:] + arms[:len(arms)//2]
    repeats = 4 if first_only else 1
    if boundary:
        data.update(short_jobs(j))
        cases = (("runs58", "short_runs58"), ("draws58", "short_draws58"),
                 ("draws114", "short_draws114"), ("alt512", "next0_512"))
    else:
        cases = (("alt128", "next0_128"), ("alt256", "next0_256"),
                 ("shuffle", "new_shuffle128"), ("draws", "new_draws128"))
    for label, key in cases:
        jobs = data["gate_" + key]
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
        sys.exit("python3 -B entry_cpu.py single|tall [--first|--boundary]")
    profile(1 if sys.argv[1] == "single" else 3, "--first" in sys.argv, "--boundary" in sys.argv)
