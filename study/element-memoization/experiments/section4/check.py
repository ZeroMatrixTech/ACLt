# SPDX-License-Identifier: Apache-2.0
"""New §4 checks. Run from the repository root, without -O."""

import argparse
import random
from collections import Counter

from discovery import E2, U, discover, replay

SEED = 20261226
SAMPLES = 20_000


def direct_domain(body):
    """Reference: rebuild nested ordered keys and scan positions per region."""
    nodes = []

    def collect(e):
        if e.args:
            nodes.append(e)
            for child in e.args:
                collect(child)

    def shape(e):
        if not e.args:
            return e.op, e.val
        return e.op, tuple(map(shape, e.args))

    def mentions_i(e):
        return (e.op == "var" and e.val == "i") or any(map(mentions_i, e.args))

    collect(body)
    shareable, domain = set(), set()
    for e in nodes:
        for region in ("root", "loop"):
            if region == "root" and mentions_i(e):
                continue
            shareable.add((e.occ, region))
            positions = frozenset(n.occ for n in nodes if shape(n) == shape(e))
            if len(positions) > 1 or region == "root":
                for timing in ("entry", "first"):
                    domain.add((positions, region, timing))
    return shareable, domain


def check(body, x, trace, counts, verbose=False):
    result = discover(body, len(trace), sum(trace))
    allowed, domain = direct_domain(body)
    observed = {(pos, region) for g in result.groups.values() for pos in g.positions
                for region in ("root", "loop") if region == "loop" or "i" not in g.inputs}
    assert observed == allowed, observed ^ allowed
    counts["position_region"] += 2 * body.op_count()
    actual = [(frozenset(result.groups[p.sid].positions), p.region, p.timing) for p in result.plans]
    assert set(actual) == domain and len(actual) == len(domain), (actual, domain)
    counts["domains"] += 1

    # Execute the untouched body, keeping each contribution to catch cancellation.
    base = E2["run_loop_task"](body, x, len(trace), trace.__getitem__, "baseline", U,
                               dict(selected_sid=None, selected_expr=None, occ_sid={}))
    expected = [E2["eval_expr"](body, {"x": x, "i": i}, {}, U)[0] if hit else i + 1
                for i, hit in enumerate(trace)]
    assert sum(expected) == base["acc"]
    if verbose:
        print("x", x, "trace", "".join(str(int(v)) for v in trace), "body", body.pretty())
        print("baseline", base["acc"], base["W_run"], "search", result.search, dict(result.costs))
        print("sid positions sigma region timing reads checks acc run_delta rw plan adopt full")

    eligible = []
    for p in result.plans:
        values, steps, rw, planning, actions = replay(body, x, trace, result, p)
        assert values == expected, (p, values, expected)
        counts[p.timing + "_outputs"] += 1
        group = result.groups[p.sid]
        # Independently total the §4 table over activations, including j=0.
        sigma = group.expr.op_count()
        uses = [len(group.positions) * hit for hit in trace]
        activations = [(sum(uses), sum(trace))] if p.region == "root" else [(j, int(j > 0)) for j in uses]
        delta = 0
        expected_actions = Counter()
        for j, h in activations:
            expected_actions["reads"] += j
            if p.timing == "entry":
                delta += sigma + 2 - j * (sigma - 2)
                expected_actions["writes"] += 1
            else:
                delta += sigma + 6 + 2 * h + 2 * j - j * sigma if j else 2
                expected_actions.update(inits=1, checks=h, writes=int(j > 0), sets=int(j > 0))
                counts["first_idle"] += int(j == 0)
                counts["first_multi"] += int(j > h)
                counts["first_per_read"] += int(j == h > 0)
        assert actions == expected_actions, (p, actions, expected_actions)
        assert (actions["reads"], actions["checks"]) == (p.reads, p.checks), p
        assert steps - base["W_run"] == delta == p.run_delta, (p, steps, base, delta)
        adopt = delta + rw + planning
        assert (rw, planning, adopt) == (p.rewrite, p.planning, p.adopt), p
        counts[p.timing + "_ledgers"] += 1
        if adopt < 0:
            eligible.append(p)
        if verbose:
            print(p.sid, ",".join(map(str, group.positions)), sigma, p.region, p.timing,
                  p.reads, p.checks, sum(values), delta, rw, planning, adopt, result.search + adopt)

    best = min(eligible, key=lambda p: p.adopt, default=None)
    assert result.chosen == best, (result.chosen, best)
    counts["qualified" if best else "exhausted"] += 1
    counts["empty_domain"] += int(not domain)
    counts["paid_back"] += int(best is not None and best.adopt + result.search < 0)
    if verbose:
        print("chosen", best if best else "exhausted", "search", result.search,
              "full", result.search + (best.adopt if best else 0))
    return result


