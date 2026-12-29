# SPDX-License-Identifier: Apache-2.0
"""End-to-end process CPU. No tracing, no counter build of the C source."""

import sys
from time import process_time_ns

from batch import ALT, decide
from check import Source
from cutoff import Both, SHAPES, specialize
from native import Ordinary, bind, factory
from static_branches import build, by_minimum
from static_cpu import execute


def native(module, arm, numbers, shape, bits):
    if arm == "plain":
        g = Ordinary()
        g.raw = Source()
        bind(g, None, module, arm)
    else:
        plan = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
        kind, _ = specialize(shape, plan.gate)
        g = bind(factory(kind)(plan.gate), kind, module, arm)
    sums = []
    for i in numbers:
        result = g.run(i, bits, shape)
        if isinstance(result[1], dict):
            sums.append(result[1]["acc"])
        else:
            sums.append(sum(result[2][0]))
    return sums


def groups(rates):
    if rates:
        from propagate import batches
        for first, shape, bits, count in batches("grid"):
            if shape[2]:
                yield first, shape, bits, count
    else:
        for j in (1, 3):
            first = 1_900_000 if j == 1 else 1_920_000
            for count in (128, 256, 20000):
                yield first, SHAPES[j], ALT, count


def profile(rates=False):
    t = process_time_ns()
    import _native_source as module
    print(sys.version.split()[0], "process CPU ns, import", process_time_ns() - t)
    t = process_time_ns()
    bank = build()
    print("build_static", process_time_ns() - t)
    # This first selection only identifies which arms exist for the timing
    # harness. Each checked arm pays for its own decision inside the timer.
    for first, shape, bits, count in groups(rates):
        plan = decide(count, bits, shape, base_only=False, builder=by_minimum)
        if plan.path != "dispatch":
            print(first, count, sum(bits), plan.path)
            continue
        arms = ["recursive", "static", "plain", "early"]
        if specialize(shape, plan.gate)[0] is Both:
            arms.append("late")
        numbers = range(first, first + count)
        expected = None
        for r in range(len(arms)):
            times = {}
            for arm in arms[r:] + arms[:r]:
                t = process_time_ns()
                if arm in ("recursive", "static"):
                    values = execute(bank, arm, numbers, shape, bits)
                else:
                    values = native(module, arm, numbers, shape, bits)
                times[arm] = process_time_ns() - t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(first, count, *([sum(bits)] if rates else []),
                  *(f"{a}={v}" for a, v in times.items()), flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--rates"]):
        sys.exit("python3 -B native_cpu.py [--rates]")
    profile(bool(sys.argv[1:]))
