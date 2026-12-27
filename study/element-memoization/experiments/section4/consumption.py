# SPDX-License-Identifier: Apache-2.0
"""Check single consumption during E2 construction, before any candidate is tried."""

from collections import Counter

from check import SAMPLES, SEED, mixed_body, sample
from construction import Plain, baseline_run, identity
from discovery import Expr, U, WORD
from representation import Guarded, Siblings, evaluate


class Handle(Expr):
    """Private immutable E2 node. Membership uses identity, never subtree equality."""

    __slots__ = ()
    __hash__ = object.__hash__

    def __eq__(self, other):
        return self is other


class Pending:
    """One tree per builder. Abort on error. Only var/const/add/mul issue nodes."""

    def __init__(self):
        self._next_occ = 0
        self.common = Counter(counter_init=WORD)
        self.pending = set()
        self.costs = Counter(set_init=WORD)

    def _issue(self, op, val, args):
        # Same fields and counter as Plain. No wrapping or copying after creation.
        node = Handle(self._next_occ, op, val, args)
        self._next_occ += 1
        self.common["counter"] += WORD + 1 + WORD
        self.common["nodes"] += U.local_op(2 + (len(args) or 1))
        self.pending.add(node)
        self.costs["insert"] += WORD  # one fresh reference, as in position_set
        return node

    def _take(self, node):
        self.costs["type_test"] += 1
        if type(node) is not Handle:  # reject ordinary Expr before recursive hashing
            raise ValueError("foreign or already consumed subtree")
        self.costs["lookup_test"] += WORD + 1
        try:
            self.pending.remove(node)
        except KeyError:
            raise ValueError("foreign or already consumed subtree") from None
        self.costs["erase"] += WORD

    def var(self, name):
        return self._issue("var", name, ())

    def const(self, n):
        return self._issue("const", n, ())

    def add(self, a, b):
        self._take(a)
        self._take(b)
        return self._issue("add", None, (a, b))

    def mul(self, a, b):
        self._take(a)
        self._take(b)
        return self._issue("mul", None, (a, b))

    def finish(self, root):
        self._take(root)
        self.costs["empty_test"] += WORD + 1
        if self.pending:
            raise ValueError("unconsumed subtree")
        return root


def signature(node):
    # Test oracle only. Compare all fields independently of Handle.__eq__.
    return node.occ, node.op, node.val, tuple(map(signature, node.args))


def generate(kind, number, trace):
    b = kind()
    if number is None:
        root, _, _ = mixed_body(b)
        x = 3
    else:
        root, x, trace = sample(number, b)
    if kind is not Plain:
        root = b.finish(root)
    return b, root, x, trace


def compare(number=None, trace=None):
    rows = {}
    for kind in (Plain, Guarded, Pending):
        # Even the no-search control for each check starts from an empty builder.
        control, tree, value, bits = generate(kind, number, trace)
        baseline = baseline_run(tree, value, bits)
        b, root, x, record = generate(kind, number, trace)
        if kind is Plain:
            expected = signature(tree), value, bits, control.common
            original = baseline
            total = control.common.total() + baseline["W_run"]
            if number is None:
                print("mixed N hits output common run total", len(bits), sum(bits),
                      baseline["acc"], control.common.total(), baseline["W_run"], total)
        assert (signature(tree), value, bits, control.common) == expected
        assert (signature(root), x, record, b.common) == expected
        assert baseline == original
        costs = Counter() if kind is Plain else b.costs
        if kind is not Plain:
            assert costs == control.costs
        control_guard = 0 if kind is Plain else control.costs.total()
        checked = control.common.total() + control_guard + baseline["W_run"]
        result = Siblings().search(root, b, (len(record), sum(record)))
        work, rw, plan = evaluate(root, x, record, result, baseline)
        actual = b.common.total() + costs.total() + result.search + rw + plan + work
        observed = identity(result), result.costs, rw, plan, work
        if kind is Plain:
            reference = observed
        assert observed == reference
        assert actual - checked == result.search + (result.chosen.adopt if result.chosen else 0)
        rows[kind] = actual - total, actual - checked
        if number is None:
            print(kind.__name__, costs.total(), checked, result.search, rw, plan, work,
                  actual, *rows[kind], result.costs["fallback"])
            if len(bits) == sum(bits) == 100:
                assert total == 4238 and baseline["acc"] == 3003600
                assert identity(result) == (frozenset([30, 61]), "loop", "entry")
                print(dict(costs))
    return rows, bool(result.chosen), result.costs["fallback"]


