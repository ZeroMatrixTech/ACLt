# SPDX-License-Identifier: Apache-2.0
"""Independent reference: no imports from the discoverer, E2 or the selector."""

import operator
from collections import Counter
from math import inf


OPS = {"+": operator.add, "-": operator.sub, "*": operator.mul, "//": operator.floordiv}


def domain(tree):
    """Scan every original position in every region, with direct subtree equality."""
    nodes = {}

    def walk(t, address):
        if type(t) is tuple:
            nodes[address] = t
            walk(t[1], address + (0,))
            walk(t[2], address + (1,))

    def ready(t, names):
        if type(t) is tuple:
            return ready(t[1], names) and ready(t[2], names)
        return type(t) is int or t in names

    walk(tree, ())
    plans = {}
    for region, names in enumerate([{"x"}, {"x", "i"}, {"x", "i", "k"}]):
        for node in nodes.values():
            if ready(node, names):
                matching = tuple(sorted(p for p, other in nodes.items() if node == other))
                if region != 2 or len(matching) > 1:
                    for when in ("first", "entry"):
                        plans[matching, region, when] = node
    return plans


def execute(tree, x, rows, key=None, target=None, *, split_at=0):
    """Count actual actions. Division events have no assigned unit price."""
    positions, region, when = key if key else ((), split_at, "baseline")
    cost = Counter()
    divisions = Counter()
    values = []
    slot = None
    used = False

    def rewrite(t, path):
        cost["visit"] += 1
        if path in positions:
            cost["replace"] += 2
            return "slot"
        if type(t) is tuple:
            return t[0], rewrite(t[1], path + (0,)), rewrite(t[2], path + (1,))
        return t

    if key:
        tree = rewrite(tree, ())
        cost["binding"] = 2
        cost["plan"] = 4 if when == "first" else 2

    def evaluate(t, env):
        if type(t) is int:
            return t
        if t == "slot":
            cost["read"] += 2
            assert slot is not None
            return slot
        if type(t) is str:
            return env[t]
        op, left, right = t
        a, b = evaluate(left, env), evaluate(right, env)
        if op == "//":
            # Track unknown charges by actual activation and operation inputs.
            identity = tuple(env[v] for v in ("i", "k")[:region])
            divisions[identity, a, b] += 1
        else:
            cost["arithmetic"] += 1
        return OPS[op](a, b)

    def start(env):
        nonlocal slot, used
        used = False
        slot = None
        if when == "entry":
            slot = evaluate(target, env)
            cost["fill"] += 2
        elif when == "first":
            cost["init"] += 2

    idle = 0
    if region == 0:
        start({"x": x})
    for i, row in enumerate(rows):
        if region == 1:
            start({"x": x, "i": i})
        for k, taken in enumerate(row):
            env = {"i": i, "k": k, "x": x}
            if region == 2:
                start(env)
            if taken:
                used = True
                if when == "first":
                    cost["check"] += 2
                    if slot is None:
                        slot = evaluate(target, env)
                        cost["fill"] += 2
                        cost["set"] += 2
                values.append(evaluate(tree, env))
            else:
                values.append(None)
            if region == 2 and not used:
                idle += 1
        if region == 1 and not used:
            idle += 1
    if region == 0 and not used:
        idle += 1
    return values, cost, divisions, idle


def compare(tree, x, rows, actual, counts):
    expected = domain(tree)
    assert actual.keys() == expected.keys(), actual.keys() ^ expected.keys()
    base = [execute(tree, x, rows, split_at=d) for d in range(3)]
    choices = []
    for key, target in expected.items():
        result = actual[key]
        original, before, previous, _ = base[key[1]]
        counts["plans"] += 1
        counts[key[2]] += 1
        try:
            values, after, divisions, idle = execute(tree, x, rows, key, target)
        except ZeroDivisionError:
            assert result.legality == "invalid" and result.decision == "excluded", key
            counts["invalid"] += 1
            continue
        assert values == original and result.legality == "covered", (key, values, original)
        counts["outputs"] += 1
        assert (after["read"], after["check"], after["fill"], idle) == (
            2 * result.reads, 2 * result.checks, 2 * result.fills, result.idle), key
        counts["idle_activations"] += idle
        counts["shared_check_plans"] += int(0 < after["check"] < after["read"])
        delta = after.total() - before.total()
        divisions.subtract(previous)
        lower = -inf if any(n < 0 for n in divisions.values()) else delta
        upper = inf if any(n > 0 for n in divisions.values()) else delta
        assert (lower, upper) == (result.lower, result.upper), (key, lower, upper, result)
        counts["ledgers"] += 1
        if upper < 0:
            choices.append(key)
            assert result.decision == "qualified"
        elif lower >= 0:
            assert result.decision == "excluded"
        else:
            assert result.decision == "unknown"
            counts["undetermined_cost"] += 1
    return choices
