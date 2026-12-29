# SPDX-License-Identifier: Apache-2.0
"""Fixed source intervals. Permutations move whole batches, including their input."""

import random

from prep_streams import ALT, Batch, SEED, SHAPES

ORDERS = ("up", "down", "permuted")


def varied(j, count, order, *, reserve=False):
    start = (3_100_000 + (j-1)*100_000 if reserve else 2_700_000 + (j-1)*50_000)
    items = []
    for h in range(101):
        bits = [True]*h + [False]*(100-h)
        if h == 50:
            bits = list(ALT)
        else:
            random.Random(SEED + start + h).shuffle(bits)
        items.append(Batch(start + 256*h, count, SHAPES[j], bits))
    if order == "down":
        items.reverse()
    elif order == "permuted":
        random.Random(SEED + (start if reserve else 0)).shuffle(items)
    else:
        assert order == "up"
    return items


def alternating(j, count, *, block=None):
    if block is None:
        first = 2_730_000 + (j-1)*50_000
    else:
        first = 3_000_000 + (j-1)*100_000 + block*16_384
    return [Batch(i, count, SHAPES[j], list(ALT))
            for i in range(first, first+16_384, count)]


def cases(j):
    for n in (128, 256):
        for order in ORDERS:
            yield order + str(n), varied(j, n, order)
    for n in (128, 256, 512, 1024, 16384):
        yield "again" + str(n), alternating(j, n)


def reserve(j):
    for n in (128, 256, 512):
        for k in range(4):
            yield f"reserve{k}_{n}", alternating(j, n, block=k)
    for n in (128, 256):
        yield "changed" + str(n), varied(j, n, "permuted", reserve=True)


def sources(j, extra):
    if extra:
        yield varied(j, 256, "permuted", reserve=True)
        for k in range(4):
            yield alternating(j, 128, block=k)
    else:
        yield varied(j, 256, "up")
        yield alternating(j, 128)


def timing_sets(j):
    from prep_streams import streams
    prior = dict(streams(j))
    # Keep the complete previous 21-count stream, plus disjoint short and
    # changing-count comparators. No subsets chosen by observed savings.
    yield "again128", alternating(j, 128)[:8]
    yield "again256", alternating(j, 256)[:8]
    yield "last_bit", prior["last_bit"][:8]
    yield "distinct", prior["distinct"]
