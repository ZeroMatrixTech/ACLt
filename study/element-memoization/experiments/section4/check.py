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


def mixed_body(builder=None):
    b = E2["ASTBuilder"]() if builder is None else builder
    g = E2["build_g_15op_all_variant"]
    left, right = g(b), g(b)
    body = b.add(b.add(left, right), E2["build_g_1op"](b))
    return body, left, right


def mixed():
    body, left, right = mixed_body()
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


class Source:
    """Source expressions are drawn before the choice of AST builder."""

    def leaf(self, rng):
        return rng.choice(("x", "i", -1, 0, 1, 2))

    def tree(self, rng, depth):
        if not depth or rng.randrange(4) == 0:
            return self.leaf(rng)
        op = rng.choice(("add", "mul"))
        return op, self.tree(rng, depth - 1), self.tree(rng, depth - 1)

    def recipe(self, number):
        rng = random.Random(SEED + number)
        t = self.tree(rng, 3)
        form = rng.randrange(3)
        # The optional observer on T must never see the independent suffix.
        tail = Source().tree(rng, 2) if form == 2 else None
        return (t, form, tail), rng.randint(-3, 3), [bool(rng.getrandbits(1)) for _ in range(rng.randrange(13))]


def materialize(source, b, *, repeat=None):
    t, form, tail = source

    def build(t, receiver=b):
        if isinstance(t, tuple):
            op, left, right = t
            return getattr(receiver, op)(build(left, receiver), build(right, receiver))
        return receiver.var(t) if isinstance(t, str) else receiver.const(t)

    if not form:
        return build(t)
    # Only the explicit T+T in the source can supply a template.
    root = (b.add(build(t), build(t)) if repeat is None
            else repeat(lambda receiver: build(t, receiver)))
    return b.mul(root, build(tail)) if form == 2 else root


def sample(number, builder=None, *, repeat=None):
    # Independent RNG per index, so a failure can be replayed directly.
    b = E2["ASTBuilder"]() if builder is None else builder
    source, x, trace = Source().recipe(number)
    return materialize(source, b, repeat=repeat), x, trace


def compare(body, x, trace):
    """Run both searches from scratch. Use the complete list only as a test oracle."""
    n, hits = len(trace), sum(trace)
    early = discover(body, n, hits, stop_on_first=True)
    full = discover(body, n, hits)
    first = next((p for p in full.plans if p.adopt < 0), None)
    assert early.chosen == first
    stop = full.plans.index(first) + 1 if first else len(full.plans)
    assert early.plans == full.plans[:stop]
    assert early.costs <= full.costs
    if first is None:
        assert full.chosen is None and early.costs == full.costs
    else:
        base = E2["run_loop_task"](body, x, n, trace.__getitem__, "baseline", U,
                                  dict(selected_sid=None, selected_expr=None, occ_sid={}))
        for result in (early, full):
            p = result.chosen
            values, steps, rw, planning, _ = replay(body, x, trace, result, p)
            assert sum(values) == base["acc"]
            assert steps - base["W_run"] + rw + planning == p.adopt
    return early, full


def balance(result):
    return result.search + (result.chosen.adopt if result.chosen else 0)


def compare_searches():
    body, _, _ = mixed_body()
    print("mixed x=3 N hits mode checked sid sigma timing search adopt full saved_search")
    rounds = (0, 1, 2, 47, 48, 100, 165, 166, 1000, 1196, 1197)
    for trace in [[True] * n for n in rounds] + [[True, False] * 50]:
        early, full = compare(body, 3, trace)
        for label, result in (("early", early), ("complete", full)):
            p = result.chosen
            choice = (p.sid, result.groups[p.sid].sigma, p.timing) if p else ("-", "-", "-")
            print(len(trace), sum(trace), label, len(result.plans), *choice, result.search,
                  p.adopt if p else "exhausted", balance(result), full.search - result.search)
        if not all(trace):
            assert early.chosen == full.chosen and early.chosen.timing == "first"
            assert full.search - early.search == 59
            continue
        n = len(trace)
        if n == 47:
            assert full.plans[12].adopt == 0 and len(early.plans) == 29
        if n == 100:
            print("early", dict(early.costs))
            print("complete", dict(full.costs))
            assert (len(early.plans), early.chosen.adopt, early.search) == (13, -53, 1149)
            assert (len(full.plans), full.chosen.adopt, full.search) == (32, -885, 1476)
        if n == 1196:
            assert balance(early) == 0
        if n == 1197:
            assert balance(early) == -1

    totals = Counter()
    for number in range(SAMPLES):
        try:
            early, full = compare(*sample(number))
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        totals["early_search"] += early.search
        totals["complete_search"] += full.search
        totals["saved_search"] += full.search - early.search
        totals["qualified"] += int(early.chosen is not None)
        totals["saved_any"] += int(early.search < full.search)
        if early.chosen == full.chosen:
            totals["same_choice_saved_search"] += full.search - early.search
        else:
            totals["different_choice"] += 1
        totals["net_saved"] += balance(full) - balance(early)
        totals["early_cheaper"] += int(balance(early) < balance(full))
        totals["early_costlier"] += int(balance(early) > balance(full))
        totals["early_paid_back"] += int(balance(early) < 0)
        totals["complete_paid_back"] += int(balance(full) < 0)
    print("paired #244 seed", SEED, "samples", SAMPLES)
    for name in sorted(totals):
        print(name, totals[name])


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
    mode.add_argument("--compare", action="store_true", help="compare early and complete search")
    mode.add_argument("--case", type=int, help="replay one #244 index with its ledger")
    args = parser.parse_args()
    if args.mixed:
        mixed()
    elif args.compare:
        compare_searches()
    else:
        random_checks(args.case)
