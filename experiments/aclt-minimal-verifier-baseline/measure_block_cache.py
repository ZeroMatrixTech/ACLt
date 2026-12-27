# SPDX-License-Identifier: Apache-2.0
"""Local #122 cache experiment. Compare the same queries without reordering them."""

from itertools import chain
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
from meter_blocks import BLOCK, BlockCache, BlockWindow
import recorded_resources
from recorded_resources import record_execution

REPEATS = 5
BUDGETS = (None, 0, 4096, 8192, 12287, 12288, 16384, 24576, 32768, 40960, 47999, 48000)


def work(batch, budget, targets, expected):
    """Count inflations and decoded numeric buffers on a separate untimed run."""
    peak = 0
    sizes = {}

    class Window(BlockWindow):
        def read(self, page, base):
            nonlocal peak
            values = super().read(page, base)
            sizes[self] = len(values) * values.itemsize
            peak = max(peak, sum(sizes.values()))
            return values

    class Cache(BlockCache):
        def read(self, page, base):
            nonlocal peak
            values = super().read(page, base)
            peak = max(peak, self.resident_bytes)
            return values

    with (patch.object(recorded_resources, "BlockWindow", Window),
          patch.object(recorded_resources, "BlockCache", Cache),
          patch.object(meter_blocks, "_expand", wraps=meter_blocks._expand) as expand,
          patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate):
        if list(batch(budget, targets)) != expected:
            raise ValueError("work count result mismatch")
        if budget is not None and peak > budget:
            raise ValueError("cached data exceeded the requested limit")
        return dict(inflations=inflate.call_count, expansions=expand.call_count, decoded_peak=peak)


def allocations(batch, budget, full, targets, expected):
    # Prime static validation with a source-cap hit (no block reads). From here
    # consume one result at a time. Include Python objects and transient work.
    rows = batch(budget, chain((full,), targets))
    with patch.object(meter_blocks, "_deltas", side_effect=AssertionError("nonempty cache warmup")):
        if next(rows).status != "CANDIDATE":
            raise ValueError("invalid warmup query")
    tracemalloc.start()
    try:
        for answer in expected:
            if next(rows) != answer:
                raise ValueError("memory run result mismatch")
        live, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        rows.close()
    return dict(traced_last_yield=live, traced_peak=peak)


def compare(raw, saved, artifact, data, full, targets):
    def batch(budget, rows):
        return saved.predict_many(artifact, data, rows, decoded_cache_bytes=budget)

    expected = list(raw.predict_many(artifact, data, targets))
    if len(expected) != len(targets) or any(row.status != "CANDIDATE" for row in expected):
        raise ValueError("invalid reference queries")

    samples = {budget: [] for budget in BUDGETS}
    metrics = {}
    for budget in BUDGETS:
        metrics[budget] = work(batch, budget, targets, expected)
        metrics[budget].update(allocations(batch, budget, full, targets, expected))

    for trial in range(REPEATS):
        for budget in (BUDGETS if trial % 2 == 0 else reversed(BUDGETS)):
            start = process_time_ns()
            actual = list(batch(budget, targets))
            samples[budget].append((process_time_ns() - start) / 1e6)
            if actual != expected:
                raise ValueError("timed result mismatch")
    return [dict(budget=budget, cpu_ms=round(median(samples[budget]), 3), **metrics[budget])
            for budget in BUDGETS]


def main():
    artifact = fixture()[0]
    data = encode(1, [0] * 1000)
    full = dict(gas_limit=50000000, output_limit=48000, call_depth_limit=1, memory_pages_limit=2)
    raw = record_execution(artifact, data, full, compact=False)
    saved = raw.compact()
    ordered = [dict(full, output_limit=n) for n in range(0, 48000, 375)]
    shuffled = ordered.copy()
    random.Random(122).shuffle(shuffled)
    # Only the charge column is read. Cycle through three nonadjacent lookups.
    cycle = [dict(full, gas_limit=raw._meter.charges[(i % 3) * BLOCK + 42])
             for i in range(len(ordered))]
    cases = {name: compare(raw, saved, artifact, data, full, targets)
             for name, targets in (("ordered", ordered), ("shuffled", shuffled), ("gas_cycle", cycle))}
    print(json.dumps(dict(python=sys.version.split()[0], zlib=zlib.ZLIB_RUNTIME_VERSION,
                          repeats=REPEATS, queries=len(ordered), cases=cases), indent=2))


if __name__ == "__main__":
    main()
