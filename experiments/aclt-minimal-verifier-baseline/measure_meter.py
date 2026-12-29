# SPDX-License-Identifier: Apache-2.0
"""Reproduce the local #122 meter sizes and CPU samples. No timing gates."""

import argparse
from itertools import chain
import json
from statistics import median
import sys
from time import process_time_ns
import zlib

from baseline import SUPPORT
from cases import encode
from dualhost import fixture
from general_vm import artifact_module, program
from meter_blocks import BLOCK
from recorded_resources import record_execution
from tools.verification_profile import codec

REPEATS = 5


def retained_bytes(record):
    """CPython object sizes for the meter only. Excludes peak working memory."""
    meter = record._meter
    columns = (meter.charges, meter.output_sizes, meter.output_gas, meter.depth_gas)
    pages = chain.from_iterable(c for c in columns if isinstance(c, tuple))
    # Count each retained object once, including array capacity and block headers.
    objects = {id(v): v for v in (meter, *columns, *pages)}
    return sum(map(sys.getsizeof, objects.values()))


def cases():
    artifact, data, limits = fixture()
    yield "16-nops", program(artifact_module(), [(1,)] * 16), b"", limits
    yield "five", artifact, data, limits
    yield "1000-one-row", artifact, encode(1000, [10**9] * 1000), limits
    yield "1000-rows", artifact, encode(1, [0] * 1000), limits


def targets(source, limits):
    # Include the exact fit plus up to 16 tighter caps on each axis.
    result = codec.decode(source.outcome)
    full = dict(limits, gas_limit=result["gas_used"], output_limit=len(result["output"]))
    yield full
    for field, low in (("gas_limit", SUPPORT["gas_min"]), ("output_limit", 0)):
        for cap in sorted({low + (full[field] - low) * i // 16 for i in range(16)}):
            if cap < full[field]:
                yield dict(full, **{field: cap})


def measure(artifact, data, limits):
    records = {}
    samples = {mode: {"solve_ms": [], "lookup_us": [], "predict_us": []}
               for mode in ("raw", "packed")}
    # Alternate which representation goes first. Do not select the fastest trial.
    for trial in range(REPEATS):
        for mode in (("raw", "packed") if trial % 2 == 0 else ("packed", "raw")):
            start = process_time_ns()
            item = record_execution(artifact, data, limits, compact=(mode == "packed"))
            samples[mode]["solve_ms"].append((process_time_ns() - start) / 1e6)
            records[mode] = item
        if records["raw"].outcome != records["packed"].outcome:
            raise ValueError("source outcome mismatch")

    queries = list(targets(records["raw"], limits))
    expected = [records["raw"].predict(artifact, data, q) for q in queries]
    for trial in range(REPEATS):
        for mode in (("raw", "packed") if trial % 2 == 0 else ("packed", "raw")):
            item = records[mode]
            start = process_time_ns()
            inner = [item._meter.predict(q, item._kind, item.outcome) for q in queries]
            samples[mode]["lookup_us"].append((process_time_ns() - start) / len(queries) / 1000)
            start = process_time_ns()
            public = [item.predict(artifact, data, q) for q in queries]
            samples[mode]["predict_us"].append((process_time_ns() - start) / len(queries) / 1000)
            if inner != expected or public != expected:
                raise ValueError("prediction mismatch")

    result = {"queries": len(queries)}
    for mode, item in records.items():
        timings = {name: round(median(values), 2) for name, values in samples[mode].items()}
        result[mode] = dict(data_bytes=item.meter_bytes(), retained_bytes=retained_bytes(item), **timings)
    return result


def maximum(mode):
    """One Linux process per mode. Sample high-water RSS before building the control."""
    from resource import getrusage, RUSAGE_SELF
    from job import ROW, analyze_stats_root

    artifact, _, limits = fixture()
    data = encode(1, [0] * 100000)
    saved = record_execution(artifact, data, limits, compact=(mode == "packed"))
    peak = getrusage(RUSAGE_SELF).ru_maxrss
    output = b"".join(ROW.pack(i, i, 1, 0, 0, 0) for i in range(100000))
    gas = codec.decode(saved.outcome)["gas_used"]
    size = len(output)
    checks = []
    for cap, length in ((gas, size), (gas, size - 1), (gas - 1, size)):
        args = artifact, data, dict(limits, gas_limit=cap, output_limit=length)
        candidate = saved.predict(*args)
        if candidate is None or candidate != analyze_stats_root(*args).candidate(output):
            raise ValueError("maximum-row result mismatch")
        result = codec.decode(candidate)
        checks.append((cap, length, result["outcome"], result["gas_used"]))
    return dict(mode=mode, data_bytes=saved.meter_bytes(), retained_bytes=retained_bytes(saved),
                linux_peak_kib=peak, checks=checks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-rows", choices=("raw", "packed"), help="Linux, one maximum-row run")
    mode = parser.parse_args().max_rows
    if mode:
        print(json.dumps(maximum(mode), indent=2))
        return
    report = dict(python=sys.version.split()[0], zlib=zlib.ZLIB_RUNTIME_VERSION, block=BLOCK,
                  repeats=REPEATS, cases={name: measure(*args) for name, *args in cases()})
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
