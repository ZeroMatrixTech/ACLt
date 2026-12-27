# SPDX-License-Identifier: Apache-2.0
"""§4 position validation, including failures and actual E2 rewrite probes."""

from collections import Counter
from dataclasses import replace
from itertools import combinations

from check import SAMPLES, SEED, balance, mixed_body, sample
from discovery import E2, U, _build_index, discover, replay

MODES = ((False, "probe"), (False, "cardinality"), (True, "probe"), (True, "cardinality"))


def run(body, x, trace, verbose=False):
    n, hits = len(trace), sum(trace)
    base = E2["run_loop_task"](body, x, n, trace.__getitem__, "baseline", U,
                               dict(selected_sid=None, selected_expr=None, occ_sid={}))
    runs = {}
    for grouped, mode in MODES:
        result = discover(body, n, hits, reverse=True, stop_on_first=True,
                          grouped=grouped, position_check=mode)
        runs[grouped, mode] = result
        ref = runs[False, "probe"]
        assert result.plans == ref.plans and result.chosen == ref.chosen
        assert result.costs["position_type"] == body.node_count()
        if mode == "cardinality":
            assert not result.costs["position_probe"] and not result.costs["position_reserve"]
            assert result.ids == runs[grouped, "probe"].ids
            assert result.groups == runs[grouped, "probe"].groups
        p = result.chosen
        if p:
            values, work, rw, planning, actions = replay(body, x, trace, result, p)
            assert sum(values) == base["acc"]
            assert (work - base["W_run"], rw, planning) == (p.run_delta, p.rewrite, p.planning)
            assert work + rw + planning + result.search - base["W_run"] == balance(result)
        if verbose:
            assert p and p.sid == 23 and p.timing == "entry" and len(result.plans) == 3
            assert actions["position_probes"] == 7 and rw == 34 and planning == 2
            print(n, "group" if grouped else "global", mode, base["acc"], base["W_run"],
                  result.search, work, rw, planning, p.adopt, balance(result))
            if n == 100:
                print(dict(result.costs))
    return runs


def invalid():
    b = E2["ASTBuilder"]()
    left, right = b.add(b.var("i"), b.const(1)), b.mul(b.var("x"), b.const(2))
    body = b.add(left, right)
    other = replace(b.add(b.var("i"), b.const(1)), occ=left.occ)
    bad = {
        "cross_group": replace(body, args=(left, replace(right, occ=left.occ))),
        "same_group": replace(body, args=(left, other)),
        "leaf_leaf": b.add(left.args[0], replace(right.args[1], occ=left.args[0].occ)),
        "leaf_op": b.add(left, replace(right.args[0], occ=left.occ)),
        "ancestor": replace(body, occ=left.args[1].occ),
        "reused_node": b.add(right, right),
        "bool": replace(body, occ=True),
    }
    print("rejected case index check visited billed_before_rejection")
    for name, expr in bad.items():
        for grouped, mode in MODES:
            costs = Counter()
            try:
                _build_index(expr, costs, grouped=grouped, position_check=mode)
            except ValueError as exc:
                assert "occurrence IDs" in str(exc)
            else:
                raise AssertionError((name, grouped, mode))
            if mode == "cardinality" and name != "bool":
                assert costs["visit"] == expr.node_count() and costs["position_count"] == 3
            if mode == "probe" and name != "bool":
                assert costs["position_probe"] == 3 * costs["visit"]
            assert not costs["score"]
            print(name, "group" if grouped else "global", mode, costs["visit"], costs.total())
    # No assumption of density, positive IDs, or creation in traversal order.
    sparse = replace(body, occ=-8, args=(right, replace(left, occ=4000)))
    run(sparse, 3, [True, False])


def collide_pairs(body):
    """Make each pair in the mixed input share an ID, without changing its shape."""
    def walk(e):
        yield e.occ
        for child in e.args:
            yield from walk(child)

    def collide(e, src, dst):
        occ = dst if e.occ == src else e.occ
        return replace(e, occ=occ, args=tuple(collide(c, src, dst) for c in e.args))

    pairs = 0
    for src, dst in combinations(walk(body), 2):
        bad = collide(body, src, dst)
        for grouped, mode in MODES:
            try:
                discover(bad, 100, 100, reverse=True, stop_on_first=True,
                         grouped=grouped, position_check=mode)
            except ValueError as exc:
                assert "occurrence IDs" in str(exc)
            else:
                raise AssertionError((src, dst, grouped, mode))
        pairs += 1
    assert pairs == 2211
    print("mixed duplicate pairs", pairs, "rejected in all", len(MODES), "modes")


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    invalid()
    body, _, _ = mixed_body()
    collide_pairs(body)
    print("N index check acc baseline search run rewrite plan adopt full")
    for n in (100, 122, 123, 126, 127):
        runs = run(body, 3, [True] * n, True)
        if n == 100:
            fused = runs[False, "cardinality"]
            assert fused.ids is not None and len(fused.ids) == 67
            assert not fused.costs["position_set"] and fused.costs["positions"] == 201
            assert [balance(runs[m]) for m in MODES] == [639, 240, 404, 206]
        assert (balance(runs[True, "cardinality"]) < 0) == (n >= 123)
        assert (balance(runs[False, "cardinality"]) < 0) == (n >= 127)
    totals = Counter()
    for number in range(SAMPLES):
        try:
            runs = run(*sample(number))
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        for key, result in runs.items():
            totals[key] += result.search
        totals["adopted"] += int(runs[False, "probe"].chosen is not None)
        totals["paid_any"] += int(any(balance(r) < 0 for r in runs.values()))
    print("paired seed", SEED, "samples", SAMPLES, "adopted", totals["adopted"],
          "paid_any", totals["paid_any"])
    for grouped, mode in MODES:
        print("search", "group" if grouped else "global", mode, totals[grouped, mode])


if __name__ == "__main__":
    main()
