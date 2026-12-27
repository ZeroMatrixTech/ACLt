# SPDX-License-Identifier: Apache-2.0
"""#122 Python allocations for Question creation with prebuilt immutable inputs."""

from concurrent.futures import ThreadPoolExecutor
import json
from statistics import median
import sys
from threading import Barrier
from time import process_time_ns

import baseline
from measure_cbor_check import LIMITS, measure_peak
from measure_function_parse import make_artifact, workload
from tools.verification_profile import codec

REPEATS = 5


def records(pair):
    artifact, data = pair
    return (codec.domain_hash(baseline.ARTIFACT_TAG, artifact),
            codec.domain_hash(baseline.INPUT_TAG, data))


def measure(artifact, data, *, reuse=False):
    limits = dict(LIMITS, gas_limit=0) if reuse else LIMITS
    build = baseline.describe_reuse if reuse else baseline.ask
    pair = artifact, data
    _, record_peak = measure_peak(records, pair)
    question, total_peak = measure_peak(lambda args: build(*args, limits), pair)
    value = codec.decode(question)
    codec.fields(value, ("rule", "limits", "artifact_digest", "input_digest"))
    if value["rule"] != baseline.RULE or value["limits"] != limits:
        raise ValueError("unexpected question metadata")
    for field in ("artifact_digest", "input_digest"):
        codec.digest_bytes(value[field])  # Field shape only.

    times = []
    for _ in range(REPEATS):
        start = process_time_ns()
        records(pair)
        times.append((process_time_ns() - start) / 1000)
    return dict(entry=build.__name__, artifact_bytes=len(artifact), input_bytes=len(data),
                question_bytes=len(question), peak_record_bytes=record_peak,
                peak_total_bytes=total_peak, record_cpu_us=round(median(times), 2))


def concurrent_peak(artifact):
    workers = 8
    data = [bytes([i]) * baseline.SUPPORT["input_bytes_max"] for i in range(workers)]
    limits = [dict(LIMITS, gas_limit=LIMITS["gas_limit"] + i) for i in range(workers)]
    ready = Barrier(workers, timeout=60)

    def build(i):
        ready.wait()
        return baseline.ask(artifact, data[i], limits[i])

    with ThreadPoolExecutor(max_workers=workers) as pool:
        questions, peak = measure_peak(lambda items: list(pool.map(build, items)), range(workers))
    if [codec.decode(q)["limits"] for q in questions] != limits:
        raise ValueError("concurrent question limits changed")
    return dict(workers=workers, artifact_bytes=len(artifact), input_bytes_each=len(data[0]),
                peak_total_bytes=peak)


def main():
    small = make_artifact(b"\x01")
    large = workload("artifact-limit")
    data = b"x" * baseline.SUPPORT["input_bytes_max"]
    cases = [measure(raw, payload) for raw in (small, large) for payload in (b"", data)]
    cases.append(measure(small, data, reuse=True))
    print(json.dumps(dict(python=sys.version.split()[0], repeats=REPEATS, cases=cases,
                          concurrent=concurrent_peak(small)), indent=2))


if __name__ == "__main__":
    main()
