# SPDX-License-Identifier: Apache-2.0
"""#122 CBOR envelope checks and end-to-end Python allocation peaks."""

import gc
import json
from statistics import median
import sys
from time import process_time_ns
import tracemalloc

import baseline
from independent import check_artifact
from measure_function_parse import LARGE, workload
from tools.verification_profile import codec

LIMITS = dict(gas_limit=8192, output_limit=0, call_depth_limit=1, memory_pages_limit=2)
REPEATS = 5


def materialized(raw):
    value = codec.decode(raw)
    codec.need(codec.encode(value) == raw)
    return value


def borrowed(raw):
    return codec.decode_checked(raw, view_key="body")


def query(raw):
    return list(baseline.query_limits(raw, b"", [LIMITS]))


def ask(raw):
    return baseline.ask(raw, b"", LIMITS)


def measure_peak(read, raw):
    gc.collect()
    tracemalloc.start()
    try:
        result = read(raw)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return result, peak


def compare(raw):
    readers = {"materialized": materialized, "fragments": codec.decode_checked, "view": borrowed}
    sizes = {}
    timings = {name: [] for name in readers}
    for name, read in readers.items():
        value, sizes[name] = measure_peak(read, raw)
        if name == "materialized":
            expected = value
        elif value != expected:
            raise ValueError(f"{name} returned a different envelope")
        if name == "view" and value["body"].obj is not raw:
            raise ValueError("the body did not borrow the input")
    del expected, value

    for trial in range(REPEATS):
        for name in (readers if trial % 2 == 0 else reversed(readers)):
            start = process_time_ns()
            readers[name](raw)
            timings[name].append((process_time_ns() - start) / 1000)

    checked, sizes["artifact"] = measure_peak(check_artifact, raw)
    rows, sizes["query"] = measure_peak(query, raw)
    question, sizes["ask"] = measure_peak(ask, raw)
    if rows != [LIMITS] or codec.decode(question)["limits"] != LIMITS:
        raise ValueError("query or question limits changed")
    return dict(artifact_bytes=len(raw), max_stack=checked.max_stack, peak_bytes=sizes,
                envelope_cpu_us={name: round(median(values), 2) for name, values in timings.items()})


def main():
    cases = {name: compare(workload(name)) for name in ("one", "nested", "alternating", *LARGE)}
    print(json.dumps(dict(python=sys.version.split()[0], repeats=REPEATS, cases=cases), indent=2))


if __name__ == "__main__":
    main()
