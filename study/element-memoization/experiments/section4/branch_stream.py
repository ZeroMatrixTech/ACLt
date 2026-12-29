# SPDX-License-Identifier: Apache-2.0
"""#249: execute only the selected suffix. Compare with direct evaluation afterwards."""

from collections import Counter
from itertools import chain, islice, product

from discovery import E2, U, discover, replay
from online import BODY, WINDOW, X, conditions, step

POLICIES = ("original", "append", "prefer", "replace", "prune")


def execute(body, rounds, policy):
    """Each iterator item signals existence. Only the callback reveals the bit."""
    rounds = iter(rounds)
    costs = Counter(monitor=2)
    values = []
    hits = 0
    for i, condition in enumerate(islice(rounds, WINDOW)):
        taken = condition()
        hits += taken
        costs["monitor"] += 2
        value, work = step(body, {"x": X, "i": i}, taken, {})
        values.append(value)
        costs["direct"] += work

    first = next(rounds, None)
    if first is None:
        return values, costs, None
    result = discover(body, WINDOW, hits, loop_policy=policy)
    costs.update(trigger=1, search=result.search)
    suffix = chain((first,), rounds)
    plan = result.chosen
    if plan is None:
        for i, condition in enumerate(suffix, WINDOW):
            value, work = step(body, {"x": X, "i": i}, condition(), {})
            values.append(value)
            costs["direct"] += work
    else:
        tail, work, rewrite, planning, _ = replay(
            body, X, suffix, result, plan, start=WINDOW, deferred=True)
        values.extend(tail)
        costs.update(transfer=2, rewrite=rewrite, planning=planning, run=work)
    return values, costs, plan


def check(body, bits):
    runs = [execute(body, conditions(bits), p) for p in POLICIES]
    base = E2["run_loop_task"](body, X, len(bits), bits.__getitem__, "baseline", U,
                               dict(selected_sid=None, selected_expr=None, occ_sid={}))
    expected = [E2["eval_expr"](body, {"x": X, "i": i}, {}, U)[0] if bit else i + 1
                for i, bit in enumerate(bits)]
    assert sum(expected) == base["acc"]
    rows = {}
    for name, (values, costs, plan) in zip(POLICIES, runs, strict=True):
        assert values == expected
        assert costs["monitor"] == 2 + 2 * min(WINDOW, len(bits))
        assert (costs["search"] > 0) == (len(bits) > WINDOW)
        assert costs["transfer"] == 2 * int(plan is not None)
        if plan:
            assert (costs["rewrite"], costs["planning"]) == (plan.rewrite, plan.planning)
        rows[name] = plan, costs["search"], base["W_run"] - costs.total()
    assert rows["replace"][0] == rows["prune"][0]
    return rows


def paired(tail):
    rows = check(BODY, [True] * WINDOW + tail)
    h, m = sum(tail), tail.count(False)
    for name, (plan, search, net) in rows.items():
        if not tail:
            assert (plan, search, net) == (None, 0, -130)
            continue
        entry = name in ("original", "append")
        assert plan.region == "loop" and plan.timing == ("entry" if entry else "inside")
        assert net == 9 * h - (17 * m if entry else 0) - 148 - search
    return [row[2] for row in rows.values()]


def fixed_prefix():
    print("suffix dispatch", *POLICIES)
    for name, tail in (("stop", []), ("miss6", [False] * 6), ("miss7", [False] * 7),
                       ("miss960", [False] * 960), ("hit436", [True] * 436),
                       ("mixed", [True] * 188 + [False] * 4),
                       ("front_miss", [False] * 4 + [True] * 188)):
        net = paired(tail)
        print(name, 0, *net)
        print(name, 1, *(v - len(tail) for v in net))

    # Derive the thresholds from the measured overhead, then execute both sides.
    fixed = [9 - v for v in paired([True])]
    for dispatch in (0, 1):
        limits = [amount // (9 - dispatch) + 1 for amount in fixed]
        trials = {n: paired([True] * n) for k in set(limits) for n in (k - 1, k)}
        for i, k in enumerate(limits):
            assert trials[k - 1][i] <= dispatch * (k - 1) and trials[k][i] > dispatch * k
        print("first_profitable_all_hits", dispatch, *limits)


def competition():
    # A longer invariant can pay off on a long suffix even when its prefix lost.
    b = E2["ASTBuilder"]()
    g = E2["build_g_15op_all_variant"]
    pair = b.add(g(b), g(b))
    right = b.var("x")
    for _ in range(12):
        right = b.add(right, b.const(1))
    body = b.add(pair, right)
    prefix = [True, False] * 32
    start = check(body, prefix + [False])
    for name, (plan, search, net) in start.items():
        print("competition", name, plan.region, plan.timing, plan.adopt, search, net)
    assert start["original"][0].region == "root"
    assert start["prune"][0].timing == "inside"
    cross = start["prune"][2] - start["original"][2]
    assert cross > 1
    for h in (cross - 1, cross, cross + 1, 1000):
        rows = check(body, prefix + [True] * h)
        for name, (plan, search, net) in rows.items():
            assert (plan, search) == start[name][:2]
            assert net == start[name][2] + (10 if plan.region == "root" else 9) * h
        print("competition_hits", h, *(r[2] for r in rows.values()))


def online():
    for n in (0, 1, 63, 64):
        for plan, search, net in check(BODY, [True] * n).values():
            assert (plan, search, net) == (None, 0, -2 - 2 * n)
    for n in range(1, 6):
        for bits in product((False, True), repeat=n):
            paired(list(bits))
    # Include no adoption, first use, and both sides of every timing change.
    for h in range(WINDOW + 1):
        prefix = [True] * h + [False] * (WINDOW - h)
        a = check(BODY, prefix + [False, True])
        b = check(BODY, prefix + [True, False])
        assert a == b
    fixed_prefix()
    competition()
