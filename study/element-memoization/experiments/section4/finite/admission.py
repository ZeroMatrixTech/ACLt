# SPDX-License-Identifier: Apache-2.0
"""Finite records for a single guarded expression inside two bounded loops.

The AST uses integer/variable leaves and (operator, left, right) tuples.
A path of left/right indices identifies an occurrence, even for equal objects.
"""
from collections import defaultdict
from dataclasses import dataclass
from math import inf


@dataclass(frozen=True)
class Assessment:
    legality: str
    lower: int | float | None
    upper: int | float | None
    reads: int
    checks: int
    fills: int
    idle: int

    @property
    def decision(self):
        if self.legality == "invalid" or (self.lower is not None and self.lower >= 0):
            return "excluded"
        if self.legality == "covered" and self.upper is not None and self.upper < 0:
            return "qualified"
        return "unknown"


def index(tree):
    """Intern original ordered subtrees. Each binding name has a unique owner."""
    groups = defaultdict(list)
    ids = {}
    facts = {}

    def visit(t, path):
        if type(t) is int or (type(t) is str and t in ("x", "i", "k")):
            key = ("leaf", t)
            inputs = frozenset([t]) if type(t) is str else frozenset()
            ops, known, divisors = 0, 0, frozenset()
        else:
            if not isinstance(t, tuple) or len(t) != 3 or t[0] not in ("+", "-", "*", "//"):
                raise ValueError(f"unsupported node at {path}")
            op, a, b = t
            if op == "//" and b not in ("x", "i", "k"):
                raise ValueError("division requires a binding as divisor")
            left, right = visit(a, path + (0,)), visit(b, path + (1,))
            key = (op, left, right)
            la, ld, ln, lc = facts[left]
            ra, rd, rn, rc = facts[right]
            inputs = la | ra
            divisors = ld | rd | ({b} if op == "//" else set())
            ops = ln + rn + 1
            known = lc + rc + int(op != "//")
        sid = ids.setdefault(key, len(ids))
        facts[sid] = inputs, divisors, ops, known
        if ops:
            groups[sid].append(path)
        return sid

    root = visit(tree, ())
    return groups, facts, facts[root]


def activations(rows):
    # A row exists even when its inner loop is empty.
    yield 0, (), sum(sum(row) for row in rows)
    for i, row in enumerate(rows):
        yield 1, (i,), sum(row)
        for k, taken in enumerate(row):
            yield 2, (i, k), int(taken)


def assess(facts, copies, region, timing, records, x, setup):
    inputs, divisors, _, known = facts
    first = timing == "first"
    reads = checks = fills = idle = 0
    lo = hi = setup
    legality = "covered"
    for indices, hits in records[region]:
        count = hits * copies
        fill = int(not first or hits > 0)
        reads += count
        checks += hits if first else 0
        fills += fill
        idle += int(count == 0)
        if fill:
            env = dict(zip(("x", "i", "k"), (x, *indices)))
            if any(env.get(name) == 0 for name in divisors):
                return Assessment("invalid", None, None, reads, checks, fills, idle)
            if any(type(env.get(name)) is not int for name in inputs):
                legality = "unknown"
        # §4 single-word reads, writes, initializations, checks and flag sets.
        fixed = 2 * (count + fill)
        if first:
            fixed += 2 * (1 + hits + fill)
        lo += fixed + (fill - count) * known
        hi += fixed + (fill - count) * known
        if divisors:
            # No tariff for division. Use the counted arithmetic plus an unknown nonnegative
            # cost fixed within this activation. One use cancels it.
            if fill > count:
                hi = inf
            if fill < count:
                lo = -inf
    return Assessment(legality, lo, hi, reads, checks, fills, idle)


def enumerate_plans(tree, x, rows):
    """Original positions only. No timing is dropped on a failed check."""
    if x is not None and type(x) is not int:
        raise ValueError("x must be an integer or missing")
    if not isinstance(rows, (tuple, list)) or not all(isinstance(r, (tuple, list)) for r in rows):
        raise ValueError("finite rows required")
    if any(type(hit) is not bool for row in rows for hit in row):
        raise ValueError("terminated branch record required")
    groups, facts, (_, divisors, total, _) = index(tree)
    records = [[], [], []]
    for depth, bindings, hits in activations(rows):
        records[depth].append((bindings, hits))
    # Reject records contradicting successful original delivery.
    for (i, k), taken in records[2]:
        if taken and any({"x": x, "i": i, "k": k}[d] == 0 for d in divisors):
            raise ValueError("the supplied baseline itself divides by zero")
    for sid, paths in groups.items():
        inputs, _, ops, _ = facts[sid]
        minimum = 2 if "k" in inputs else 1 if "i" in inputs else 0
        copies = len(paths)
        # E2 legacy rewrite: one binding, visited nodes, replacement pointers.
        rewrite = 2 + (2 * total + 1 - 2 * ops * copies) + 2 * copies
        for depth in range(minimum, 3):
            if depth == 2 and copies == 1:
                continue
            for timing in ("entry", "first"):
                setup = rewrite + (2 if timing == "entry" else 4)
                key = (tuple(paths), depth, timing)
                yield key, assess(facts[sid], copies, depth, timing, records, x, setup)


def find(plans, limit=None):
    """Only an exhausted stream of exclusions can justify absence."""
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("invalid inspection limit")
    pending = False
    checked = 0
    it = iter(plans)
    while limit is None or checked < limit:
        try:
            key, result = next(it)
        except StopIteration:
            return ("unknown" if pending else "absent"), None, checked
        checked += 1
        if result.decision == "qualified":
            return "found", key, checked
        pending |= result.decision == "unknown"
    if isinstance(plans, (list, tuple)) and checked == len(plans) and not pending:
        return "absent", None, checked
    return "unknown", None, checked
