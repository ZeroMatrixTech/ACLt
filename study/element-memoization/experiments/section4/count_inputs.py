# SPDX-License-Identifier: Apache-2.0
"""Paired records, specified before routing. Only the producer sees the recipe."""

import random
import sys
from typing import NamedTuple

from prep_streams import Batch, SEED, SHAPES


class Runs(NamedTuple):
    yes: int
    no: int
    seed: int


class Draws(NamedTuple):
    seed: int
    rounds: int = 100


class Job(NamedTuple):
    first: int
    count: int
    shape: tuple
    source: Runs | Draws | None = None  # None requests a full private source copy


def pattern():
    return [True, False], 50


def plain(jobs):
    """Use bulk copy, shuffled concatenation or an actual streaming emitter."""
    base = None
    for first, count, shape, source in jobs:
        if source is None:
            if base is None:
                unit, times = pattern()
                base = unit * times
            bits = list(base)
        elif isinstance(source, Runs):
            bits = [True]*source.yes + [False]*source.no
            random.Random(source.seed).shuffle(bits)
        else:
            rng = random.Random(source.seed)
            bits = []
            for _ in range(source.rounds):
                bit = bool(rng.getrandbits(1))
                bits.append(bit)
        yield Batch(first, count, shape, bits)


def start(j):
    return 4_000_000 + (j-1)*100_000


def fixed(j, group, n):
    first = start(j) + group*8192
    return [Job(i, n, SHAPES[j]) for i in range(first, first+8192, n)]


def changing(j, n, order):
    first = start(j) + 50_000
    items = [Job(first + h*256, n, SHAPES[j], Runs(h, 100-h, SEED+first+h))
             for h in range(101)]
    if order == "reverse":
        items.reverse()
    elif order == "shuffle":
        random.Random(SEED+first).shuffle(items)
    else:
        assert order == "forward"
    return items


def draws(j, n):
    first = start(j) + 80_000
    return [Job(first+i*256, n, SHAPES[j], Draws(SEED+first+i)) for i in range(64)]


def sources(j):
    for k in range(4):
        yield plain(fixed(j, k, 128))
    yield plain(changing(j, 256, "forward"))
    yield plain(draws(j, 256))


def samples(j):
    for n in (128, 256, 512, 1024, 2048, 8192):
        for k in range(4):
            yield f"block{k}_{n}", fixed(j, k, n)
    for n in (128, 256):
        for order in ("forward", "reverse", "shuffle"):
            yield order + str(n), changing(j, n, order)
        yield "draws" + str(n), draws(j, n)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B count_inputs.py single|tall")
    from action_work import replay
    replay(sources(1 if sys.argv[1] == "single" else 3))
