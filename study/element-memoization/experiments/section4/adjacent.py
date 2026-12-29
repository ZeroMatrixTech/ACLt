# SPDX-License-Identifier: Apache-2.0
"""A/B test: sibling links vs live nodes addressed by their own occurrence."""

from collections import Counter

from check import SEED, SAMPLES, mixed_body, sample
from construction import Plain, baseline_run, identity
from consumption import Handle, Pending, signature
from discovery import E2, U, WORD
from representation import evaluate
from templates import Fused, LinkedBuilder, LinkedNode, Template, align, search


class Address(Template):
    """Return only the first handle. Never store a mate field or a pair record."""

    def put_right(self, occ, op, value, args):
        # This is the second lane's consumption ledger, indexed by its own IDs.
        self.right[occ] = Handle(occ, op, value, args)
        self.b.costs["right_insert"] += U.local_op(2)

    def issue(self, op, value, left_args, right_args):
        b = self.b
        first = b._issue(op, value, left_args)
        second = b._next_occ
        b._next_occ += 1
        b.common["counter"] += 2 * WORD + 1
        b.common["nodes"] += U.local_op(2 + (len(right_args) or 1))
        self.put_right(second, op, value, right_args)
        return first

    def take_right(self, first):
        c = self.b.costs
        self.build["address"] += WORD + 1  # read the validated left occurrence, add one
        pos = first.occ + 1
        node = self.right.pop(pos, None)
        c["right_lookup_test"] += U.local_op(2) + 1
        if node is None:
            raise ValueError("missing or already consumed right subtree")
        c["right_erase"] += U.local_op(2)
        c["type_test"] += 1
        if type(node) is not Handle:
            raise ValueError("invalid right subtree")
        return node

    def leaf(self, op, value):
        return self.issue(op, value, (), ())

    def binary(self, op, a, b):
        # Authenticate the actual first handles before using their local numbers.
        self.b._take(a)
        self.b._take(b)
        return self.issue(op, None, (a, b), (self.take_right(a), self.take_right(b)))

    def instantiate(self, emit):
        self.right = {}
        c = self.b.costs
        c["right_init"] += WORD
        first = emit(self)
        # Consume both roots here. Validate the first root
        # before addressing, even for a foreign root with an identical number.
        self.b._take(first)
        second = self.take_right(first)
        c["right_empty"] += WORD + 1
        if self.right:
            raise ValueError("unconsumed right subtree")
        return first, second

    def _join(self, left, right):
        # Both roots just passed their independent consumption checks.
        return self.b._issue("add", None, (left, right))


class Consecutive(Address):
    """Address variant with one counter read/write and two increments per instruction."""

    def issue(self, op, value, left_args, right_args):
        b = self.b
        pos = b._next_occ
        second = pos + 1
        b._next_occ = second + 1
        b.common["counter"] += 2 * WORD + 2
        b.common["nodes"] += 2 * U.local_op(2 + (len(left_args) or 1))
        first = Handle(pos, op, value, left_args)
        b.pending.add(first)
        b.costs["insert"] += WORD
        self.put_right(second, op, value, right_args)
        return first


class LinkedConsecutive(Fused):
    """Give the previous mate-field implementation the same counter optimization."""

    def issue(self, op, value, left_args, right_args):
        b = self.b
        pos = b._next_occ
        second = pos + 1
        b._next_occ = second + 1
        b.common["counter"] += 2 * WORD + 2
        words = 2 + (len(left_args) or 1)
        b.common["nodes"] += 2 * U.local_op(words)
        first = Handle(pos, op, value, left_args)
        token = LinkedNode(second, op, value, right_args, first)
        self.build["mate_field"] += U.local_op(words + 1) - U.local_op(words)
        b.pending.add(first)
        b.pending.add(token)
        b.costs["insert"] += 2 * WORD
        return token

    def leaf(self, op, value):
        return self.issue(op, value, (), ())

    def binary(self, op, a, b):
        left, right = self.read(a), self.read(b)
        self.b._take(left)
        self.b._take(right)
        self.b._take(a)
        self.b._take(b)
        return self.issue(op, None, (left, right), (a, b))


def generate(kind, number, bits, track=False):
    if kind is Plain:
        b, t = Plain(), None
    else:
        b = LinkedBuilder() if issubclass(kind, Fused) else Pending()
        t = kind(b, track)
    if number is not None:
        root, x, bits = sample(number, b, repeat=t.repeat if t else None)
    elif t is None:
        root, _, _ = mixed_body(b)
        x = 3
    else:
        root = b.add(t.repeat(E2["build_g_15op_all_variant"]), E2["build_g_1op"](b))
        x = 3
    return b, t, root if t is None else b.finish(root), x, bits


def plain_nodes(node):
    # Test-only: check the whole expression, not just its root.
    assert type(node) is Handle and not hasattr(node, "mate")
    for child in node.args:
        plain_nodes(child)


