# SPDX-License-Identifier: Apache-2.0
"""§4 #248: reuse a selected plan across tasks, never a computed value."""

from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
from itertools import combinations, pairwise
from random import Random

from check import mixed_body
from discovery import E2, U, Group, Plan, Search, discover, replay


@dataclass
class Ledger:
    direct: int = 0
    adopted: int = 0
    fresh_search: int = 0
    reuse_search: int = 0
    misses: int = 0
    hits: int = 0
    evictions: int = 0
    no_plan: int = 0
    rounds: int = 0

    def net(self, miss=0, hit=0, evict=0, count=0, lookup=0):
        extra = (miss * (self.misses - self.no_plan) + hit * self.hits
                 + evict * self.evictions + count * self.rounds + lookup * self.no_plan)
        return self.direct - self.adopted - self.reuse_search - extra


@dataclass
class Selection:
    """The subset replay reads, with only the selected occurrence IDs."""
    chosen: Plan
    groups: dict[int, Group]
    ids: dict[int, int] | None
    position_check: str


def select(result: Search):
    p = result.chosen
    group = result.groups[p.sid]
    # Grouped search already has the selected map. Do not rebuild or copy it.
    ids = None if result.ids is None else dict.fromkeys(group.positions, p.sid)
    return Selection(p, {p.sid: group}, ids, result.position_check)


def experiment(templates, requests, *, capacity=1, strategy="full", mode="legacy"):
    # Fixed expression registry, search order, position mode and units per stream.
    if capacity < 1:
        raise ValueError("positive capacity required")
    options = {
        "full": {},
        "early": dict(stop_on_first=True),
        "group_reverse": dict(grouped=True, reverse=True, stop_on_first=True),
    }[strategy]
    cache = OrderedDict()
    bill = Ledger()
    for x, (name, version, trace) in enumerate(requests, start=3):
        body = templates[name, version]
        n, hits = len(trace), sum(trace)
        key = name, version, n, hits
        base = E2["run_loop_task"](body, x, n, trace.__getitem__, "baseline", U,
                                   dict(selected_sid=None, selected_expr=None, occ_sid={}))
        expected = [E2["eval_expr"](body, {"x": x, "i": i}, {}, U)[0] if taken else i + 1
                    for i, taken in enumerate(trace)]
        assert sum(expected) == base["acc"]
        bill.direct += base["W_run"]
        bill.rounds += n

        def execute(record):
            if record.chosen is None:
                return base["W_run"]
            p = record.chosen
            values, work, rw, plan, _ = replay(body, x, trace, record, p)
            assert values == expected
            assert (work - base["W_run"], rw, plan) == (p.run_delta, p.rewrite, p.planning)
            return work + rw + plan

        def search():
            return discover(body, n, hits, position_check=mode, **options)

        # Independent per-task control. Its search is never used to fill the cache.
        fresh = search()
        fresh_work = execute(fresh)
        bill.fresh_search += fresh.search
        if key in cache:
            bill.hits += 1
            cache.move_to_end(key)
            record = cache[key]
        else:
            bill.misses += 1
            result = search()
            bill.reuse_search += result.search
            record = result
            if result.chosen is not None:
                record = select(result)
                if len(cache) == capacity:
                    cache.popitem(last=False)
                    bill.evictions += 1
                cache[key] = record
            else:
                bill.no_plan += 1
            del result
        assert record.chosen == fresh.chosen
        work = execute(record)
        assert work == fresh_work
        bill.adopted += work
        yield replace(bill)


def repeat(templates, task):
    print("strategy mode k direct fresh reuse net fee_net fee_net_with_count")
    # Fixed expectations for A. The three thresholds differ in how overhead is billed.
    for strategy, mode, search, gain, thresholds in [
        ("full", "legacy", 1476, 885, (2, 2, 2)),
        ("full", "cardinality", 1620, 864, (2, 2, 3)),
        ("full", "probe", 2019, 864, (3, 3, 3)),
        ("early", "legacy", 1149, 53, (22, 32, None)),
        ("early", "cardinality", 1537, 864, (2, 2, 3)),
        ("early", "probe", 1936, 864, (3, 3, 3)),
        ("group_reverse", "cardinality", 1070, 864, (2, 2, 2)),
    ]:
        stream = experiment(templates, [task] * 32, strategy=strategy, mode=mode)
        for k, b in enumerate(stream, 1):
            assert (b.misses, b.hits, b.evictions) == (1, k - 1, 0)
            assert (b.direct, b.adopted) == (3600 * k, (3600 - gain) * k)
            assert (b.fresh_search, b.reuse_search) == (k * search, search)
            nets = b.net(), b.net(15, 16), b.net(15, 16, count=1)
            free = k * gain - search
            paid = free - 15 - (k - 1) * 16
            assert nets == (free, paid, paid - 100 * k)
            for value, first in zip(nets, thresholds):
                assert (value > 0) == (first is not None and k >= first)
            if strategy == "full" and mode == "legacy" and k == 2:
                assert [b.net(15, fee) for fee in (278, 279, 280)] == [1, 0, -1]
            if k in (1, 2, 3, 31, 32) or (gain == 53 and k in (21, 22)):
                print(strategy, mode, k, b.direct,
                      b.adopted + b.fresh_search, b.adopted + b.reuse_search, *nets)


