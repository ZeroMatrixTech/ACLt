# SPDX-License-Identifier: Apache-2.0
"""§4 #249. Compare independent branch candidates under the original E2 charges."""

from collections import Counter

from branch_stream import POLICIES, online
from check import SAMPLES, SEED, direct_domain, sample
from discovery import E2, U, WORD, discover, replay
from online import BODY, WINDOW, X


def delta(result):
    return result.chosen.adopt if result.chosen else 0


def verify(body, x, trace, totals):
    """Score a completed record. This is not the suffix used by online()."""
    n, h = len(trace), sum(trace)
    results = [
        discover(body, n, h, loop_policy=name) for name in POLICIES
    ]
    old, append, prefer, replace, prune = results
    # The new timing is offered once for every eligible loop group, never at root.
    _, domain = direct_domain(body)
    expected = {positions for positions, region, _ in domain if region == "loop"}
    inside = [p for p in append.plans if p.timing == "inside"]
    assert {frozenset(append.groups[p.sid].positions) for p in inside} == expected
    assert all(p.region == "loop" for p in inside) and len(inside) == len(expected)
    assert [p for p in append.plans if p.timing != "inside"] == old.plans
    assert set(append.plans) == set(prefer.plans)
    assert replace.plans == [p for p in append.plans if p.region == "root" or p.timing == "inside"]
    assert append.search == prefer.search == old.search + 7 * len(inside)
    assert replace.search == old.search - 12 * len(inside)
    # Same winner (including ties) without constructing every plan.
    assert prune.chosen == replace.chosen
    assert set(prune.plans) <= set(replace.plans)
    costs = prune.costs
    index = sum(old.costs[k] for k in ("visit", "key", "insert", "metadata", "positions", "groups"))
    assert costs["sigma_test"] == (len(old.groups) if h else 0)
    assert costs["bound"] == (sum(g.sigma > WORD for g in old.groups.values()) if h else 0)
    assert prune.search == index + 1 + costs["sigma_test"] + 10 * costs["bound"] + 9 * len(prune.plans)
    totals["cheaper"] += prune.search < replace.search
    totals["costlier"] += prune.search > replace.search
    if prune.search > replace.search:
        assert not prune.groups and prune.search == replace.search + 1
    for result in results:
        assert result.chosen == min((p for p in result.plans if p.adopt < 0),
                                    key=lambda p: p.adopt, default=None)
    assert delta(replace) == delta(prefer) == delta(append) <= delta(old)
    totals["records"] += 1
    totals["improved_adopt"] += delta(prefer) < delta(old)
    totals["newly_adopted"] += old.chosen is None and prefer.chosen is not None
    for name, result in zip(POLICIES, results, strict=True):
        totals[name + "_search"] += result.search
        totals[name + "_repaid"] += result.search + delta(result) < 0
        totals[name + "_cost"] += result.search + delta(result)

    if not inside:
        return results
    base = E2["run_loop_task"](body, x, n, trace.__getitem__, "baseline", U,
                               dict(selected_sid=None, selected_expr=None, occ_sid={}))
    outputs = [E2["eval_expr"](body, {"i": i, "x": x}, {}, U)[0] if hit else i + 1
               for i, hit in enumerate(trace)]
    controls = {(p.sid, p.timing): p for p in old.plans if p.region == "loop"}
    for plan in inside:
        group = append.groups[plan.sid]
        # Check the two differences against the legacy choices, including h=0.
        entry, first = (controls[plan.sid, t] for t in ("entry", "first"))
        assert entry.adopt - plan.adopt == (n - h) * (group.sigma + WORD)
        assert first.adopt - plan.adopt == (n + 2 * h + 1) * WORD
        values, work, rw, planning, events = replay(body, x, trace, append, plan)
        disc = dict(selected_sid=plan.sid, selected_expr=group.expr,
                    occ_sid=append.ids, W_search=0)
        ref = E2["run_loop_task"](body, x, n, trace.__getitem__, "lift_in_branch", U, disc)
        assert values == outputs and sum(values) == ref["acc"] == base["acc"]
        assert events == Counter(writes=h, reads=plan.reads)
        assert plan.checks == 0 and ref["g_execs"] == h
        assert work == ref["W_run"] and work - base["W_run"] == plan.run_delta
        assert rw == ref["W_rw"] == plan.rewrite
        assert planning == ref["W_plan"] == plan.planning
        assert plan.adopt == work - base["W_run"] + rw + planning
        totals["inside_replays"] += 1
    return results


