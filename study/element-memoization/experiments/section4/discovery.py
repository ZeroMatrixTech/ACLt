# SPDX-License-Identifier: Apache-2.0
"""§4 finite-record search over the then-expression of one E2 loop."""

import runpy
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

E2 = runpy.run_path(str(Path(__file__).parent.parent / "E2/e2-loop-branch-discovery-20261124.py"))
Expr = E2["Expr"]
U = E2["UnitModel"]()
WORD = U.local_op(1)


@dataclass
class Group:
    expr: Expr
    positions: list[int] | dict[int, int]
    sigma: int
    inputs: frozenset[str]


@dataclass(frozen=True)
class Plan:
    sid: int
    region: str
    timing: str
    reads: int
    checks: int
    run_delta: int
    rewrite: int
    planning: int
    adopt: int


@dataclass
class Search:
    ids: dict[int, int] | None
    groups: dict[int, Group]
    plans: list[Plan]
    chosen: Plan | None
    costs: Counter

    @property
    def search(self):
        return self.costs.total()


def index(body, costs):
    """Keep the original two-value global index entry point."""
    ids, groups, _ = _build_index(body, costs, grouped=False)
    return ids, groups


def _build_index(body, costs, *, grouped):
    """Intern original positions in postorder. No parent/dominance pruning."""
    keys, groups = {}, {}
    ids = None if grouped else {}
    seen = set() if grouped else ids  # input validation only

    def visit(e):
        costs["visit"] += 1
        if type(e.occ) is not int or e.occ in seen:
            raise ValueError("expected distinct integer occurrence IDs")
        if grouped:
            seen.add(e.occ)
        else:
            ids[e.occ] = None  # reserve before visiting children
        if e.op in ("add", "mul") and len(e.args) == 2:
            left, left_inputs, left_ops = visit(e.args[0])
            right, right_inputs, right_ops = visit(e.args[1])
            key = (e.op, left, right)
            inputs = left_inputs | right_inputs
            sigma = 1 + left_ops + right_ops
            costs["metadata"] += 1 + len(inputs) + 2  # union and two additions
        elif e.op == "var" and e.val in ("x", "i") and not e.args:
            key, inputs, sigma = (e.op, e.val), frozenset([e.val]), 0
            costs["metadata"] += 1
        elif e.op == "const" and type(e.val) is int and not e.args:
            key, inputs, sigma = (e.op, e.val), frozenset(), 0
            costs["metadata"] += 1
        else:
            raise ValueError("only integer leaves, x, i, add and mul are supported")
        costs["key"] += U.local_op(len(key))
        if key not in keys:
            keys[key] = len(keys)
            costs["insert"] += U.local_op(len(key) + 1)
        sid = keys[key]
        if ids is not None:
            ids[e.occ] = sid
            costs["positions"] += U.local_op(2)  # occurrence -> sid
        if sigma:
            if sid not in groups:
                groups[sid] = Group(e, {} if grouped else [], sigma, inputs)
                costs["groups"] += U.local_op(3)  # representative, sigma, input set handle
            positions = groups[sid].positions
            if grouped:
                # A non-member returns None in E2's .get(), including leaves.
                positions[e.occ] = sid
                costs["groups"] += U.local_op(2)
            else:
                positions.append(e.occ)
                costs["groups"] += WORD
        return sid, inputs, sigma

    _, _, ops = visit(body)
    if grouped:
        # Count original nodes without consulting validation data or test counters.
        costs["size"] += 2
        return ids, groups, 2 * ops + 1
    return ids, groups, len(ids)


def discover(body, rounds, hits, *, stop_on_first=False, grouped=False, reverse=False):
    """Score in fixed order, optionally returning on the first negative adoption cost.

    Search charges the full index, visited regions and the arithmetic/comparisons
    below. Only the chosen plan incurs the actual rewrite and planning once.
    """
    if type(rounds) is not int or type(hits) is not int or not 0 <= hits <= rounds:
        raise ValueError("invalid loop record")
    costs = Counter()
    ids, groups, node_count = _build_index(body, costs, grouped=grouped)
    plans, chosen = [], None
    items = groups.items()
    for sid, group in (reversed(items) if reverse else items):
        copies, sigma = len(group.positions), group.sigma
        # Every op is binary. E2 stops at the replaced roots and skips their
        # descendants (two outgoing edges per op). Predict without rewriting.
        visits = node_count - copies * (2 * sigma)
        rewrite = WORD + visits + copies * WORD
        reads = hits * copies
        saved = reads * (sigma - WORD)
        costs["estimate"] += 6 + 1 + 2
        for region in ("root", "loop"):
            costs["region"] += 2  # dispatch + input or multiplicity test
            if region == "root":
                if "i" in group.inputs:
                    continue
                activations, used = 1, int(hits > 0)
                costs["region"] += 1
            else:
                if copies < 2:
                    continue
                activations, used = rounds, hits

            for timing in ("entry", "first"):
                costs["score"] += 1
                if timing == "entry":
                    checks, planning = 0, WORD
                    delta = activations * (sigma + WORD) - saved
                    costs["score"] += 3
                else:
                    # One ready check per taken branch can cover several reads.
                    checks, planning = hits, 2 * WORD
                    delta = (activations + checks) * WORD + used * (sigma + 2 * WORD) - saved
                    costs["score"] += 8
                adopt = delta + rewrite + planning
                plan = Plan(sid, region, timing, reads, checks, delta, rewrite, planning, adopt)
                plans.append(plan)
                costs["select"] += 3  # sum twice and compare with incumbent or baseline
                if adopt < (chosen.adopt if chosen else 0):
                    if stop_on_first:
                        return Search(ids, groups, plans, plan, costs)
                    chosen = plan
    return Search(ids, groups, plans, chosen, costs)


class Slot(dict):
    """Observe actual reads in E2's evaluator, independently of the score."""
    reads = 0

    def __getitem__(self, key):
        self.reads += 1
        return super().__getitem__(key)


def replay(body, x, trace, result, plan):
    """Execute one rewrite. Loop entry precedes the branch, even on a miss."""
    group = result.groups[plan.sid]
    expr = group.expr
    ids = result.ids if result.ids is not None else group.positions
    rewritten, rewrite = E2["rewrite_replace_sid"](body, plan.sid, ids, "t", U)
    slot = Slot()
    first = plan.timing == "first"
    actions = Counter()
    outputs = []
    steps = 0

    def fill(env):
        nonlocal steps
        slot["t"], work, _ = E2["eval_expr"](expr, env, {}, U)
        actions["writes"] += 1
        steps += work + WORD

    def reset(env):
        nonlocal steps
        slot.clear()
        if first:
            actions["inits"] += 1
            steps += WORD
        else:
            fill(env)

    if plan.region == "root":
        reset({"x": x})
    for i, taken in enumerate(trace):
        env = {"x": x, "i": i}
        if plan.region == "loop":
            reset(env)
        steps += 2
        if taken:
            if first:
                actions["checks"] += 1
                steps += WORD
                if not slot:
                    fill(env)
                    actions["sets"] += 1
                    steps += WORD
            value, work, _ = E2["eval_expr"](rewritten, env, slot, U)
            steps += work + 1
        else:
            value = i + 1
            steps += 2
        outputs.append(value)
    actions["reads"] = slot.reads
    planning = U.local_op(1) + (U.local_op(1) if first else 0)
    return outputs, steps, rewrite, planning, actions
