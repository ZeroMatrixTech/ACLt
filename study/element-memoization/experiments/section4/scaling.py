# SPDX-License-Identifier: Apache-2.0
"""Paired §4 experiments on comparison returns and overlapping coverage scans."""

from collections import Counter

from check import SEED, SAMPLES, mixed_body, sample
from construction import Plain, baseline_run, identity
from consumption import Pending, signature
from discovery import E2, U, WORD
from representation import Siblings, evaluate


class Mismatch(Exception):
    """Abort one ordered comparison, never the outer discovery."""


class Abort(Siblings):
    """One Boolean per comparison, with explicit mismatch and unwind charges."""

    def same(self, a, b, collect):
        c = self.costs
        c["answer"] += 2 * WORD
        try:
            self._match(a, b, collect)
        except Mismatch:
            c["failure"] += 2 * WORD + 1  # write/read the signal, dispatch
            return False
        return True

    def _match(self, a, b, collect):
        c = self.costs
        c["pair_visit"] += 2
        c["pair_read"] += U.local_op(3 if a.args else 2) + U.local_op(3 if b.args else 2)
        c["compare"] += 1
        if a.op != b.op:
            raise Mismatch
        c["compare"] += 1
        if not a.args:
            c["compare"] += 1
            if a.val != b.val:
                raise Mismatch
            c["compare"] += 1
            if collect:
                c["compare"] += 1
                if a.op == "var":
                    c["input_update"] += 2 * WORD + 1
                    self.inputs.add(a.val)
            return
        c["compare"] += 1
        if collect:
            c["count_update"] += 2 * WORD + 1
            self.sigma += 1
        try:
            self._match(a.args[0], b.args[0], collect)
            self._match(a.args[1], b.args[1], collect)
        except Mismatch:
            c["unwind"] += 1
            raise


class Sized(Abort):
    """Retain the first pair and its order. Filter only the additional copies."""

    def search(self, root, builder, summary):
        self.nodes = builder._next_occ
        self.costs["remember_size"] += 2 * WORD
        return super().search(root, builder, summary)

    def complete(self, node, target):
        # Even ignoring connecting nodes, can three disjoint copies fit?
        self.costs["room"] += 2 * WORD + 4
        if self.nodes < 3 * (2 * self.sigma + 1):
            return
        self.scan(node, target)

    def scan(self, node, target):
        self._count(node, target)

    def _count(self, node, target):
        c = self.costs
        c["coverage"] += 1 + U.local_op(3 if node.args else 2) + 1
        c["size_return"] += WORD
        if not node.args:
            return 0
        left = self._count(node.args[0], target)
        right = self._count(node.args[1], target)
        c["size_read_add"] += 2 * WORD + 2
        size = left + right + 1
        c["size_test"] += WORD + 1
        if size == self.sigma:
            c["decision"] += 1
            if self.same(node, target, False):
                self.positions[node.occ] = target.occ
                c["positions"] += 3 * WORD + U.local_op(2)
        return size


class Probe(Sized):
    """Test each outside branch root once before filtering its descendants."""

    def scan(self, node, target):
        c = self.costs
        c["coverage"] += 1 + U.local_op(3 if node.args else 2) + 1
        if not node.args:
            return
        c["decision"] += 1
        if self.same(node, target, False):
            self.positions[node.occ] = target.occ
            c["positions"] += 3 * WORD + U.local_op(2)
            return
        self._count(node.args[0], target)
        self._count(node.args[1], target)


def chains(b, depth, extra):
    # Right comb. The near miss differs only at the terminal leaf.
    def chain(end):
        node = b.var(end)
        for _ in range(depth):
            node = b.add(b.const(1), node)
        return node

    left = b.mul(chain("i"), chain("i"))
    return b.add(left, chain(extra))


