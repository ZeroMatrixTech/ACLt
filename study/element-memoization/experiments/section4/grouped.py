# SPDX-License-Identifier: Apache-2.0
"""Paired §4 experiment: per-group position maps and reverse group order."""

from collections import Counter

from check import SAMPLES, SEED, balance, mixed_body, sample
from discovery import E2, U, discover, replay


def cases(body, x, trace, verbose=False):
    """Use the original exhaustive run as a reference, outside each search."""
    n, hits = len(trace), sum(trace)
    base = E2["run_loop_task"](body, x, n, trace.__getitem__, "baseline", U,
                               dict(selected_sid=None, selected_expr=None, occ_sid={}))
    runs = {}
    for grouped in (False, True):
        for mode in ("full", "early", "reverse"):
            result = discover(body, n, hits, grouped=grouped, reverse=mode == "reverse",
                              stop_on_first=mode != "full")
            runs[grouped, mode] = result
            ref = runs[False, "full"]
            if grouped:
                original = runs[False, mode]
                assert result.ids is None
                assert (result.plans, result.chosen) == (original.plans, original.chosen)
                assert result.groups.keys() == ref.groups.keys()
                for sid, group in result.groups.items():
                    assert group.positions == dict.fromkeys(ref.groups[sid].positions, sid)
            if mode != "full":
                ordered = ref.plans
                if mode == "reverse":
                    # Reverse classes only. Preserve root/loop and entry/first.
                    ordered = sorted(ordered, key=lambda p: p.sid, reverse=True)
                first = next((p for p in ordered if p.adopt < 0), None)
                end = ordered.index(first) + 1 if first else len(ordered)
                assert result.plans == ordered[:end] and result.chosen == first
                if first is None:
                    assert result.costs == runs[grouped, "full"].costs
            p = result.chosen
            if p:
                values, work, rw, plan, _ = replay(body, x, trace, result, p)
                assert sum(values) == base["acc"]
                assert (work - base["W_run"], rw, plan) == (p.run_delta, p.rewrite, p.planning)
            if verbose:
                print(n, hits, base["acc"], "group" if grouped else "global", mode,
                      len(result.plans), p.sid if p else "-", result.search,
                      p.adopt if p else "-", balance(result))
    return runs


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    body, _, _ = mixed_body()
    print("mixed N hits acc index mode checked sid search adopt full")
    for n in (96, 97, 100):
        runs = cases(body, 3, [True] * n, True)
        chosen = runs[True, "reverse"]
        assert chosen.chosen == runs[False, "full"].chosen
        if n == 100:
            print("group reverse", dict(chosen.costs))
            assert (len(chosen.plans), chosen.search, balance(chosen)) == (3, 850, -35)
    cases(body, 3, [True, False] * 50, True)

    # Reuse the left half separately. Four copies now compete with two whole trees.
    b = E2["ASTBuilder"]()
    g = E2["build_g_15op_all_variant"]
    extra = b.add(b.add(g(b), g(b)), b.add(g(b).args[0], g(b).args[0]))
    print("four copies of the left half")
    runs = cases(extra, 3, [True] * 100, True)
    assert balance(runs[True, "reverse"]) > balance(runs[True, "early"])

    totals = Counter()
    for number in range(SAMPLES):
        try:
            runs = cases(*sample(number))
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        trial = runs[True, "reverse"]
        for (grouped, mode), result in runs.items():
            name = ("group_" if grouped else "global_") + mode
            totals[name + "_search"] += result.search
            totals[name + "_full_delta"] += balance(result)
            totals[name + "_paid"] += int(balance(result) < 0)
            if result is not trial:
                totals["cheaper_than_" + name] += int(balance(trial) < balance(result))
                totals["costlier_than_" + name] += int(balance(trial) > balance(result))
    print("paired #244 seed", SEED, "samples", SAMPLES)
    for name in sorted(totals):
        print(name, totals[name])


if __name__ == "__main__":
    main()
