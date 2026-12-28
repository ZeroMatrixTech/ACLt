# SPDX-License-Identifier: Apache-2.0
"""Same inputs, four paired orderings, process CPU including batch setup."""

import sys
from importlib import import_module
from time import process_time_ns

from batch import ALT, decide
from cutoff import SHAPES, specialize
from native import One
from native_cpu import execute, groups, native
from root_arms import Raw, attach
from static_branches import build, by_minimum


def execute_root(modules, arm, numbers, shape, bits):
    if arm in ("old_raw", "raw", "tail_raw"):
        name = {"old_raw": "native", "raw": "root", "tail_raw": "tail"}[arm]
        g = Raw(modules[name], name != "native")
    else:
        plan = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
        kind, _ = specialize(shape, plan.gate)
        g = attach(One(plan.gate), kind, modules[arm])
    sums = []
    for i in numbers:
        result = g.run(i, bits, shape)
        if isinstance(result[1], dict):
            sums.append(result[1]["acc"])
        else:
            sums.append(sum(result[2][0]))
    return sums


def batches(label, tail=False):
    if label == "rates":
        yield from groups(True)
    else:
        j = 1 if label == "single" else 3
        first = 2_000_000 if j == 1 else 2_020_000
        if tail:
            first += 100_000
        for n in (128, 256, 20000):
            yield first, SHAPES[j], ALT, n


def profile(label, tail=False):
    modules = {}
    print(sys.version.split()[0], "process CPU ns", label)
    names = ("native", "fused", "tail") if tail else ("native", "root", "flat", "fused")
    for name in names:
        t = process_time_ns()
        modules[name] = import_module("_" + name + "_source")
        print("import", name, process_time_ns() - t)
    t = process_time_ns()
    bank = build()
    print("static build", process_time_ns() - t)
    arms = ["recursive", "static", "old_raw", "early", "flat", "raw", "root", "fused"]
    if tail:
        arms = ["recursive", "static", "early", "fused", "tail_raw", "tail"]
    mid = len(arms) // 2
    shifted = arms[mid:] + arms[:mid]
    for first, shape, bits, count in batches(label, tail):
        plan = decide(count, bits, shape, base_only=False, builder=by_minimum)
        if plan.path != "dispatch":
            print(first, count, sum(bits), plan.path)
            continue
        numbers = range(first, first + count)
        expected = None
        for order in (arms, arms[::-1], shifted, shifted[::-1]):
            times = {}
            for arm in order:
                t = process_time_ns()
                if arm in ("recursive", "static"):
                    values = execute(bank, arm, numbers, shape, bits)
                elif arm in ("early", "flat"):
                    mod = modules["flat" if arm == "flat" else "native"]
                    values = native(mod, "early", numbers, shape, bits)
                else:
                    values = execute_root(modules, arm, numbers, shape, bits)
                times[arm] = process_time_ns() - t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(first, count, sum(bits), *(f"{a}={v}" for a, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall", "rates")
            or sys.argv[2:] not in ([], ["--tail"])):
        sys.exit("python3 -B root_cpu.py single|tall|rates [--tail]")
    profile(sys.argv[1], bool(sys.argv[2:]))
