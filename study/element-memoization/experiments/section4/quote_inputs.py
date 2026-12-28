# SPDX-License-Identifier: Apache-2.0
"""Disjoint input ranges. Partitioning never changes a program or its record."""

import random
import sys

from prep_streams import ALT, Batch, SEED, SHAPES


def fixed(j, group, n):
    first = 3_500_000 + (j-1)*100_000 + group*8192
    return [Batch(i, n, SHAPES[j], list(ALT)) for i in range(first, first+8192, n)]


def changing(j, n, order):
    start = 3_550_000 + (j-1)*100_000
    items = []
    for h in range(101):
        bits = [True]*h + [False]*(100-h)
        if h == 50:
            bits = list(ALT)
        else:
            random.Random(SEED + start + h).shuffle(bits)
        items.append(Batch(start + h*256, n, SHAPES[j], bits))
    if order == "reverse":
        items.reverse()
    elif order == "shuffle":
        random.Random(SEED + start).shuffle(items)
    else:
        assert order == "forward"
    return items


def sources(j):
    for k in range(4):
        yield fixed(j, k, 128)
    yield changing(j, 256, "forward")


def samples(j):
    for n in (128, 256, 512, 1024, 2048, 8192):
        for k in range(4):
            yield f"block{k}_{n}", fixed(j, k, n)
    for n in (128, 256):
        for order in ("forward", "reverse", "shuffle"):
            label = "descending" if order == "reverse" else order
            yield label + str(n), changing(j, n, order)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B quote_inputs.py single|tall")
    from action_work import replay
    replay(sources(1 if sys.argv[1] == "single" else 3))
