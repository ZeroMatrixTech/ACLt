# SPDX-License-Identifier: Apache-2.0
"""Eight batch readers, different modules, one optional artifact parse limit (#122)."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import gc
import json
from statistics import median
import sys
from threading import Barrier, Lock, local
from time import perf_counter_ns
import tracemalloc
from unittest.mock import patch

import baseline
from general_vm import artifact_module, program
from recorded_resources import ArtifactParseLimiter, DecodedBlockPool, Prediction, record_execution

WORKERS = 8
LIMITS = (None, 4, 2, 1)
TRIALS = 5
# Both encode to 4096 bytes before the individual suffix.
DENSE = [(0x01,)] * 4096
SPARSE = [(0x42, 1 << 35), (0x1a,)] * 512
FULL = dict(gas_limit=50000000, output_limit=48000, call_depth_limit=1, memory_pages_limit=2)
TARGETS = (dict(FULL, gas_limit=8192), {}, FULL, dict(FULL, gas_limit=8191))


def cases(prefix):
    module = artifact_module()
    for i in range(WORKERS):
        artifact = program(module, prefix + [(0x41, i), (0x1a,)])
        raw = record_execution(artifact, b"", FULL, compact=False)
        expected = list(raw.predict_many(artifact, b"", TARGETS))
        if expected[-2] != Prediction(raw.outcome):
            raise ValueError("unexpected full-cap result")
        yield artifact, raw.compact(), expected


class TimedSlots:
    """Observe semaphore entry outside the implementation, per worker."""

    def __init__(self, slots, clock):
        self.slots = slots
        self.clock = clock

    def __enter__(self):
        started = perf_counter_ns()
        self.slots.__enter__()
        self.clock.wait_ns = perf_counter_ns() - started

    def __exit__(self, *exc):
        return self.slots.__exit__(*exc)


def run(threads, work, limit, *, trace):
    pool = DecodedBlockPool(48000)
    limiter = ArtifactParseLimiter(limit) if limit is not None else None
    clock = local()
    if limiter is not None and not trace:
        limiter._slots = TimedSlots(limiter._slots, clock)

    ready = Barrier(WORKERS, timeout=60)
    lock = Lock()
    validate = baseline.validate_artifact
    active = high = calls = 0

    def measured(raw):
        nonlocal active, high, calls
        with lock:
            calls += 1
            active += 1
            high = max(high, active)
        try:
            return validate(raw)
        finally:
            with lock:
                active -= 1

    def consume(case):
        artifact, saved, expected = case
        clock.wait_ns = 0
        with closing(saved.predict_many(artifact, b"", TARGETS, block_pool=pool,
                                        parse_limiter=limiter)) as results:
            ready.wait()
            start = perf_counter_ns()
            first = next(results)
            sent = perf_counter_ns()
            actual = [first, *results]
            end = perf_counter_ns()
        if actual != expected:
            raise ValueError("different result from the uncompressed batch")
        return start, sent, end, clock.wait_ns

    with patch.object(baseline, "validate_artifact", measured):
        if trace:
            gc.collect()
            tracemalloc.start()
        try:
            times = list(threads.map(consume, work))
            if trace:
                peak = tracemalloc.get_traced_memory()[1]
        finally:
            if trace:
                tracemalloc.stop()

    if calls != WORKERS or active or high > (limit or WORKERS) or pool.resident_bytes:
        raise ValueError("unexpected parser activity or retained blocks")
    if trace:
        return dict(peak_bytes=peak, active=high)
    return dict(active=high, wait_max_ms=max(t[3] for t in times) / 1e6,
                first_max_ms=max(t[1] - t[0] for t in times) / 1e6,
                elapsed_ms=(max(t[2] for t in times) - min(t[0] for t in times)) / 1e6)


def measure(prefix):
    work = list(cases(prefix))
    artifacts = [row[0] for row in work]
    if len(set(artifacts)) != WORKERS or len(set(map(len, artifacts))) != 1:
        raise ValueError("expected distinct artifacts of equal length")
    samples = {limit: [] for limit in LIMITS}
    with ThreadPoolExecutor(max_workers=WORKERS) as threads:
        run(threads, work, None, trace=False)  # Start all workers before measuring.
        memory = {limit: run(threads, work, limit, trace=True) for limit in LIMITS}
        for trial in range(TRIALS):
            for limit in (LIMITS if trial % 2 == 0 else reversed(LIMITS)):
                samples[limit].append(run(threads, work, limit, trace=False))
    result = []
    for limit, runs in samples.items():
        timing = {k: round(median(row[k] for row in runs), 3)
                  for k in ("elapsed_ms", "wait_max_ms", "first_max_ms")}
        result.append(dict(limit=limit, traced=memory[limit], timed_active=[r["active"] for r in runs],
                           **timing))
    return dict(artifact_bytes=len(artifacts[0]), instructions=len(prefix) + 2, results=result)


def resident_peak(limit):
    """Run one setting per fresh Linux process, without tracing allocations."""
    from resource import getrusage, RUSAGE_SELF

    work = list(cases(DENSE))
    gc.collect()
    prepared = getrusage(RUSAGE_SELF).ru_maxrss
    with ThreadPoolExecutor(max_workers=WORKERS) as threads:
        sample = run(threads, work, limit, trace=False)
    peak = getrusage(RUSAGE_SELF).ru_maxrss
    return dict(limit=limit, active=sample["active"], prepared_kib=prepared, peak_kib=peak)


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rss", choices=("unlimited", "4", "2", "1"),
                        help="report Linux process high-water marks for the dense case")
    args = parser.parse_args()
    if args.rss is not None:
        if not sys.platform.startswith("linux"):
            parser.error("--rss reports Linux ru_maxrss in KiB")
        print(json.dumps(resident_peak(None if args.rss == "unlimited" else int(args.rss))))
        return
    dense = measure(DENSE)
    sparse = measure(SPARSE)
    if dense["artifact_bytes"] != sparse["artifact_bytes"]:
        raise ValueError("the two instruction mixes must have the same encoded length")
    print(json.dumps(dict(python=sys.version.split()[0], workers=WORKERS, trials=TRIALS,
                          dense=dense, sparse=sparse), indent=2))


if __name__ == "__main__":
    main()
