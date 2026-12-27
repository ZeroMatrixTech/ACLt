# SPDX-License-Identifier: Apache-2.0
"""Single-query work, time and allocations in the current checkout (#122)."""

import json
from statistics import median
import sys
from time import process_time_ns
from unittest.mock import patch

import baseline
from dualhost import fixture
from measure_cbor_check import LIMITS, measure_peak
from measure_function_parse import make_artifact, workload
from recorded_resources import from_trusted_outcome, record_execution
from runtime import Runner
from tools.verification_profile import codec

REPEATS = 9


def measure(record, artifact, data, target, expected):
    def predict(limits):
        return record.predict(artifact, data, limits)

    def verify(candidate):
        if candidate != expected:
            raise ValueError("unexpected prediction")

    # Observe the real calls separately. Question decoding uses decode;
    # validating the CBOR artifact still uses decode_checked.
    with (patch.object(baseline, "check_artifact", wraps=baseline.check_artifact) as check,
          patch.object(baseline, "_question", wraps=baseline._question) as question,
          patch.object(codec, "domain_hash", wraps=codec.domain_hash) as field,
          patch.object(codec, "decode", wraps=codec.decode) as decode,
          patch.object(Runner, "run", side_effect=AssertionError("unexpected solve"))):
        verify(predict(target))
        calls = dict(checks=check.call_count, questions=question.call_count,
                     fields=field.call_count, decodes=decode.call_count)

    result, peak = measure_peak(predict, target)
    verify(result)
    times = []
    for _ in range(REPEATS):
        start = process_time_ns()
        result = predict(target)
        times.append((process_time_ns() - start) / 1000)
        verify(result)
    kind = "UNKNOWN" if result is None else codec.decode(result)["outcome"]
    return dict(artifact_bytes=len(artifact), input_bytes=len(data), result=kind, calls=calls,
                peak_bytes=peak, cpu_us=round(median(times), 2))


def main():
    cases = {}
    full = dict(LIMITS, gas_limit=50000000)
    small = make_artifact(b"\x01")
    for name, raw in (("nop", small), ("long", workload("one"))):
        saved = record_execution(raw, b"", full)
        cases[name] = measure(saved, raw, b"", full, saved.outcome)

    data = b"x" * baseline.SUPPORT["input_bytes_max"]
    other = memoryview(data).tobytes()
    if other is data:
        raise ValueError("need a distinct buffer")
    saved = record_execution(small, data, full)
    cases["same"] = measure(saved, small, data, full, saved.outcome)
    cases["equal"] = measure(saved, small, other, full, saved.outcome)
    cases["last-byte"] = measure(saved, small, data[:-1] + b"y", full, None)

    raw, data, limits = fixture()
    low = dict(limits, gas_limit=9424)
    saved = record_execution(raw, data, limits)
    trap = record_execution(raw, data, low).outcome
    brief = from_trusted_outcome(raw, data, limits, saved.outcome, rule=baseline.RULE)
    cases["steps"] = measure(saved, raw, data, low, trap)
    cases["terminal"] = measure(brief, raw, data, low, None)
    print(json.dumps(dict(python=sys.version.split()[0], repeats=REPEATS, cases=cases), indent=2))


if __name__ == "__main__":
    main()
