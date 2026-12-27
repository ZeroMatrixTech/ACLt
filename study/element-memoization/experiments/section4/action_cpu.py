# SPDX-License-Identifier: Apache-2.0
"""Paired CPU observations. Keep both steady and changing records."""

from importlib import import_module
import sys
from time import process_time_ns

from action_streams import cases, timing_sets
from action_table import Actions, MODES
from cutoff import specialize
from native import One
from prep_cpu import run
from prep_streams import streams
from root_arms import attach
from static_branches import build
from static_cpu import execute


def action_run(inputs, arm, module, bank, setup):
    from action_bound import Bound, Inline
    if arm not in (*MODES, "bound", "static_bound", "inline", "static_inline"):
        return run(inputs, arm, bank, module, setup_only=setup)
    keep = arm in ("bound", "static_bound", "inline", "static_inline")
    if keep:
        impl = Inline if arm.endswith("inline") else Bound
        state = impl(bank if arm.startswith("static_") else None)
    else:
        state = Actions(arm)
    values = []
    for b in inputs:
        numbers = range(b.first, b.first+b.count)
        if keep:
            path, g, cost = state.begin(b)
        else:
            plan = state.prepare(b.count, b.bits, b.shape)
            path, g = plan.path, plan.gate
            if setup:
                values.append(path)
                continue
        if path != "dispatch":
            assert g is None
            values.extend(execute(bank, "recursive", numbers, b.shape, b.bits))
            continue
        if not keep:
            kind, _ = specialize(b.shape, g)
            g = attach(One(g), kind, module)
        for i in numbers:
            r = g.run(i, b.bits, b.shape)
            values.append(r[1]["acc"] if isinstance(r[1], dict) else sum(r[2][0]))
        if keep:
            state.finish(cost)
    state.close()
    return values


def profile(j, setup, inline):
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns()-t
    import_module("action_bound")
    t = process_time_ns()
    bank = None if setup else build()
    print("python", sys.version.split()[0], "ns import", loading, "static", process_time_ns()-t)
    if setup:
        previous = dict(streams(j))
        data = [(k, v) for k, v in cases(j) if k in ("again256", "up256", "permuted256")]
        data.extend((k, previous[k]) for k in ("distinct", "last_bit", "shape", "cycle"))
        arms = ["fresh", "last", "index", *MODES]
    else:
        data = timing_sets(j)
        arms = ["recursive", "raw", "fresh", "last", "index", "direct", "span",
                "bound", "static", "static_bound"]
        if inline:
            arms = ["recursive", "raw", "fresh", "bank", "bound", "inline", "static_inline"]
    mid = len(arms)//2
    shifted = arms[mid:] + arms[:mid]
    repeats = 8 if setup else 1
    for label, inputs in data:
        expected = None
        for seq in (arms, arms[::-1], shifted, shifted[::-1]):
            times = {}
            for arm in seq:
                t = process_time_ns()
                for _ in range(repeats):
                    values = action_run(inputs, arm, module, bank, setup)
                times[arm] = process_time_ns()-t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(label, len(inputs), sum(b.count for b in inputs), repeats,
                  *(f"{k}={v}" for k, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--setup"], ["--inline"])):
        sys.exit("python3 -B action_cpu.py single|tall [--setup|--inline]")
    profile(1 if sys.argv[1] == "single" else 3, "--setup" in sys.argv, "--inline" in sys.argv)
