# SPDX-License-Identifier: Apache-2.0
"""Keep the counts study's recipes and partitions. Move inputs to disjoint ranges."""

import random
import sys

from count_inputs import SEED, changing, draws, fixed, plain, start

OFFSET = 500_000


def move(jobs, *, offset=OFFSET):
    return [j._replace(first=j.first+offset, source=None if j.source is None else
                       j.source._replace(seed=j.source.seed+offset)) for j in jobs]


def varied(j, n, order, *, offset=OFFSET):
    jobs = move(changing(j, n, "forward"), offset=offset)
    if order == "reverse":
        jobs.reverse()
    elif order == "shuffle":
        random.Random(SEED+start(j)+offset+50_000).shuffle(jobs)
    else:
        assert order == "forward"
    return jobs


def sources(j, *, offset=OFFSET):
    for k in range(4):
        yield plain(move(fixed(j, k, 128), offset=offset))
    yield plain(varied(j, 256, "forward", offset=offset))
    yield plain(move(draws(j, 256), offset=offset))


def samples(j, *, offset=OFFSET):
    for n in (128, 256, 512, 1024, 2048, 8192):
        for k in range(4):
            yield f"next{k}_{n}", move(fixed(j, k, n), offset=offset)
    for n in (128, 256):
        for order in ("forward", "reverse", "shuffle"):
            yield "new_" + order + str(n), varied(j, n, order, offset=offset)
        yield "new_draws" + str(n), move(draws(j, n), offset=offset)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B joint_inputs.py single|tall")
    from action_work import replay
    replay(sources(1 if sys.argv[1] == "single" else 3))
