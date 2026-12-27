#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Replay the §4 ledgers against the archived E2 evaluator (issue #239).

In E2, a taken branch checks ready once. Each replaced occurrence reads t1.
Compare the per-read assumption with those actions, keeping search separate.
"""

import runpy
from pathlib import Path

E2 = runpy.run_path(str(Path(__file__).with_name("e2-loop-branch-discovery-20261124.py")))
UNITS = E2["UnitModel"]()

# S4a examples in the addendum. Each pair is (per-read estimate, E2 replay).
S4A_ADOPTION = {(100, 9): (10, -8)}
S4A_FULL = {(100, 100): (290, 90), (112, 112): (218, -6)}


def replay(name, rounds, variant, samples):
    body = E2["build_branch_body"](lambda b: E2["build_g_15op"](b, variant))
    plan = E2["static_discover_unfolded"](body, "i", UNITS)
    sigma = plan["selected_ops"]
    copies = plan["selected_mult_in_branch"]
    assert (sigma, copies) == ((7, 2) if variant else (33, 1))

    for hits in range(rounds + 1):
        def run(strategy):
            return E2["run_loop_task"](body, 3, rounds, lambda i: i < hits, strategy, UNITS, plan)

        base = run("baseline")
        j = base["g_execs"]
        assert j == hits * copies
        for strategy in ("hoist_unconditional", "lazy_on_demand"):
            result = run(strategy)
            case = (name, rounds, hits, strategy)
            assert result["legal"] and result["acc"] == base["acc"], case
            if strategy == "lazy_on_demand":
                h = result["branch_taken_count"]
                assert h == hits and result["g_execs"] == int(j > 0), case
                per_read = sigma + 6 - j * (sigma - 4) if j else 2
                expected = sigma + 6 + 2 * h + 2 * j - j * sigma if j else 2
            else:
                h = 0
                assert result["g_execs"] == 1, case
                per_read = expected = sigma + 2 - j * (sigma - 2)

            actual = result["W_run"] - base["W_run"]
            assert actual == expected, (case, expected, actual)
            setup = result["W_rw"] + result["W_plan"]
            adopt = actual + setup
            full = result["W_total"] - base["W_total"]
            assert full == adopt + result["W_search"], case
            per_read_adopt = per_read + setup
            per_read_full = per_read_adopt + result["W_search"]
            if not variant:
                assert (adopt < 0) == (hits >= 2), case
                threshold = 30 if strategy == "lazy_on_demand" else 28
                assert (full < 0) == (hits >= threshold), case
                if hits == 50:
                    assert full == (-582 if strategy == "lazy_on_demand" else -688), case
            elif strategy == "lazy_on_demand":
                key = rounds, hits
                if key in S4A_ADOPTION:
                    assert (per_read_adopt, adopt) == S4A_ADOPTION[key], case
                if key in S4A_FULL:
                    assert (per_read_full, full) == S4A_FULL[key], case

            if hits in samples and (not variant or strategy == "lazy_on_demand"):
                print(name, rounds, hits, strategy, j, h, per_read_adopt, adopt, per_read_full, full)
            yield (
                per_read != actual,
                (per_read_adopt < 0) != (adopt < 0),
                (per_read_full < 0) != (full < 0),
            )


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable the replay assertions.")
    print("case N hits strategy j h per_read_adopt E2_adopt per_read_full E2_full")
    rows = [
        *replay("S1", 50, False, (0, 1, 2, 27, 28, 29, 30, 50)),
        *replay("S4a", 100, True, (0, 9, 10, 100)),
        *replay("S4a_extended", 112, True, (9, 10, 112)),
    ]
    differences = tuple(map(sum, zip(*rows)))
    assert len(rows) == 530 and differences == (212, 4, 1), differences
    print("Per-read vs E2 differences (steps, admission, full break-even):", *differences)
    print("Action counts vs E2: all", len(rows), "ledgers and outputs agree")


if __name__ == "__main__":
    main()