def compare(number=None, bits=None, *, report=False):
    plain, _, original, x, bits = generate(Plain, number, bits)
    base = baseline_run(original, x, bits)
    total = plain.common.total() + base["W_run"]
    summary = len(bits), sum(bits)
    if report:
        print("mixed N hits output common run total", *summary, base["acc"],
              plain.common.total(), base["W_run"], total)
    rows = {}
    for kind in (Fused, Address, LinkedConsecutive, Consecutive):
        ctrl, direct, tree, value, trace = generate(kind, number, bits)
        assert (value, trace) == (x, bits) and baseline_run(tree, value, trace) == base
        b, t, root, value, trace = generate(kind, number, bits, True)
        assert (value, trace) == (x, bits) and signature(tree) == signature(root)
        assert (ctrl.common, ctrl.costs, direct.build) == (b.common, b.costs, t.build)
        assert not direct.meta
        if issubclass(kind, Address):
            plain_nodes(root)
        mapping = {}
        align(root, original, mapping)
        assert set(mapping) == set(range(plain._next_occ)) and b._next_occ == plain._next_occ
        result = search(t, root, summary)
        work, rw, plan = evaluate(root, x, bits, result, base)
        observed = signature(root), identity(result), result.costs, result.plans, t.meta, work, rw, plan
        if kind is Fused:
            reference = observed
        assert observed == reference
        common, guard, template = b.common.total(), b.costs.total(), t.build.total()
        no_search = common + guard + template + base["W_run"]
        actual = common + guard + template + t.meta.total() + result.search + rw + plan + work
        assert actual - no_search == t.meta.total() + result.search + (result.chosen.adopt if result.chosen else 0)
        rows[kind] = actual - total
        if report:
            print(kind.__name__, common, guard, template, t.meta.total(), result.search,
                  rw, plan, work, no_search, actual, actual - total, result.costs["fallback"])
            if summary == (100, 100):
                assert total == 4238 and base["acc"] == 3003600
                assert identity(result) == (frozenset([60, 61]), "loop", "entry")
                assert {mapping[60], mapping[61]} == {30, 61}
                print(dict(b.common), dict(b.costs), dict(t.build))
    assert rows[Fused] - rows[LinkedConsecutive] == rows[Address] - rows[Consecutive]
    return rows, result.costs["fallback"], result.chosen is not None


def controls():
    for kind in (Address, Consecutive):
        for case in ("duplicate", "foreign", "foreign_root", "discard", "missing_right",
                     "left_root", "right_root", "bad_binding", "bad_literal"):
            b = Pending()
            t = kind(b, True)

            def invalid(r):
                first = r.var("i")
                if case == "duplicate":
                    return r.add(first, first)
                if case == "foreign":
                    return r.mul(first, Pending().var("i"))
                if case == "foreign_root":
                    return Pending().var("i")
                if case == "discard":
                    return r.const(1)
                if case == "missing_right":
                    r.right.pop(first.occ + 1)  # test-only fault in the second lane
                if case == "bad_binding":
                    return r.var("z")
                if case == "bad_literal":
                    return r.const(True)
                return first

            try:
                pair = t.repeat(invalid)
                if case in ("left_root", "right_root"):
                    pair = b.add(pair, pair.args[int(case == "right_root")])
                b.finish(pair)
            except ValueError as exc:
                print("rejected", kind.__name__, case, exc)
            else:
                raise AssertionError(case)

        g = E2["build_g_15op_all_variant"]
        b = Pending()
        t = kind(b, True)
        root = b.finish(b.add(t.repeat(g), g(b)))
        assert not t.right and not b.pending
        result = search(t, root, (100, 100))
        assert result.costs["fallback"] and result.chosen.reads == 300
        assert identity(result) == (frozenset([60, 61, 93]), "loop", "entry")
        bits = [True] * 100
        evaluate(root, 3, bits, result, baseline_run(root, 3, bits))
        print("third copy", kind.__name__, "positions 60 61 93 reads", result.chosen.reads)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    controls()
    print("mode construction guard template metadata search rewrite plan run no_search total vs_plain fallback")
    for n in (0, 90, 91, 96, 97, 100, 104, 105):
        rows, fallback, chosen = compare(bits=[True] * n, report=True)
        if n == 0:
            assert fallback and not chosen
        if n == 100:
            assert rows == {Fused: -31, Address: 36, LinkedConsecutive: -155, Consecutive: -88}
            counter_saving = rows[Fused] - rows[LinkedConsecutive]
            print("equal counter savings (sensitivity only) vs_plain", rows[Consecutive] + counter_saving)
    rows, _, _ = compare(bits=[True, False] * 50, report=True)
    assert rows[Consecutive] == 776
    # Compare prefix and suffix hits, including mismatches with the all-taken case.
    print("100 rounds hits vs_plain Fused Address LinkedConsecutive Consecutive")
    savings = {kind: [] for kind in rows}
    for hits in range(101):
        bits = [True] * hits + [False] * (100 - hits)
        rows, _, _ = compare(bits=bits)
        reverse, _, _ = compare(bits=bits[::-1])
        assert rows == reverse
        if hits >= 94:
            print("hits", hits, *rows.values())
        for kind, delta in rows.items():
            if delta < 0:
                savings[kind].append(hits)
    assert savings[Consecutive] == [97, 98, 99, 100]
    assert savings[Fused] == [99, 100]
    totals = Counter()
    for number in range(SAMPLES):
        try:
            rows, fallback, chosen = compare(number)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        totals["fallback"] += fallback
        totals["chosen"] += chosen
        for kind, delta in rows.items():
            totals[kind.__name__ + "_vs_plain"] += delta
            totals[kind.__name__ + "_paid"] += delta < 0
        totals["cheaper_than_Fused"] += rows[Consecutive] < rows[Fused]
        totals["costlier_than_Fused"] += rows[Consecutive] > rows[Fused]
    assert totals["Fused_vs_plain"] == 16289608
    print("paired samples", SAMPLES, "seed", SEED, dict(totals))


if __name__ == "__main__":
    main()
