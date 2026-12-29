# SPDX-License-Identifier: Apache-2.0
"""A new disjoint range, using the same generators and all previous partitions."""

import sys

import count_inputs as inputs
from joint_inputs import samples as original_samples, sources as original_sources

OFFSET = 1_500_000


def sources(j):
    return original_sources(j, offset=OFFSET)


def samples(j):
    for label, jobs in original_samples(j, offset=OFFSET):
        yield "gate_" + label, jobs


def short_jobs(j, *, offset=OFFSET):
    first = inputs.start(j) + offset + 100_000
    for n in (58, 59, 114):
        for kind in ("runs", "draws"):
            jobs = []
            for h in range(0, 101, 10) if kind == "runs" else range(8):
                seed = inputs.SEED + first
                source = (inputs.Runs(h, 100-h, seed) if kind == "runs"
                          else inputs.Draws(seed))
                jobs.append(inputs.Job(first, n, inputs.SHAPES[j], source))
                first += 128
            yield f"gate_short_{kind}{n}", jobs


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B entry_inputs.py single|tall")
    from action_work import replay
    replay(sources(1 if sys.argv[1] == "single" else 3))
