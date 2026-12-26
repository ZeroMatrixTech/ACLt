#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Single-binding trial and direct reuse, with explicit E2 actions and start states."""

import sys
from collections import Counter
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from discovery import E2, U, discover, replay


def run(x, initial, trial_allowed, accepted, reusable, order):
    """Fixed element, method, meter, prebound slot for this x and supplied policy.

    Initial contents are either already accepted or absent. A trial writes a
    tentative result. Only eligible results publish the readiness flag.
    """
    b = E2["ASTBuilder"]()
    expr = E2["build_g_15op"](b)
    ref = b.ref_t("answer")
    slots = {} if initial is None else {"answer": initial}
    ready = initial is not None
    costs = Counter()
    observations = []
    calls = []

    def evaluate(node, name):
        value, steps, _ = E2["eval_expr"](node, {"x": x}, slots, U)
        costs[name] += steps
        calls.append(name)
        return value

    def probe():
        costs["flag_read"] += U.local_op(1)
        observations.append(ready)
        return ready

    # Compare from the same declared initial memory. Direct path knows its
    # initial state. The search path probes to discover availability.
    if order == "direct":
        hit = ready
    elif order in ("probe-first", "trial-first"):
        if order == "trial-first" and ready:
            raise ValueError("trial-first comparison is restricted to cold starts")
        hit = order == "probe-first" and probe()
        if not hit and trial_allowed:
            slots["answer"] = evaluate(expr, "trial")
            costs["write"] += U.local_op(1)
            if accepted and reusable:
                ready = True
                costs["flag_set"] += U.local_op(1)
            hit = probe()
    else:
        raise ValueError(order)

    spent = costs.total()
    answer = evaluate(ref, "read") if hit else evaluate(expr, "fresh")
    remaining = costs.total() - spent
    return answer, spent, remaining, costs.total(), observations, calls, costs


def reference(x):
    return sum((x + n) * (x + n + 1) for n in (1, 3, 5, 7))


def repeated(order, *, warm=False, trial=False, admit=True):
    """Same supplied 50-hit record, with a prebound input slot for g(3)."""
    b = E2["ASTBuilder"]()
    body = E2["build_g_15op"](b)
    ref = b.ref_t("answer")
    slots = {"answer": reference(3)} if warm else {}
    trace = (True,) * 50
    ready = warm
    prefix = Counter()
    plan = None

    def direct(node):
        # E2's taken branch has three common loop/branch/accumulation steps.
        values, steps = [], 0
        for _ in trace:
            value, work, _ = E2["eval_expr"](node, {"x": 3}, slots, U)
            values.append(value)
            steps += work + 3
        return values, steps

    original, baseline = direct(ref if warm else body)
    assert baseline == (250 if warm else 900)
    # The original above is an independent counterfactual, outside search.
    for action in order:
        if action == "trial" and trial:
            prefix["flag"] += U.local_op(1)
            if not ready:
                value, work, _ = E2["eval_expr"](body, {"x": 3}, {}, U)
                prefix["trial"] += work
                slots["answer"] = value
                prefix["write"] += U.local_op(1)
                if admit:
                    prefix["publish"] += U.local_op(1)
                    ready = True
        if action == "search":
            prefix["flag"] += U.local_op(1)
            if not ready:
                plan = discover(body, len(trace), len(trace), stop_on_first=True,
                                reverse=True, position_check="cardinality")
                prefix["search"] += plan.search

    # A proposal made against empty memory is stale after publication.
    if ready:
        values, remaining = direct(ref)
        path = "direct-read"
    else:
        assert plan and plan.chosen and plan.chosen.adopt < 0
        values, work, rewrite, planning, actions = replay(body, 3, trace, plan, plan.chosen)
        assert actions["writes"] == 1 and actions["reads"] == len(trace)
        remaining = work + rewrite + planning
        assert remaining - baseline == plan.chosen.adopt
        path = "entry"

    assert values == original == [244] * 50
    assert prefix["trial"] == (15 if trial and not warm else 0)
    total = prefix.total() + remaining
    print(order[0], warm, trial, admit, path, prefix["search"], prefix["trial"],
          prefix.total(), remaining, total, baseline, total - baseline)
    return prefix["search"], remaining, total


def check_order():
    print("first initial trial admit path search trial_work prefix remaining total direct difference")
    before = ("trial", "search")
    after = ("search", "trial")
    assert repeated(before, warm=True, trial=True) == (0, 250, 254)
    assert repeated(before) == (568, 277, 847)
    assert repeated(before, trial=True) == (0, 250, 273)
    assert repeated(after, trial=True) == (568, 250, 841)
    for order in (before, after):
        assert repeated(order, trial=True, admit=False) == (568, 277, 866)


def verify():
    print("x initial trial accepted reusable order probes calls prefix remaining total direct difference")
    cases = 0
    for x, warm, trial, accept, reuse, order in product(
            (-1, 0, 3, 4), (False, True), (False, True), (False, True),
            (False, True), ("probe-first", "trial-first")):
        if order == "trial-first" and (warm or not trial):
            continue
        initial = reference(x) if warm else None
        baseline = run(x, initial, False, accept, reuse, "direct")
        answer, prefix, remaining, total, probes, calls, ledger = run(
            x, initial, trial, accept, reuse, order)
        attempted = trial and not warm
        hit = warm or (attempted and accept and reuse)
        expected = [warm] if order == "probe-first" else []
        if attempted:
            expected.append(hit)
        assert answer == baseline[0] == reference(x)
        assert probes == expected
        assert calls == (["trial"] if attempted else []) + (["read"] if hit else ["fresh"])
        assert baseline[3] == (2 if warm else 15)
        assert prefix == len(expected) * 2 + (17 if attempted else 0) + (2 if attempted and hit else 0)
        assert remaining == (2 if hit else 15)
        assert total == prefix + remaining == ledger.total()
        cases += 1
        if x == 3 and reuse and (accept or (trial and not warm)) and not (warm and trial):
            print(x, warm, trial, accept, reuse, order, probes, calls, prefix, remaining,
                  total, baseline[3], total - baseline[3])
    print("memory cases", cases, "differences 0")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    verify()
    check_order()
