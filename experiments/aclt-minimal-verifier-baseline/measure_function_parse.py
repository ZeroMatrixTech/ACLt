# SPDX-License-Identifier: Apache-2.0
"""Compare retained Wasm trees with check-only parsing on identical #122 artifacts."""

import argparse
import gc
import json
from statistics import median
import sys
from time import process_time_ns
import tracemalloc

from baseline import SUPPORT
from general_vm import artifact_module
from independent import check_artifact, validate_artifact
from wasm import artifact, s, section, u

REPEATS = 5
READERS = {"tree": validate_artifact, "stream": check_artifact}
CASES = ("one", "eight", "thirty-two", "nested", "immediates", "stack", "locals", "alternating")
LARGE = ("function-limit", "artifact-limit")


def module_header(count):
    """Reuse the fixture's void run signature. Emit code separately, even for large inputs."""
    template = artifact_module()
    template.functions = [template.functions[template.run - len(template.imports)]] * count
    return template._canonical_header()


def make_artifact(*sequences):
    def sized(ops):
        body = b"\x00" + ops + b"\x0b"
        return u(len(body)) + body

    code = u(len(sequences)) + b"".join(map(sized, sequences))
    return artifact(module_header(len(sequences)) + section(10, code))


def workload(name):
    nop = b"\x01"
    size = 32768
    if name in ("one", "eight", "thirty-two"):
        count = {"one": 1, "eight": 8, "thirty-two": 32}[name]
        return make_artifact(*([nop * (size // count)] * count))
    if name == "nested":
        depth = SUPPORT["control_depth_max"]
        return make_artifact(b"\x02\x40" * depth + nop * size + b"\x0b" * depth)
    if name == "immediates":
        pair = b"\x42" + s(1 << 35) + b"\x1a"
        return make_artifact(pair * (size // len(pair)))
    if name == "stack":
        height = SUPPORT["operand_height_max"]
        return make_artifact((b"\x41\x00" * height + b"\x1a" * height) * 2)
    if name in ("locals", "alternating"):
        count = SUPPORT["locals_max"]
        if name == "locals":
            groups = u(1) + u(count) + b"\x7f"
        else:
            groups = u(count) + b"\x01\x7e\x01\x7f" * (count // 2)
        body = groups + b"\x20" + u(count - 1) + b"\x1a\x0b"
        return artifact(module_header(1) + section(10, u(1) + u(len(body)) + body))
    if name == "function-limit":
        return make_artifact(nop * (SUPPORT["function_bytes_max"] - 2))
    if name == "artifact-limit":
        # Remove the envelope and section overhead from the final function.
        bodies = [nop * size] * SUPPORT["defined_functions_max"]
        overhead = len(make_artifact(*bodies)) - SUPPORT["artifact_bytes_max"]
        bodies[-1] = bodies[-1][:-overhead]
        raw = make_artifact(*bodies)
        if len(raw) != SUPPORT["artifact_bytes_max"]:
            raise ValueError("unexpected envelope size")
        return raw
    raise ValueError(name)


def compare(raw):
    results = {}
    heights = set()
    for name, read in READERS.items():
        gc.collect()
        tracemalloc.start()
        try:
            checked = read(raw)
            peak = tracemalloc.get_traced_memory()[1]
            heights.add(checked.max_stack)
            del checked
        finally:
            tracemalloc.stop()
        results[name] = dict(peak_bytes=peak)
    if len(heights) != 1:
        raise ValueError("different maximum operand heights")

    times = {key: [] for key in READERS}
    for trial in range(REPEATS):
        for name in (READERS if trial % 2 == 0 else reversed(READERS)):
            gc.collect()
            start = process_time_ns()
            READERS[name](raw)
            times[name].append((process_time_ns() - start) / 1e6)
    for name, samples in times.items():
        results[name]["cpu_ms"] = round(median(samples), 3)
    return dict(artifact_bytes=len(raw), max_stack=heights.pop(), **results)


def resident_peak(case, name):
    from resource import getrusage, RUSAGE_SELF

    raw = workload(case)
    gc.collect()
    prepared = getrusage(RUSAGE_SELF).ru_maxrss
    checked = READERS[name](raw)
    peak = getrusage(RUSAGE_SELF).ru_maxrss
    return dict(case=case, mode=name, artifact_bytes=len(raw), max_stack=checked.max_stack,
                prepared_kib=prepared, peak_kib=peak)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rss", choices=LARGE, help="measure Linux high-water marks in a fresh process")
    parser.add_argument("--mode", choices=READERS)
    args = parser.parse_args()
    if args.rss or args.mode:
        if not (args.rss and args.mode and sys.platform.startswith("linux")):
            parser.error("use --rss and --mode together on Linux")
        print(json.dumps(resident_peak(args.rss, args.mode)))
        return
    cases = {name: compare(workload(name)) for name in CASES}
    print(json.dumps(dict(python=sys.version.split()[0], repeats=REPEATS, cases=cases), indent=2))


if __name__ == "__main__":
    main()
