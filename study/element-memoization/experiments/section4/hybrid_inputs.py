# SPDX-License-Identifier: Apache-2.0
"""Repeat the entry study on disjoint program numbers and record seeds."""

import sys

from count_inputs import plain, start
from entry_inputs import short_jobs as short
from joint_inputs import samples as original_samples, sources as original_sources, varied

OFFSET = 2_000_000


def sources(j):
    return original_sources(j, offset=OFFSET)


def samples(j):
    for label, jobs in original_samples(j, offset=OFFSET):
        yield "mix_" + label, jobs


def short_jobs(j):
    for label, jobs in short(j, offset=OFFSET):
        yield "mix_" + label.removeprefix("gate_"), jobs


def changing(j, order, *, offset=OFFSET):
    # Reuse the h=0..100 records and their permutations, not the programs.
    # A 512-wide interval at each old 256 stride would overlap its neighbor.
    first = start(j) + offset + 120_000
    return [job._replace(first=first+512*job.source.yes, count=512)
            for job in varied(j, 256, order, offset=offset)]


def change_sources(j):
    yield plain(changing(j, "forward"))


if __name__ == "__main__":
    if (not __debug__ or sys.argv[1:2] not in (["single"], ["tall"])
            or sys.argv[2:] not in ([], ["--changes"])):
        sys.exit("python3 -B hybrid_inputs.py single|tall [--changes]")
    from action_work import replay
    groups = change_sources if sys.argv[2:] else sources
    replay(groups(1 if sys.argv[1] == "single" else 3))