def controls():
    for kind in (Guarded, Pending):
        cases = ("sibling", "internal", "foreign", "foreign_root", "stale_root", "orphan")
        if kind is Pending:
            cases += ("plain_root",)
        for case in cases:
            b = kind()
            child = b.var("i")
            try:
                if case == "sibling":
                    b.add(child, child)
                elif case == "internal":
                    branch = b.mul(child, b.const(1))
                    b.add(b.mul(branch, b.const(2)), branch)
                elif case == "foreign":
                    b.mul(child, kind().var("i"))
                elif case == "plain_root":
                    b.finish(Plain().var("i"))
                elif case == "foreign_root":
                    b.finish(kind().var("i"))
                elif case == "stale_root":
                    b.add(child, b.const(1))
                    b.finish(child)
                else:
                    b.add(child, b.const(1))
                    b.finish(b.const(2))
            except ValueError as exc:
                expected = "unconsumed subtree" if case == "orphan" else "foreign or already consumed subtree"
                assert str(exc) == expected
                print("rejected", kind.__name__, case, b.common.total(), b.costs.total(), exc)
            else:
                raise AssertionError(case)


class Visits(Siblings):
    """Test instrumentation only. Compare visits with actual generation events."""

    def __init__(self):
        super().__init__()
        self.seen = Counter()

    def pair(self, node):
        self.seen[node.occ] += 1
        return super().pair(node)

    def same(self, a, b, collect):
        self.seen[a.occ] += 1
        self.seen[b.occ] += 1
        return super().same(a, b, collect)

    def complete(self, node, target):
        self.seen[node.occ] += 1
        return super().complete(node, target)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    controls()
    b, root, _, _ = generate(Pending, None, [True] * 100)
    probe = Visits()
    probe.search(root, b, (100, 100))
    assert set(probe.seen) == set(range(b._next_occ))
    assert probe.seen.total() > len(probe.seen)
    print("matcher visits unique repeated", probe.seen.total(), len(probe.seen),
          probe.seen.total() - len(probe.seen))
    print("mode guard no_search search rewrite plan run total vs_plain vs_same_guard fallback")
    for n in (0, 1, 97, 98, 100, 157, 158):
        rows, chosen, fallback = compare(trace=[True] * n)
        if n == 0:
            assert fallback and not chosen and rows[Pending] == (3739, 3198)
        if n == 100:
            assert rows == {Plain: (-23, -23), Guarded: (1054, -23), Pending: (518, -23)}
        assert (rows[Pending][0] < 0) == (n >= 158)
        assert (rows[Pending][1] < 0) == (n >= 98)
    rows, _, _ = compare(trace=[True, False] * 50)
    assert rows[Pending] == (1382, 841)
    totals = Counter()
    for number in range(SAMPLES):
        try:
            rows, chosen, fallback = compare(number)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        totals["chosen"] += chosen
        totals["fallback"] += fallback
        totals["cheaper_than_guarded"] += rows[Pending][0] < rows[Guarded][0]
        for label, delta in zip(("vs_plain", "vs_same_guard"), rows[Pending]):
            totals[label] += delta
            totals[label + "_paid"] += delta < 0
    assert totals["chosen"] == 1649 and totals["fallback"] == 19575
    assert totals["vs_plain_paid"] == totals["vs_same_guard_paid"] == 0
    print("paired samples", SAMPLES, "seed", SEED, dict(totals))


if __name__ == "__main__":
    main()