def orders(templates, a, other):
    """All eight-task streams with four copies of each template."""
    counts = Counter()
    net_by_order = {}
    for positions in combinations(range(8), 4):
        requests = [a if i in positions else other for i in range(8)]
        switches = sum(left != right for left, right in pairwise(requests))
        counts[switches] += 1
        for capacity in (1, 2):
            bill = list(experiment(templates, requests, capacity=capacity))[-1]
            expected = (1 + switches, 7 - switches, switches) if capacity == 1 else (2, 6, 0)
            assert (bill.misses, bill.hits, bill.evictions) == expected
            paid = bill.net(15, 16, evict=2, lookup=6)
            assert paid == (5477 - 1477 * switches if capacity == 1 else 4002)
            net_by_order[switches, capacity] = paid
    assert [counts[t] for t in range(1, 8)] == [2, 6, 18, 18, 18, 6, 2]
    print("switches orders fee_net_cap1 fee_net_cap2")
    for switches, count in sorted(counts.items()):
        print(switches, count, net_by_order[switches, 1], net_by_order[switches, 2])


def main():
    if not __debug__:
        raise SystemExit("run without -O")
    builder = E2["ASTBuilder"]()
    builder.const(0)  # same shape, shifted occurrence IDs for A v2
    b = E2["ASTBuilder"]()
    g = E2["build_g_15op_all_variant"]
    templates = {
        ("A", 1): mixed_body()[0],
        ("A", 2): mixed_body(builder)[0],
        ("B", 1): b.add(b.mul(b.var("x"), b.const(2)), b.add(g(b), g(b))),
        ("C", 1): E2["build_g_15op"](E2["ASTBuilder"]()),
    }
    all_hits = [True] * 100
    a, v2, other = ("A", 1, all_hits), ("A", 2, all_hits), ("B", 1, all_hits)
    repeat(templates, a)

    # Here the selected expression itself changes value as x changes.
    varying = ("C", 1, all_hits)
    root = discover(templates["C", 1], 100, 100)
    assert root.chosen.region == "root" and root.groups[root.chosen.sid].inputs == {"x"}
    half = ("A", 1, [True, False] * 50)
    shifted = ("A", 1, [False, True] * 50)
    short = ("A", 1, all_hits + [False])
    empty = ("A", 1, [])
    blocked = [a] * 4 + [other] * 4
    shuffled = blocked.copy()
    Random(248).shuffle(shuffled)
    print("stream capacity misses hits evictions net fee_net")
    for name, requests, capacity, counts in [
        ("vary_x", [varying] * 3, 1, (1, 2, 0)),
        ("version", [a, v2, v2], 2, (2, 1, 0)),
        ("rounds", [a, short, short], 2, (2, 1, 0)),
        ("hits", [a, half, shifted], 2, (2, 1, 0)),
        ("no_plan", [empty, empty], 1, (2, 0, 0)),
        ("blocked", blocked, 1, (2, 6, 1)),
        ("alternate", [a, other] * 4, 1, (8, 0, 7)),
        ("alternate", [a, other] * 4, 2, (2, 6, 0)),
        ("lru", [a, other, a, v2, a], 2, (3, 2, 1)),
        ("shuffle248", shuffled, 1, (5, 3, 4)),
    ]:
        bill = list(experiment(templates, requests, capacity=capacity))[-1]
        actual = bill.misses, bill.hits, bill.evictions
        assert actual == counts
        paid = bill.net(15, 16, evict=2, lookup=6)
        if name == "no_plan":
            assert bill.no_plan == 2 and paid == -2 * (1476 + 6)
        if name in ("blocked", "alternate", "shuffle248"):
            assert paid == 8 * 885 - 1491 * bill.misses - 16 * bill.hits - 2 * bill.evictions
        print(name, capacity, *actual, bill.net(), paid)
    orders(templates, a, other)


if __name__ == "__main__":
    main()
