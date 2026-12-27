#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Bridge the #243 single-loop implementation to the independent nested oracle."""

import sys
from pathlib import Path

import oracle
from admission import enumerate_plans, find

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from discovery import E2, discover, replay


def mixed():
    b = E2["ASTBuilder"]()
    g = E2["build_g_15op_all_variant"]
    body = b.add(b.add(g(b), g(b)), b.add(b.var("x"), b.const(1)))
    paths = {}

    def convert(node, path):
        paths[node.occ] = path
        if not node.args:
            return "k" if node.val == "i" else node.val
        return ({"add": "+", "mul": "*"}[node.op],
                convert(node.args[0], path + (0,)), convert(node.args[1], path + (1,)))

    return body, convert(body, ()), paths


def key(search, plan, paths):
    positions = tuple(sorted(paths[p] for p in search.groups[plan.sid].positions))
    return positions, (0 if plan.region == "root" else 2), plan.timing


def check(trace, show=False):
    body, tree, paths = mixed()
    # One row. Omit the synthetic outer region. Inner k is the E2 loop index.
    rows = (trace,)
    expected = {k: v for k, v in oracle.domain(tree).items() if k[1] != 1}
    plans = [(k, p) for k, p in enumerate_plans(tree, 3, rows) if k[1] != 1]
    result = discover(body, len(trace), sum(trace))
    actual = [key(result, p, paths) for p in result.plans]
    assert len(actual) == len(set(actual)) == len(expected) == 32
    assert set(actual) == set(expected) == {k for k, _ in plans}
    assert [k for k, _ in plans] == actual
    base, before, _, _ = oracle.execute(tree, 3, rows)
    outputs = [i + 1 if y is None else y for i, y in enumerate(base)]
    if show:
        assert sum(outputs) == 3003600
        print("positions region timing checks reads setup run_delta adoption output")
    for (k, score), p in zip(plans, result.plans, strict=True):
        values, after, _, _ = oracle.execute(tree, 3, rows, k, expected[k])
        delivered, steps, rewrite, planning, actions = replay(body, 3, trace, result, p)
        assert values == base and outputs == delivered
        assert score.lower == score.upper == p.adopt == after.total() - before.total()
        assert p.adopt == steps - (before.total() + 3 * sum(trace) + 4 * trace.count(False)) + rewrite + planning
        assert (actions["checks"], actions["reads"]) == (p.checks, p.reads)
        if show:
            positions = ",".join(map(str, result.groups[p.sid].positions))
            print(positions, p.region, p.timing, p.checks, p.reads, rewrite + planning,
                  p.run_delta, p.adopt, sum(delivered))

    assert find(plans, 1)[0] == "unknown"
    state, witness, checked = find(plans)
    early = discover(body, len(trace), sum(trace), stop_on_first=True)
    assert early.plans == result.plans[:checked]
    if early.chosen:
        assert state == "found" and key(early, early.chosen, paths) == witness
    else:
        assert state == "absent" and checked == 32
    if show:
        assert (checked, early.search, early.chosen.adopt) == (13, 1149, -53)
        assert result.search == 1476 and result.chosen.adopt == -885
        print("limit=1 unknown; continued", state, "checked", checked)
    print("N hits mode checked outcome search adoption full output")
    for mode, r in [("early", early), ("all", result)]:
        delta = r.chosen.adopt if r.chosen else 0
        print(len(trace), sum(trace), mode, len(r.plans), state, r.search, delta,
              r.search + delta, sum(outputs))

    if show:
        # Same order. Count the position check and measured rewrite probes too.
        for stop, n, cost in [(True, 29, 1537), (False, 32, 1620)]:
            search = discover(body, len(trace), sum(trace), stop_on_first=stop,
                              position_check="cardinality")
            assert (len(search.plans), search.search) == (n, cost)
            assert [key(search, p, paths) for p in search.plans] == actual[:n]
            for p in search.plans:
                values, steps, rw, planning, actions = replay(body, 3, trace, search, p)
                assert outputs == values
                assert steps - 3600 + rw + planning == p.adopt
                k = key(search, p, paths)
                assert p.adopt == dict(plans)[k].lower + 3 * actions["position_probes"]
            winner = search.chosen
            assert winner.adopt == -864
            if stop:
                assert all(p.adopt >= 0 for p in search.plans[:-1])
                assert winner == search.plans[-1]
            print(100, 100, "checked-early" if stop else "checked-all", n, "found",
                  cost, winner.adopt, cost + winner.adopt, sum(outputs))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    check((True,) * 100, show=True)
    check((False, True) * 50)
    check((False,) * 100)
    check(())
