# SPDX-License-Identifier: Apache-2.0
"""Paired process CPU, including the complete lifetime of each cache."""

import sys
from importlib import import_module
from time import process_time_ns
from types import MethodType

from cutoff import specialize
from native import One
from preparation import Preparation, fresh
from prep_streams import streams, timing_streams
from root_arms import Raw, attach
from static_branches import Stream, build
from static_cpu import execute


def run(stream, arm, bank, module, *, fixed=False, setup_only=False):
    # A single record is supplied for fixed only. Pay for freezing it
    # inside each run. Other streams can change on every call.
    if fixed and arm == "exact":
        frozen = tuple(stream[0].bits)
    mode = "last" if arm == "static_last" else arm
    cache = Preparation(mode) if mode in ("exact", "last", "index") else None
    prepare = cache.prepare if cache else fresh
    results = []
    for first, count, shape, bits in stream:
        if fixed and arm == "exact":
            bits = frozen
        if not setup_only:
            numbers = range(first, first + count)
            if arm == "recursive":
                results.extend(execute(bank, arm, numbers, shape, bits))
                continue
        if arm == "raw":
            g = Raw(module, True)
        else:
            plan = prepare(count, bits, shape)
            if setup_only:
                results.append(plan.path)
                continue
            if plan.path != "dispatch":
                assert plan.gate is None  # Whole is outside the timing sets.
                results.extend(execute(bank, "recursive", numbers, shape, bits))
                continue
            kind, _ = specialize(shape, plan.gate)
            if arm in ("static", "static_last"):
                g = Stream(plan.gate)
                g.operation = MethodType(bank[shape[0], kind][0], g)
            else:
                g = attach(One(plan.gate), kind, module)
        for i in numbers:
            r = g.run(i, bits, shape)
            results.append(r[1]["acc"] if isinstance(r[1], dict) else sum(r[2][0]))
    if cache:
        cache.close()
    return results


def profile(j, setup_only):
    print("python", sys.version.split()[0], "process CPU ns", "depth", (j+5)//2)
    if setup_only:
        bank = module = None
        arms = ["fresh", "exact", "last", "index"]
        cases = streams(j)
    else:
        t = process_time_ns()
        module = import_module("_tail_source")
        print("import", process_time_ns() - t)
        t = process_time_ns()
        bank = build()
        print("static", process_time_ns() - t)
        arms = ["recursive", "static", "raw", "fresh", "exact", "last", "index", "static_last"]
        cases = timing_streams(j)
    mid = len(arms) // 2
    shifted = arms[mid:] + arms[:mid]
    for label, inputs in cases:
        fixed = label.startswith("fixed")
        if fixed:
            record = list(inputs[0].bits)
            assert all(b.bits is inputs[0].bits for b in inputs)
            inputs = [b._replace(bits=record) for b in inputs]
        repeats = 16 if setup_only else 1
        expected = None
        for order in (arms, arms[::-1], shifted, shifted[::-1]):
            times = {}
            for arm in order:
                t = process_time_ns()
                for _ in range(repeats):
                    values = run(inputs, arm, bank, module, fixed=fixed, setup_only=setup_only)
                times[arm] = process_time_ns() - t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(label, len(inputs), sum(b.count for b in inputs), repeats,
                  *(f"{a}={v}" for a, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--setup"])):
        sys.exit("python3 -B prep_cpu.py single|tall [--setup]")
    profile(1 if sys.argv[1] == "single" else 3, bool(sys.argv[2:]))
