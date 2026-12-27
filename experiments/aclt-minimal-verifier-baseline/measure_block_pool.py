# SPDX-License-Identifier: Apache-2.0
"""Replay fixed interleavings of two #122 batches on one local record."""

from contextlib import ExitStack
import gc
import json
import random
from statistics import median
import sys
from time import process_time_ns
import tracemalloc
from unittest.mock import patch
import zlib

from dualhost import fixture
from cases import encode
import meter_blocks
from meter_blocks import BLOCK, BlockCache, DecodedBlockPool
import recorded_resources
from recorded_resources import record_execution

REPEATS = 5


def workloads(raw, limits):
    rows = [dict(limits, output_limit=n) for n in range(0, 48000, 375)]
    random.Random(122).shuffle(rows)
    alternating = [0, 1] * 128
    yield "same", 48000, [rows, rows], alternating, None

    def gas(positions):
        return [dict(limits, gas_limit=raw._meter.charges[page * BLOCK + 42]) for page in positions]

    space = 6 * 4096
    yield "uneven", space, [gas([0] * 128), gas(1 + i % 5 for i in range(128))], alternating, None
    scan = gas(range(3, 131))
    hot = gas(i % 3 for i in range(16))
    yield "scan", space, [hot, scan], ([0] + [1] * 8) * 16, None
    paused = gas([0, 1, 2] * 2)
    cycle = gas(3 + i % 6 for i in range(128))
    yield "pause", space, [paused, cycle], [0] * 3 + [1] * 128 + [0] * 3, 3


def compare(raw, saved, artifact, data, limit, streams, order, pause_after):
    def interleave(batches):
        return [next(batches[i]) for i in order]

    # One flattened batch is a control for global LRU evictions only. It
    # performs fewer static checks, so we do not compare its CPU time.
    flat = interleave([iter(rows) for rows in streams])
    expected = interleave([raw.predict_many(artifact, data, rows) for rows in streams])
    if len(flat) != sum(map(len, streams)) or any(row.status != "CANDIDATE" for row in expected):
        raise ValueError("invalid reference queries")

    def run(method, observe=None):
        rows = [flat] if method == "lru" else streams
        labels = [0] * len(flat) if method == "lru" else order
        pool = DecodedBlockPool(limit) if method in ("pool", "yield") else None
        handles = [pool.batch() for _ in rows] if pool else []
        with ExitStack() as stack:
            batches = []
            for i, targets in enumerate(rows):
                options = (dict(block_pool=handles[i]) if pool
                           else dict(decoded_cache_bytes=limit // len(rows)))
                batches.append(saved.predict_many(artifact, data, targets, **options))
            for batch in batches:
                stack.callback(batch.close)
            results = []
            for index, label in enumerate(labels):
                if method == "yield" and index == pause_after:
                    handles[0].yield_space()
                results.append(next(batches[label]))
                if observe:
                    observe(order[index], pool)
            if any(next(batch, None) is not None for batch in batches):
                raise ValueError("unconsumed queries")
        if pool and pool.resident_bytes:
            raise ValueError("pool survived last batch")
        return results

    def count(method):
        private = []
        peak = 0
        inflations = [0, 0]

        def allocate(size):
            cache = BlockCache(size)
            private.append(cache)
            return cache

        def observe(label, pool):
            nonlocal peak
            used = pool.resident_bytes if pool else sum(cache.resident_bytes for cache in private)
            peak = max(peak, used)
            inflations[label] += inflate.call_count - sum(inflations)

        with (patch.object(recorded_resources, "BlockCache", allocate),
              patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate):
            if run(method, observe) != expected or peak > limit:
                raise ValueError("result or space mismatch")
        return dict(inflations=inflations, decoded_peak=peak)

    metrics = {name: count(name) for name in ("split", "lru", "pool")}
    timings = {"split": [], "pool": []}
    if pause_after is not None:
        metrics["yield"] = count("yield")
        timings["yield"] = []
    for trial in range(REPEATS):
        for method in (timings if trial % 2 == 0 else reversed(timings)):
            start = process_time_ns()
            actual = run(method)
            timings[method].append((process_time_ns() - start) / 1e6)
            if actual != expected:
                raise ValueError("timed result mismatch")
    for method, samples in timings.items():
        metrics[method]["cpu_ms"] = round(median(samples), 3)
    return dict(limit=limit, queries=list(map(len, streams)), **metrics)


def memory(raw, saved, artifact, data, full):
    """Same shuffled targets, one row at a time; include creation and validation."""
    targets = [dict(full, output_limit=n) for n in range(0, 48000, 375)]
    random.Random(122).shuffle(targets)
    expected = list(raw.predict_many(artifact, data, targets))

    def measure(count):
        gc.collect()
        tracemalloc.start()
        try:
            pool = DecodedBlockPool(48000)
            with ExitStack() as stack:
                batches = []
                for _ in range(count):
                    batch = saved.predict_many(artifact, data, targets, block_pool=pool)
                    stack.callback(batch.close)
                    batches.append(batch)
                for answer in expected:
                    for batch in batches:
                        if next(batch) != answer:
                            raise ValueError("stream result mismatch")
                live, peak = tracemalloc.get_traced_memory()
                retained = pool.resident_bytes
            if retained > pool.limit or pool.resident_bytes:
                raise ValueError("unexpected retained space")
            return dict(batches=count, decoded_last=retained, traced_last=live, traced_peak=peak)
        finally:
            tracemalloc.stop()

    return [measure(n) for n in (1, 2, 4, 8)]


def main():
    artifact, data = fixture()[0], encode(1, [0] * 1000)
    full = dict(gas_limit=50000000, output_limit=48000, call_depth_limit=1, memory_pages_limit=2)
    raw = record_execution(artifact, data, full, compact=False)
    saved = raw.compact()
    results = {name: compare(raw, saved, artifact, data, *case)
               for name, *case in workloads(raw, full)}
    print(json.dumps(dict(python=sys.version.split()[0], zlib=zlib.ZLIB_RUNTIME_VERSION,
                          repeats=REPEATS, cases=results,
                          memory=memory(raw, saved, artifact, data, full)), indent=2))


if __name__ == "__main__":
    main()