def mixed():
    b = E2["ASTBuilder"]()
    g = E2["build_g_15op_all_variant"]
    left, right = g(b), g(b)
    body = b.add(b.add(left, right), E2["build_g_1op"](b))
    old = E2["static_discover_unfolded"](body, "i", U)
    assert old["selected_expr"].pretty() == "(x + 1)" and old["nondom_classes"] == 2
    assert old["W_search"] == 764
    print("E2 single", old["selected_expr"].pretty(), "search", old["W_search"])
    print("strategy acc run_delta rw plan adopt")

    def run(mode, disc):
        return E2["run_loop_task"](body, 3, 100, lambda i: True, mode, U, disc)

    base = run("baseline", old)
    assert base["acc"] == 3003600
    manual = dict(old, selected_sid=old["occ_sid"][left.occ], selected_expr=left,
                  selected_ops=15, selected_mult_in_branch=2, selected_fv=["i"],
                  hoist_legal=False, W_search=0)  # manual comparison has no measured discovery
    for mode, disc, expected in [
        ("hoist_unconditional", old, (103, 69, 2, 174)),
        ("lazy_on_demand", old, (307, 69, 4, 380)),
        ("lift_in_branch", old, (400, 69, 2, 471)),
        ("lift_in_branch", manual, (-900, 13, 2, -885)),
    ]:
        v = run(mode, disc)
        assert v["legal"] and v["acc"] == base["acc"]
        delta = v["W_run"] - base["W_run"]
        row = delta, v["W_rw"], v["W_plan"], delta + v["W_rw"] + v["W_plan"]
        assert row == expected, row
        print(mode, v["acc"], *row, "manual g(i)" if disc is manual else "x+1")

    print("§4 exhaustive")
    result = check(body, 3, [True] * 100, Counter(), verbose=True)
    p = result.chosen
    assert len(result.plans) == 32
    assert result.groups[p.sid].positions == [left.occ, right.occ]
    assert (p.region, p.timing, p.adopt) == ("loop", "entry", -885)
    assert result.plans[0].adopt >= 0 and result.search + p.adopt > 0
    # Same input family, both sides of adoption and full break-even.
    for n in (0, 1, 2, 165, 166, 1000):
        trial = check(body, 3, [True] * n, Counter())
        choice = trial.chosen
        assert (choice is None) == (n < 2)
        full = trial.search + (choice.adopt if choice else 0)
        assert (full < 0) == (n >= 166), (n, full)
        print("N", n, "search", trial.search, "adopt", choice.adopt if choice else "exhausted",
              "full", full)

    # Missing the branch still costs a loop-entry evaluation. A single
    # shared check per taken branch can make first-use preferable here.
    sparse = check(body, 3, [True, False] * 50, Counter())
    assert (sparse.chosen.timing, sparse.chosen.adopt) == ("first", -33)
    print("N 100 alternating", sparse.chosen, "full", sparse.search + sparse.chosen.adopt)


def sample(number):
    # Independent RNG per index, so a failure can be replayed directly.
    rng = random.Random(SEED + number)
    b = E2["ASTBuilder"]()

    def tree(depth):
        if not depth or rng.randrange(4) == 0:
            return rng.choice(("x", "i", -1, 0, 1, 2))
        return rng.choice(("add", "mul")), tree(depth - 1), tree(depth - 1)

    def build(t):
        if isinstance(t, tuple):
            op, left, right = t
            return getattr(b, op)(build(left), build(right))
        return b.var(t) if isinstance(t, str) else b.const(t)

    t = tree(3)
    form = rng.randrange(3)
    if form:
        t = ("add", t, t)
        if form == 2:
            t = ("mul", t, tree(2))
    return build(t), rng.randint(-3, 3), [bool(rng.getrandbits(1)) for _ in range(rng.randrange(13))]


def random_checks(case):
    counts = Counter()
    indices = range(SAMPLES) if case is None else [case]
    print("new experiment #244 seed", SEED, "indices", indices, flush=True)
    failures = 0
    for number in indices:
        body, x, trace = sample(number)
        try:
            check(body, x, trace, counts, verbose=case is not None)
        except AssertionError as error:
            failures += 1
            print("mismatch --case", number, body.pretty(), x, trace, error, flush=True)
        except Exception as error:
            error.add_note(f"replay with --case {number}")
            raise
    print("samples", len(indices), "mismatching_samples", failures)
    for name in sorted(counts):
        print(name, counts[name])
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--mixed", action="store_true", help="replay #243 only")
    mode.add_argument("--case", type=int, help="replay one #244 index with its ledger")
    args = parser.parse_args()
    if args.mixed:
        mixed()
    else:
        random_checks(args.case)