def sweep():
    # The number of hits determines the scores here. No suffix is supplied.
    print("prefix_hits policy plans search timing adopt")
    last = {}
    totals = Counter()
    for h in range(WINDOW + 1):
        results = verify(BODY, X, [True] * h + [False] * (WINDOW - h), totals)
        for name, result in zip(POLICIES, results, strict=True):
            timing = result.chosen.timing if result.chosen else "direct"
            if last.get(name) != timing or h == WINDOW:
                print(h, name, len(result.plans), result.search, timing, delta(result))
            last[name] = timing
    print("prefixes", totals["records"], "inside_replays", totals["inside_replays"])


def sensitivity():
    # Do not credit pruning with a different traversal order or position tariff.
    print("positions grouped reverse replace_search prune_search rewrite planning")
    for mode in ("legacy", "cardinality", "probe"):
        for grouped, reverse in ((False, False), (True, False), (True, True)):
            options = dict(position_check=mode, grouped=grouped, reverse=reverse)
            full, fast = (discover(BODY, WINDOW, WINDOW, loop_policy=p, **options)
                          for p in ("replace", "prune"))
            assert full.chosen == fast.chosen
            values, work, rw, plan, _ = replay(BODY, X, [True] * WINDOW, fast, fast.chosen)
            assert values == [8 * i * i + 72 * i + 204 for i in range(WINDOW)]
            assert work - 36 * WINDOW + rw + plan == fast.chosen.adopt
            print(mode, int(grouped), int(reverse), full.search, fast.search, rw, plan)


def edge_cases():
    b = E2["ASTBuilder"]()

    def chain(var, length):
        value = b.var(var)
        for i in range(1, length + 1):
            value = b.add(value, b.const(i))
        return value

    # Small groups can win with enough copies. Positive savings can also tie.
    left = chain("i", 4)
    for _ in range(6):
        left = b.add(left, chain("i", 4))
    tie = b.add(left, chain("x", 14))
    for reverse in (False, True):
        for early in (False, True):
            full, fast = (discover(tie, WINDOW, 8, loop_policy=p, reverse=reverse,
                                   stop_on_first=early) for p in ("replace", "prune"))
            assert full.chosen == fast.chosen and fast.chosen.adopt == -3
            assert fast.chosen.region == ("root" if reverse else "loop")

    leaf = b.var("x")
    for mode in ("legacy", "cardinality", "probe"):
        for grouped in (False, True):
            try:
                discover(b.add(leaf, leaf), WINDOW, 0, position_check=mode,
                         grouped=grouped, loop_policy="prune")
            except ValueError as exc:
                assert "occurrence" in str(exc)
            else:
                raise AssertionError("a zero-hit prefix must not bypass validation")


def short_records():
    totals = Counter()
    for i in range(SAMPLES):
        verify(*sample(i), totals)
    print("short_seed", SEED, "records", totals["records"], "inside_replays", totals["inside_replays"])
    print("improved_adopt", totals["improved_adopt"], "newly_adopted", totals["newly_adopted"])
    print("prune_vs_replace cheaper", totals["cheaper"], "costlier", totals["costlier"])
    print("policy repaid search total_cost_over_direct")
    for name in POLICIES:
        print(name, totals[name + "_repaid"], totals[name + "_search"], totals[name + "_cost"])


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    edge_cases()
    sensitivity()
    sweep()
    online()
    short_records()