def generate(kind, case):
    b = kind()
    if type(case) is int:
        root, x, bits = sample(case, b)
    else:
        name, n = case
        if name in ("i", "x"):
            root = chains(b, n, name)
            bits = [True] * 100
        else:
            root, _, _ = mixed_body(b)
            bits = [True, False] * (n // 2) if name == "alternate" else [True] * n
        x = 3
    if kind is Pending:
        root = b.finish(root)
    return b, root, x, bits


def compare(case):
    plain, tree, value, bits = generate(Plain, case)
    base = baseline_run(tree, value, bits)
    original = plain.common.total() + base["W_run"]
    expected = signature(tree), value, bits, plain.common
    show = type(case) is not int
    if show:
        print("case", *case, "nodes", plain._next_occ, "output", base["acc"], "plain", original)
    rows = {}
    for kind in (Siblings, Abort, Sized, Probe):
        b, root, x, trace = generate(Pending, case)
        assert (signature(root), x, trace, b.common) == expected
        engine = kind()
        result = engine.search(root, b, (len(trace), sum(trace)))
        work, rw, plan = evaluate(root, x, trace, result, base)
        c = result.costs
        total = b.common.total() + b.costs.total() + result.search + rw + plan + work
        trial = None
        if engine.trial is not None:
            (g,) = engine.trial.groups.values()
            trial = g.positions, g.sigma, g.inputs
        observed = trial, identity(result), result.plans, c["fallback"], work, rw, plan, b.costs
        if kind is Siblings:
            reference = observed
        assert observed == reference
        rows[kind] = total - original
        if show:
            print(kind.__name__, b.costs.total(), c["pair_visit"] // 2, result.search,
                  rw, plan, work, total, total - original, c["fallback"])
            if case == ("mixed", 100):
                assert identity(result) == (frozenset([30, 61]), "loop", "entry")
                print(dict(c))
            if case[0] in ("i", "x"):
                assert len(trial[0]) == (3 if case[0] == "i" else 2)
    return rows, c["fallback"]


def nested_copies():
    # Exercise a failed outside root and a successful, deeper size match.
    for side in ("left", "right"):
        b = Pending()
        g = E2["build_g_15op_all_variant"]
        pair = b.add(g(b), g(b))
        extra = g(b)
        outer = b.mul(b.const(2), extra)
        root = b.finish(b.add(outer, pair) if side == "left" else b.add(pair, outer))
        expected = frozenset([extra.occ, *(item.occ for item in pair.args)])
        bits = [True] * 100
        base = baseline_run(root, 3, bits)
        for kind in (Sized, Probe):
            result = kind().search(root, b, (100, 100))
            assert identity(result) == (expected, "loop", "entry")
            assert not result.costs["fallback"] and result.chosen.reads == 300
            evaluate(root, 3, bits, result, base)
        print("nested", side, "positions", sorted(expected), "reads", 300)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    nested_copies()
    print("mode guard pairs search rewrite plan run total vs_plain fallback")
    for n in (0, 100, 138, 139, 157, 158):
        rows, fallback = compare(("mixed", n))
        if n == 0:
            assert fallback
        if n == 100:
            assert list(rows.values()) == [518, 385, 347, 347]
        if n in (138, 139):
            assert rows[Probe] == (5 if n == 138 else -4)
    compare(("alternate", 100))
    for leaf in ("x", "i"):
        for depth in (8, 16, 32, 64, 128):
            compare((leaf, depth))
    totals = Counter()
    for number in range(SAMPLES):
        try:
            rows, fallback = compare(number)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        totals["fallback"] += fallback
        for kind, delta in rows.items():
            label = kind.__name__
            totals[label + "_delta"] += delta
            totals[label + "_paid"] += delta < 0
            totals[label + "_cheaper"] += delta < rows[Siblings]
            totals[label + "_costlier"] += delta > rows[Siblings]
    assert totals["fallback"] == 19575 and totals["Siblings_delta"] == 19314816
    print("samples", SAMPLES, "seed", SEED, dict(totals))


if __name__ == "__main__":
    main()
