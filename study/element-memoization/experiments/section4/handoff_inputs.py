# SPDX-License-Identifier: Apache-2.0
"""A new disjoint range, using the same generators and all previous partitions."""

import sys

from joint_inputs import samples as original_samples, sources as original_sources

OFFSET = 1_000_000


def sources(j):
    return original_sources(j, offset=OFFSET)


def samples(j):
    for label, jobs in original_samples(j, offset=OFFSET):
        yield "trial_" + label, jobs


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B handoff_inputs.py single|tall")
    from action_work import replay
    replay(sources(1 if sys.argv[1] == "single" else 3))
