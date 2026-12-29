# SPDX-License-Identifier: Apache-2.0
"""Disjoint programs, same partitions and record recipes as Hybrid."""

import sys

from count_inputs import plain
from entry_inputs import short_jobs as short
from hybrid_inputs import changing as varied
from joint_inputs import samples as original_samples, sources as original_sources

OFFSET = 2_500_000


def sources(j):
    return original_sources(j, offset=OFFSET)


def changing(j, order):
    return varied(j, order, offset=OFFSET)


def change_sources(j):
    yield plain(changing(j, "forward"))


def samples(j):
    for label, jobs in original_samples(j, offset=OFFSET):
        yield "keep_" + label, jobs


def short_jobs(j):
    for label, jobs in short(j, offset=OFFSET):
        yield "keep_" + label.removeprefix("gate_"), jobs


if __name__ == "__main__":
    if (not __debug__ or sys.argv[1:2] not in (["single"], ["tall"])
            or sys.argv[2:] not in ([], ["--changes"])):
        sys.exit("python3 -B retain_inputs.py single|tall [--changes]")
    from action_work import replay
    groups = change_sources if sys.argv[2:] else sources
    replay(groups(1 if sys.argv[1] == "single" else 3))
