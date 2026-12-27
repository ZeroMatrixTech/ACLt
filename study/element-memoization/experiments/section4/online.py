# SPDX-License-Identifier: Apache-2.0
"""§4 #249: one prefix decision, two placements of the selected expression."""

from dataclasses import dataclass

from check import mixed_body
from discovery import E2, U, WORD, discover

BODY = mixed_body()[0]
X = 3
WINDOW = 64


@dataclass
class Ledger:
    direct: int = 0
    entry: int = 0
    inside: int = 0
    monitor: int = 2  # initialize the prefix counter
    switch: int = 0
    search: int = 0
    rewrite: int = 0
    planning: int = 0
    hits: int = 0  # suffix only, for reporting
    misses: int = 0

    def net(self, dispatch=0):
        overhead = self.monitor + self.switch + self.search + self.rewrite + self.planning
        budget = self.direct - overhead - dispatch * (self.hits + self.misses)
        return budget - self.entry, budget - self.inside


def step(body, env, taken, slot):
    if not taken:
        return env["i"] + 1, 4  # loop, branch, i+1, accumulate
    value, work, _ = E2["eval_expr"](body, env, slot, U)
    return value, work + 3


def fill(expr, env):
    value, work, _ = E2["eval_expr"](expr, env, {}, U)
    return {"t": value}, work + WORD


def run(rounds):
    """Each next callback signals a round exists. Only calling it reveals the branch."""
    bill = Ledger()
    observed = 0
    for i, condition in enumerate(rounds):
        env = {"i": i, "x": X}
        if i < WINDOW:
            taken = condition()
            if not taken:
                raise ValueError("this paired experiment requires an all-hit prefix")
            observed += 1
            bill.monitor += 2  # one comparison and one hit increment
            _, work = step(BODY, env, taken, {})
            bill.direct += work
            bill.entry += work
            bill.inside += work
            continue

        if i == WINDOW:
            result = discover(BODY, i, observed)
            p = result.chosen
            assert (p.region, p.timing) == ("loop", "entry")
            expr = result.groups[p.sid].expr
            bill.search = result.search
            rewritten, bill.rewrite = E2["rewrite_replace_sid"](BODY, p.sid, result.ids, "t", U)
            bill.planning = WORD
            bill.switch = 3  # assumed one-time trigger and transfer

        entry_slot, cost = fill(expr, env)
        bill.entry += cost
        taken = condition()
        inside_slot = {}
        if taken:
            bill.hits += 1
            inside_slot, cost = fill(expr, env)
            bill.inside += cost
        else:
            bill.misses += 1
        direct, work = step(BODY, env, taken, {})
        bill.direct += work
        entry, work = step(rewritten, env, taken, entry_slot)
        bill.entry += work
        inside, work = step(rewritten, env, taken, inside_slot)
        bill.inside += work
        # Expanded expression for x=3, using the original (not suffix-relative) i.
        expected = 8 * i * i + 72 * i + 204 if taken else i + 1
        assert entry == inside == direct == expected, i
    return bill


def conditions(trace):
    """Reject looking ahead or reading any condition twice."""
    consumed = 0
    for i in range(len(trace)):
        def reveal(index=i):
            nonlocal consumed
            assert consumed == index
            consumed += 1
            return trace[index]
        yield reveal
        assert consumed == i + 1


def check(name, trace):
    b = run(conditions(trace))
    # The test harness can inspect the complete trace only after the run.
    base = E2["run_loop_task"](BODY, X, len(trace), trace.__getitem__, "baseline", U,
                               dict(selected_sid=None, selected_expr=None, occ_sid={}))
    assert b.direct == base["W_run"]
    suffix = trace[WINDOW:]
    h = sum(suffix)
    m = len(suffix) - h
    assert (b.hits, b.misses) == (h, m)
    assert b.monitor == 2 + 2 * min(WINDOW, len(trace))
    expected = (1476, 13, 2, 3) if suffix else (0, 0, 0, 0)
    assert (b.search, b.rewrite, b.planning, b.switch) == expected
    common = 9 * h - 1624 if suffix else -b.monitor
    assert b.net() == (common - 17 * m, common)
    assert b.net(1) == (common - 17 * m - len(suffix), common - len(suffix))
    print(name, h, m, b.direct, b.direct - b.entry, b.direct - b.inside,
          b.monitor, b.switch, b.search, b.rewrite, b.planning, *b.net(), *b.net(1))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    print("case H M direct saved_entry saved_inside monitor switch search rw plan net_entry net_inside",
          "dispatch_entry dispatch_inside")
    prefix = [True] * WINDOW
    check("short", prefix[:-1])
    check("stop", prefix)
    check("first_miss", prefix + [False])
    check("miss960", prefix + [False] * 960)
    for h in (180, 181, 203, 204, 436):
        check(f"hit{h}", prefix + [True] * h)
    check("mixed", prefix + ([True] * 47 + [False]) * 4)
    check("front_miss", prefix + [False] * 4 + [True] * 188)
