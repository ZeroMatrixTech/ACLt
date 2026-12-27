# SPDX-License-Identifier: Apache-2.0
"""Paired process CPU, including the complete lifetime of both kinds of state."""

from importlib import import_module
import sys
from time import process_time_ns

from action_cpu import action_run
from action_table import Actions
from batch import decide
from cutoff import specialize
from native import One
from prep_streams import streams
from quote_inputs import changing, fixed
from quote_structure import PRICERS, Scalar
from root_arms import attach
from static_cpu import execute
from targets import by_minimum


def setup_run(inputs, arm):
    # Preparation only. Keep the table builder identical for all scores.
    if arm not in PRICERS and arm != "local":
        return action_run(inputs, arm, None, None, True)
    pricer = None if arm == "local" else PRICERS[arm]()
    result = []
    for b in inputs:
        q = pricer if pricer is not None else Scalar()
        p = decide(b.count, b.bits, b.shape, base_only=False, builder=by_minimum, pricer=q)
        q.account(p.costs)
        result.append(p.path)
        if pricer is None:
            q.close()
    if pricer is not None:
        pricer.close()
    return result


def timed(inputs, arm, module):
    from action_bound import Inline
    if arm == "held":
        from prep_held import timed as held
        return held(inputs, None, False)
    if arm not in ("inline_scalar", "bank_scalar"):
        return action_run(inputs, arm, module, None, False)
    keep = arm == "inline_scalar"
    state = Inline() if keep else Actions("bank")
    q = Scalar()
    values = []
    for b in inputs:
        numbers = range(b.first, b.first+b.count)
        if keep:
            path, g, cost = state.begin(b, pricer=q)
        else:
            p = state.prepare(b.count, b.bits, b.shape, pricer=q)
            path, g, cost = p.path, p.gate, p.costs
        q.account(cost)
        if path != "dispatch":
            assert g is None
            values.extend(execute(None, "recursive", numbers, b.shape, b.bits))
            continue
        if not keep:
            g = attach(One(g), specialize(b.shape, g)[0], module)
        for i in numbers:
            r = g.run(i, b.bits, b.shape)
            values.append(r[1]["acc"] if isinstance(r[1], dict) else sum(r[2][0]))
        if keep:
            state.finish(cost)
    state.close()
    q.close()
    return values


def profile(j, setup):
    t = process_time_ns()
    module = import_module("_tail_source")
    loading = process_time_ns()-t
    import_module("action_bound")
    print("python", sys.version.split()[0], "import_ns", loading)
    if setup:
        old = dict(streams(j))
        data = [(f"alt{n}", fixed(j, 0, n)) for n in (128, 256, 512)]
        data.extend((k, old[k]) for k in ("budget", "last_bit", "shape"))
        data.extend((k, changing(j, 256, k)) for k in ("forward", "reverse", "shuffle"))
        arms = ["fresh", "last", "index", *PRICERS, "local"]
    else:
        data = [(f"alt{n}", fixed(j, 0, n)[:8]) for n in (128, 256)]
        data.append(("shuffle", changing(j, 128, "shuffle")))
        arms = ["recursive", "raw", "fresh", "held", "bank", "inline", "bank_scalar", "inline_scalar"]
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
                    values = setup_run(inputs, arm) if setup else timed(inputs, arm, module)
                times[arm] = process_time_ns()-t
                if expected is None:
                    expected = values
                assert values == expected
                del values
            print(label, len(inputs), sum(b.count for b in inputs), repeats,
                  *(f"{k}={v}" for k, v in times.items()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--setup"])):
        sys.exit("python3 -B quote_cpu.py single|tall [--setup]")
    profile(1 if sys.argv[1] == "single" else 3, bool(sys.argv[2:]))
