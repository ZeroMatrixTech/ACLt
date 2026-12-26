#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Small, deterministic witnesses for ACLt #241 and #242.

Run the archived E2/E3 evaluators and check a few admission decisions.
Only the Python standard library is required.
"""
import runpy
from pathlib import Path

ENTRY = "hoist_unconditional"
FIRST = "lazy_on_demand"


def check(observed, expected, label):
    if observed != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {observed!r}")


def check_defined(e3):
    archived = e3["run_partial_function_safety_test"]()
    check(archived, {"x_eq_0_baseline": 0, "x_eq_0_hoist_unconditional_crashed": True,
                     "x_eq_0_lazy_on_demand": 0, "x_eq_5_all_equal": 245}, "E3 Part 4")
    print("A  E3 N=10    x=0: original 0, first 0, entry ZeroDivisionError   x=5: all 245")

    # The supplied interval encloses every reachable entry argument.
    def coverage(lo, hi, zero_witness=False):
        if zero_witness:
            return "invalid"
        return "covered" if hi < 0 or lo > 0 else "unknown"

    outcomes = (coverage(1, 5), coverage(-5, -1), coverage(-5, 5),
                coverage(-5, 5, archived["x_eq_0_hoist_unconditional_crashed"]))
    check(outcomes, ("covered", "covered", "unknown", "invalid"), "nonzero proof")
    print("A  positive, negative, coarse enclosure, reachable zero:", *outcomes)

    # Same per-input ranges. Only the complete bindings decide x != y.
    off_diagonal = [(0, 1), (1, 0)]
    diagonal = [(0, 0), (1, 1)]
    for i in (0, 1):
        check({p[i] for p in off_diagonal}, {p[i] for p in diagonal}, "marginal")
    for bindings, expected in ((off_diagonal, [-100, 100]), (diagonal, [None, None])):
        answers = []
        for x, y in bindings:
            try:
                answers.append(100 // (x - y))
            except ZeroDivisionError:
                answers.append(None)
        check(answers, expected, "complete bindings")
    print("A  same marginal ranges: off-diagonal defined, diagonal division by zero")


def check_readiness(e2, units):
    # One loop-body activation, i=0. z is a new binding in this body.
    # z = i+1 precedes the two occurrences in (z+1)+(z+1).
    b = e2["ASTBuilder"]()
    env = {"i": 0}
    definition = b.add(b.var("i"), b.const(1))
    use = b.add(b.var("z"), b.const(1))
    second_use = b.add(b.var("z"), b.const(1))

    def value(expr):
        return e2["eval_expr"](expr, env, {}, units)[0]

    try:
        value(use)
    except KeyError as exc:
        check(exc.args, ("z",), "missing binding")
    else:
        raise AssertionError("z was readable before its definition")
    env["z"] = value(definition)
    original = value(b.add(use, second_use))
    slot = value(use)
    check((original, slot + slot), (4, 4), "after binding z")
    print("B  i=0    before definition: missing z    after: original 4, shared 4")


def run_e2(e2, units, body, plan, n, hits):
    def run(strategy):
        return e2["run_loop_task"](body, 3, n, lambda i: i < hits, strategy, units, plan)

    base = run("baseline")
    rows = {mode: run(mode) for mode in (ENTRY, FIRST)}
    for mode, row in rows.items():
        check(row["legal"], True, mode)
        check(row["acc"], base["acc"], "answer")
        check(row["g_execs"], int(mode == ENTRY or hits > 0), "evaluations")
    return base, rows


def check_cost_information(e2, units):
    # Two distinct expression trees. The evaluator counts +0 as one operation.
    # Same x, same g(x) value, same branch path, different unused expression cost.
    cases = []
    for with_zero in (False, True):
        b = e2["ASTBuilder"]()
        g = b.add(b.var("x"), b.const(1))
        if with_zero:
            g = b.add(g, b.const(0))
        body = b.add(g, b.var("i"))
        plan = e2["static_discover_unfolded"](body, "i", units)
        check(plan["selected_expr"], g, "selected fragment")
        cases.append((body, plan))

    for hits in (0, 1):
        bases = []
        for index, (body, plan) in enumerate(cases):
            base, rows = run_e2(e2, units, body, plan, 1, hits)
            bases.append(base)
            sigma = plan["selected_ops"]
            check(sigma, index + 1, "static operations")
            observed = tuple(rows[m]["W_run"] - base["W_run"] for m in (ENTRY, FIRST))
            want = ((3, 2), (4, 2)) if hits == 0 else ((4, 10), (4, 10))
            check(observed, want[index], "execution deltas")
            check((base["g_execs"], base["acc"]), (hits, 4 if hits else 1), "one iteration")
            print(f"C  N=1 j={hits} sigma={sigma}  original steps={base['W_run']} "
                  f"answer={base['acc']}  entry, first deltas={observed}")
        if hits == 0:
            check(bases[0], bases[1], "complete E2 baseline return dictionaries")
            print("C  for j=0 even the entire E2 baseline return dictionaries agree")


def check_mixed_batch(e2, units):
    # The 0 and 2 entries in the #239 S1 sweep, with a single preparation.
    # E2 replays each target separately. Combine W_run, never two W_total values.
    body = e2["build_branch_body"](e2["build_g_15op"])
    plan = e2["static_discover_unfolded"](body, "i", units)
    check((plan["selected_ops"], plan["selected_mult_in_branch"]), (33, 1), "S1")
    pair = [run_e2(e2, units, body, plan, 50, b) for b in (2, 0)]
    check([base["g_execs"] for base, _ in pair], [2, 0], "actual uses")
    print("D  S1  x=3 N=50  branch=i<b  b=(2,0)  new slot per activation")
    for mode, expected in [
        (ENTRY, ((-27, 35), (818, 7, 2), -18, 17, 835)),
        (FIRST, ((-19, 2), (818, 7, 4), -8, -6, 812)),
    ]:
        deltas = tuple(rows[mode]["W_run"] - base["W_run"] for base, rows in pair)
        costs = [tuple(rows[mode][name] for name in ("W_search", "W_rw", "W_plan"))
                 for _, rows in pair]
        check(costs[1], costs[0], "same plan costs")
        search, rewrite, plan_cost = costs[0]
        single = rewrite + plan_cost + deltas[0]
        batch = single + deltas[1]
        full = batch + search
        check((deltas, costs[0], single, batch, full), expected, mode)
        print(f"D  {mode}  run={deltas}  search,rw,plan={costs[0]}  "
              f"adopt[2]={single:+d}  adopt[2,0]={batch:+d}  full[2,0]={full:+d}")


def admission(legality, lower, upper):
    """Apply the strict savings test to sound bounds on the adoption difference."""
    if legality == "invalid" or lower >= 0:
        return "excluded"
    if legality == "covered" and upper < 0:
        return "qualified"
    return "unknown"


def existence(decisions, complete=True):
    if "qualified" in decisions:
        return "found"
    if complete and all(d == "excluded" for d in decisions):
        return "absent"
    return "unknown"


def check_bounds(e2, units):
    # Oracle for these finite alternatives only. The decision sees bounds alone.
    body = e2["build_branch_body"](e2["build_g_15op"])
    plan = e2["static_discover_unfolded"](body, "i", units)
    costs = {}
    for hits in (0, 1, 2, 50):
        base, rows = run_e2(e2, units, body, plan, 50, hits)
        entry = rows[ENTRY]
        costs[hits] = entry["W_rw"] + entry["W_plan"] + entry["W_run"] - base["W_run"]
    check(costs, {0: 44, 1: 13, 2: -18, 50: -1506}, "S1 adoption")

    def decide(a, b, legality="covered"):
        return admission(legality, costs[a], costs[b])

    yes = decide(50, 2)
    no = decide(1, 0)
    mixed = decide(2, 1)
    pending = decide(50, 2, "unknown")
    invalid = decide(50, 2, "invalid")
    check((yes, no, mixed, pending, invalid),
          ("qualified", "excluded", "unknown", "unknown", "excluded"), "bounds")
    check(admission("covered", 0, 0), "excluded", "strict threshold")
    check(admission("covered", -1, 0), "unknown", "upper bound touches zero")
    check(existence([mixed, no]), "unknown", "enumerated, cost pending")
    check(existence([pending, no]), "unknown", "enumerated, coverage pending")
    check(existence([mixed, pending, yes]), "found", "independent witness")
    check(existence([invalid, no]), "absent", "all excluded")
    check(existence([no], complete=False), "unknown", "early stop")
    print("E  S1 adoption bounds [-1506,-18], [13,44], [-18,13]:", yes, no, mixed)
    print("E  unresolved after enumeration: unknown    independent witness: found")


def check_trial(e2, units):
    builder = e2["ASTBuilder"]()
    expr = e2["build_g_15op"](builder)
    ref = builder.ref_t("trial")
    # This one measured record only covers its declared conditions.
    context = dict(x=3, method="E2", memory="empty", action="evaluate", units=units)
    trial, measured, _ = e2["eval_expr"](expr, {"x": context["x"]}, {}, units)
    check((trial, measured), (244, 15), "trial")

    def recorded_steps(task):
        if all(task.get(k) == v for k, v in context.items()):
            return measured
        return None

    for name in ("A", "B"):
        task = dict(context, name=name)
        check(recorded_steps(task), 15, "cross-task use of evidence")
    for field, value in (("x", 4), ("method", "other"), ("memory", "ready"),
                         ("action", "read"), ("units", e2["UnitModel"](alpha_loc=2))):
        check(recorded_steps({**context, field: value}), None, field)
    # The static count covers other integers too, even where this record does not.
    slots = {"trial": trial}
    spent = measured + units.local_op(1)
    check(spent, 17, "trial plus write, even if discarded")

    def consume(x, accepted=True, reusable=True):
        # Same expression and integer semantics throughout. x is its sole binding.
        hit = x == context["x"] and accepted and reusable
        value, steps, _ = e2["eval_expr"](ref if hit else expr, {"x": x}, slots, units)
        return value, steps, spent + steps

    check(consume(3), (244, 2, 19), "read the trial result")
    check(consume(3, accepted=False), (244, 15, 32), "not accepted")
    check(consume(3, reusable=False), (244, 15, 32), "reuse denied")
    check(consume(4), (308, expr.op_count(), 32), "different binding")
    print("F  trial + write = 17    with read = 19    with fresh evaluation = 32")
    print("F  subtotals only: evaluation, one-word write and optional read")


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable the archived assertions.")
    root = Path(__file__).resolve().parents[1]
    e2 = runpy.run_path(str(root / "E2/e2-loop-branch-discovery-20261124.py"))
    e3 = runpy.run_path(str(root / "E3/e3-element-merge-and-schedulability-20261125.py"))
    units = e2["UnitModel"]()
    check(units.local_op(1), 2, "one-word local action")
    check_defined(e3)
    check_readiness(e2, units)
    check_cost_information(e2, units)
    check_mixed_batch(e2, units)
    check_bounds(e2, units)
    check_trial(e2, units)
    print("PASS  A-F  (finite E2/E3 examples only)")


if __name__ == "__main__":
    main()
