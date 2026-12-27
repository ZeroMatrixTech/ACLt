# SPDX-License-Identifier: Apache-2.0
"""Separate, non-deterministic CPU observations, without instruction monitoring."""

import sys
from time import process_time_ns
from types import MethodType

from static_branches import (ALT, SHAPES, Single, Source, Stream, build, by_minimum,
                             decide, plain, recipe, specialize)


def execute(bank, arm, numbers, shape, bits=ALT):
    # All three paths generate inputs, build, run and retain one sum per input.
    # Limit this timing exercise to single-form batches that install a gate.
    results = []
    if arm == "recursive":
        raw = Source()
        for i in numbers:
            source, x, _ = recipe(i, shape, raw, None)
            results.append(plain(source, x, bits)[1]["acc"])
    else:
        if arm == "ordinary":
            # The ordinary code cannot call the checked exit or read a gate.
            g = object.__new__(Stream)
            g.raw = Source()
            fn = bank[shape[0], Single, False][0]
        else:
            assert arm == "static"
            route = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
            assert route.path == "dispatch"
            kind, _ = specialize(shape, route.gate)
            g = Stream(route.gate)
            fn = bank[shape[0], kind][0]
        g.operation = MethodType(fn, g)
        for i in numbers:
            result = g.run(i, bits, shape)
            if isinstance(result[1], dict):
                results.append(result[1]["acc"])
            else:
                results.append(sum(result[2][0]))
    return results


def profile(compact=False):
    if compact:
        print('compact exits')
    print(sys.version.split()[0], "process CPU ns, per run, in execution order", flush=True)
    for _ in range(3):
        t = process_time_ns()
        bank = build(compact)
        print("build_all", process_time_ns() - t, flush=True)
    arms = ["recursive", "ordinary", "static"]
    for first, shape in ((1_800_000, SHAPES[1]), (1_820_000, SHAPES[3])):
        for count in (128, 256, 20_000):
            numbers = range(first, first + count)
            # Rotate which arm goes first. No profiling callback or cross-check
            # during the measured interval. Archive every result, not the best.
            reference = None
            for j in range(len(arms)):
                times = {}
                for arm in arms[j:] + arms[:j]:
                    t = process_time_ns()
                    sums = execute(bank, arm, numbers, shape)
                    times[arm] = process_time_ns() - t
                    if reference is None:
                        reference = sums
                    assert reference == sums
                    del sums
                print(first, count, *[f"{a}={v}" for a, v in times.items()], flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    profile(sys.argv[1:] == ['--compact'])
