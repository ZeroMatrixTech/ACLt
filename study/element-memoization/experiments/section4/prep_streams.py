# SPDX-License-Identifier: Apache-2.0
"""Fixed streams. No routing from sample number, position, order or outcome."""

import random
from typing import NamedTuple

from batch import ALT
from check import SEED
from cutoff import SHAPES
from propagate import batches


class Batch(NamedTuple):
    first: int
    count: int
    shape: tuple
    bits: list | tuple


def rates(j):
    for first, shape, bits, n in batches("grid"):
        if shape == SHAPES[j]:
            yield Batch(first, n, shape, list(bits))


def streams(j):
    shape = SHAPES[j]
    # The same ten disjoint batches per size as the root-branch experiment.
    old = [Batch(i, n, s, list(bits)) for i, s, bits, n in batches("short") if s == shape]
    for n in (128, 256):
        yield "old" + str(n), [b for b in old if b.count == n]
    yield "mixed_size", old
    # Fixed disjoint source intervals per depth. Only partitioning changes.
    start = 2_200_000 + (j - 1) * 50_000
    for n in (128, 256, 512, 1024, 16384):
        yield "alt" + str(n), [Batch(i, n, shape, list(ALT))
                              for i in range(start, start + 16384, n)]
    # Fixed record for the whole stream, explicitly frozen by the caller.
    fixed = tuple(ALT)
    yield "fixed256", [Batch(i, 256, shape, fixed) for i in range(start, start + 16384, 256)]
    yield "reverse256", [Batch(i, 256, shape, list(ALT))
                         for i in reversed(range(start, start + 16384, 256))]

    def stream(records, n=256):
        return [Batch(start + k * n, n, shape, bits) for k, bits in enumerate(records)]

    # Same hit count, new sequence each time. Sources and order match alt256.
    records = []
    for k in range(64):
        bits = list(ALT)
        random.Random(SEED + start + k).shuffle(bits)
        records.append(bits)
    assert len(set(map(tuple, records))) == len(records)
    yield "shuffle", stream(records)
    # Equal prefixes, different counts. A full snapshot does maximum work.
    yield "last_bit", stream([ALT[:-1] + [bool(k % 2)] for k in range(64)])
    # No count occurs twice; then revisit each grid rate on fresh programs.
    yield "distinct", stream([[True] * h + [False] * (100-h) for h in range(0, 101, 5)])
    grid = list(rates(j))
    yield "grid", grid
    yield "cycle", stream([list(b.bits) for b in grid] + [b.bits[::-1] for b in grid], 512)
    # Retain exactly the same 50 hits, change shape on every batch.
    yield "shape", [Batch(start + k*256, 256, SHAPES[4-j] if k % 2 else shape, list(ALT))
                    for k in range(16)]
    yield "budget", [Batch(start + k*256, n, shape, list(ALT))
                     for k, n in enumerate((58, 59, 113, 114, 128, 64, 128, 256))]


def timing_streams(j):
    data = dict(streams(j))
    for label in ("alt128", "alt256", "fixed256", "shuffle", "last_bit"):
        yield label, data[label][:8]
    yield "distinct", data["distinct"]


def holdout(j):
    # Fresh contiguous programs, identical across these partitions.
    shape = SHAPES[j]
    start = 2_500_000 + (j-1)*50_000
    for n in (128, 256, 512, 1024):
        fixed = tuple(ALT)
        yield "fixed_new" + str(n), [Batch(i, n, shape, fixed)
                                     for i in range(start, start + 16384, n)]
