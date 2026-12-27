# SPDX-License-Identifier: Apache-2.0
"""Local #122 timing and work counts for the same valid queries, in the same order."""

import json
import random
from statistics import median
import sys
from time import process_time_ns
from unittest.mock import patch
import zlib

from dualhost import fixture
from cases import encode
import independent
import meter_blocks
from recorded_resources import Prediction, record_execution

REPEATS = 5


def compare(saved, artifact, data, targets):
    def single():
        return [saved.predict(artifact, data, limits) for limits in targets]

    def batch():
        return list(saved.predict_many(artifact, data, targets))

    def check(one, many):
        if many != [Prediction(outcome) for outcome in one]:
            raise ValueError("batch result mismatch")

    # Count the actual parser and decompressor calls separately from the timed runs.
    counts = {}
    for method in (single, batch):
        with (patch.object(independent, "GrammarModule", wraps=independent.GrammarModule) as parse,
              patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate):
            observed = method()
            counts[method.__name__] = dict(parses=parse.call_count, inflations=inflate.call_count)
        if method is single:
            expected = observed
        else:
            check(expected, observed)

    timings = {"single": [], "batch": []}
    for trial in range(REPEATS):
        results = {}
        for method in ((single, batch) if trial % 2 == 0 else (batch, single)):
            start = process_time_ns()
            results[method.__name__] = method()
            timings[method.__name__].append((process_time_ns() - start) / 1e6)
        check(results["single"], results["batch"])
    return dict(queries=len(targets), **{
        name: dict(cpu_ms=round(median(samples), 3), **counts[name])
        for name, samples in timings.items()
    })


def main():
    artifact, data, _ = fixture()
    old = dict(gas_limit=9425, output_limit=144, call_depth_limit=1, memory_pages_limit=2)
    saved = record_execution(artifact, data, old)
    axes = ([dict(old, gas_limit=g) for g in range(8192, 9426)]
            + [dict(old, output_limit=size) for size in range(144)])
    results = {}
    for n in (1, 16, 128, len(axes)):
        targets = [axes[i * len(axes) // n] for i in range(n)]
        results[f"five-{n}"] = compare(saved, artifact, data, targets)

    data = encode(1, [0] * 1000)
    full = dict(old, gas_limit=50000000, output_limit=48000)
    saved = record_execution(artifact, data, full)
    targets = [dict(full, output_limit=size) for size in range(0, 48000, 375)]
    results["1000-ordered"] = compare(saved, artifact, data, targets)
    random.Random(122).shuffle(targets)
    results["1000-shuffled"] = compare(saved, artifact, data, targets)
    print(json.dumps(dict(python=sys.version.split()[0], zlib=zlib.ZLIB_RUNTIME_VERSION,
                          repeats=REPEATS, cases=results), indent=2))


if __name__ == "__main__":
    main()
