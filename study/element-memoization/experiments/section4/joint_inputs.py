# SPDX-License-Identifier: Apache-2.0
"""Keep the counts study's recipes and partitions. Move inputs to disjoint ranges."""

import random
import sys

from count_inputs import SEED, changing, draws, fixed, plain, start

OFFSET = 500_000


def move(jobs):
    return [j._replace(first=j.first+OFFSET, source=None if j.source is None else
                       j.source._replace(seed=j.source.seed+OFFSET)) for j in jobs]


def varied(j, n, order):
    jobs = move(changing(j, n, "forward"))
    if order == "reverse":
        jobs.reverse()
    elif order == "shuffle":
        random.Random(SEED+start(j)+OFFSET+50_000).shuffle(jobs)
    else:
        assert order == "forward"
    return jobs


def sources(j):
    for k in range(4):
        yield plain(move(fixed(j, k, 128)))
    yield plain(varied(j, 256, "forward"))
    yield plain(move(draws(j, 256)))


def samples(j):
    for n in (128, 256, 512, 1024, 2048, 8192):
        for k in range(4):
            yield f"next{k}_{n}", move(fixed(j, k, n))
    for n in (128, 256):
        for order in ("forward", "reverse", "shuffle"):
            yield "new_" + order + str(n), varied(j, n, order)
        yield "new_draws" + str(n), move(draws(j, n))


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B joint_inputs.py single|tall")
    from action_work import replay
    replay(sources(1 if sys.argv[1] == "single" else 3))
