# SPDX-License-Identifier: Apache-2.0
"""Explicit T+T at the source, with checked, separately numbered E2 instances."""

from collections import Counter
from dataclasses import dataclass

from check import SEED, SAMPLES, mixed_body, sample
from construction import Plain, baseline_run, identity
from consumption import Handle, Pending, signature
from discovery import E2, Group, U, WORD, _build_index, _score
from representation import evaluate
from scaling import Probe


class Template:
    """Private producer interface. One synchronous template at the start of a tree."""

    def __init__(self, builder, track):
        self.b = builder
        self.track = track
        self.build = Counter(context=U.local_op(3))  # builder, tracking flag, empty hint
        self.meta = Counter()
        self.hint = None

    def repeat(self, emit):
        c = self.build
        # The source supplies code, never a tree, positions or a precomputed summary.
        c["descriptor"] += 2 * U.local_op(2)  # bind and read producer + receiver
        c["start"] += WORD + 2
        if self.b._next_occ or not callable(emit):
            raise ValueError("expected a fresh builder and a producer")
        c["track"] += 1
        if self.track:
            self.inputs = set()
            self.meta["input_init"] += WORD
        left, right = self.instantiate(emit)
        c["roots"] += 2 * U.local_op(2)
        c["track"] += 1
        if self.track:
            # At this boundary the builder has issued exactly two full binary trees.
            # Do not score until Pending.finish has rejected any leftover nodes.
            sigma = (self.b._next_occ // 2 - 1) // 2
            self.meta["size"] += WORD + 3
            self.hint = left, right, sigma, self.inputs
            self.meta["publish"] += WORD + U.local_op(4)
        return self._join(left, right)

    def _join(self, left, right):
        return self.b.add(left, right)

    def var(self, name):
        self.build["binding"] += 2
        if type(name) is not str or name not in {"x", "i"}:
            raise ValueError("unsupported binding")
        self.build["track"] += 1
        if self.track:
            self.inputs.add(name)
            self.meta["input_update"] += 2 * WORD + 1
        return self.leaf("var", name)

    def const(self, n):
        self.build["literal"] += 1
        if type(n) is not int:
            raise ValueError("expected integer")
        return self.leaf("const", n)

    def add(self, a, b):
        return self.binary("add", a, b)

    def mul(self, a, b):
        return self.binary("mul", a, b)


class Tape(Template):
    """The first instance is the template. Replay in emission order, not postorder."""

    def record(self, node):
        self.order.append(node)
        self.build["record"] += WORD
        return node

    def leaf(self, op, value):
        self.build["dispatch"] += 1
        return self.record(getattr(self.b, op)(value))

    def binary(self, op, a, b):
        self.build["dispatch"] += 1
        return self.record(getattr(self.b, op)(a, b))

    def instantiate(self, emit):
        c = self.build
        self.order, copies = [], []
        c["tables"] += 2 * WORD
        root = emit(self)
        c["root_return"] += 2 * WORD
        c["root_test"] += 2 * (WORD + 1)
        if not self.order or self.order[-1] is not root:
            raise ValueError("expected the last template node")
        for node in self.order:
            c["next"] += WORD + 1
            c["fields"] += U.local_op(3 if node.args else 2)
            c["replay_dispatch"] += 2  # leaf/operator, then the actual opcode
            make = getattr(self.b, node.op)
            if node.args:
                a, b = node.args
                c["remap"] += 2 * (WORD + WORD)  # read occ, look up new handle
                other = make(copies[a.occ], copies[b.occ])
            else:
                other = make(node.val)
            copies.append(other)
            c["save"] += WORD
        c["end"] += 1 + WORD
        return root, copies[-1]


@dataclass(frozen=True, slots=True)
class Pair:
    left: object
    right: object


class Twin(Template):
    """Stream each template instruction to two independent Pending operations."""

    def pack(self, left, right):
        self.build["pair_write"] += U.local_op(2)
        return Pair(left, right)

    def read(self, token):
        self.build["pair_test"] += 1
        if type(token) is not Pair:
            raise ValueError("expected a template pair")
        self.build["pair_read"] += U.local_op(2)
        return token

    def leaf(self, op, value):
        self.build["dispatch"] += 1
        make = getattr(self.b, op)
        return self.pack(make(value), make(value))

    def binary(self, op, a, b):
        a, b = self.read(a), self.read(b)
        self.build["dispatch"] += 1
        make = getattr(self.b, op)
        return self.pack(make(a.left, b.left), make(a.right, b.right))

    def instantiate(self, emit):
        roots = self.read(emit(self))
        return roots.left, roots.right



@dataclass(frozen=True, eq=False, slots=True)
class LinkedNode(Handle):
    # Not an expression edge. Only the producer reads this field.
    mate: Handle = None


class Linked(Template):
    """The second node carries the first handle, instead of a separate pair."""

    def issue_second(self, op, value, args, first):
        b = self.b
        node = LinkedNode(b._next_occ, op, value, args, first)
        b._next_occ += 1
        b.common["counter"] += WORD + 1 + WORD
        words = 2 + (len(args) or 1)
        b.common["nodes"] += U.local_op(words)
        self.build["mate_field"] += U.local_op(words + 1) - U.local_op(words)
        b.pending.add(node)
        b.costs["insert"] += WORD
        return node

    def read(self, token):
        self.build["pair_test"] += 1
        if type(token) is not LinkedNode:
            raise ValueError("expected a linked template node")
        self.build["mate_read"] += WORD
        return token.mate

    def leaf(self, op, value):
        self.build["dispatch"] += 1
        first = getattr(self.b, op)(value)
        return self.issue_second(op, value, (), first)

    def binary(self, op, a, b):
        left, right = self.read(a), self.read(b)
        self.build["dispatch"] += 1
        first = getattr(self.b, op)(left, right)
        self.b._take(a)
        self.b._take(b)
        return self.issue_second(op, None, (a, b), first)

    def instantiate(self, emit):
        second = emit(self)
        return self.read(second), second


class Fused(Linked):
    """Fixed leaf/binary entry points already supply the opcode and arity."""

    def leaf(self, op, value):
        first = self.b._issue(op, value, ())
        return self.issue_second(op, value, (), first)

    def binary(self, op, a, b):
        left, right = self.read(a), self.read(b)
        self.b._take(left)
        self.b._take(right)
        first = self.b._issue(op, None, (left, right))
        self.b._take(a)
        self.b._take(b)
        return self.issue_second(op, None, (a, b), first)


class LinkedBuilder(Pending):
    def _take(self, node):
        # Private types only. Both internal types use identity hashing.
        self.costs["type_test"] += 1
        if not isinstance(node, Handle):
            raise ValueError("foreign or already consumed subtree")
        self.costs["lookup_test"] += WORD + 1
        try:
            self.pending.remove(node)
        except KeyError:
            raise ValueError("foreign or already consumed subtree") from None
        self.costs["erase"] += WORD


TEMPLATES = (Tape, Twin, Linked, Fused)


def builder(kind):
    if kind is Plain:
        return Plain()
    return LinkedBuilder() if kind in (Linked, Fused) else Pending()


def search(template, root, summary):
    """Never infer absence or full coverage from a pair alone."""
    c = Counter(hint_test=WORD + 1)
    if template.hint is not None:
        left, right, sigma, inputs = template.hint
        c["hint_read"] += U.local_op(4)
        n = template.b._next_occ
        c["node_count"] += WORD
        c["nonleaf"] += 1
        if sigma:
            c["room"] += 4
            if n < 3 * (2 * sigma + 1):
                sid = left.occ
                positions = {sid: sid, right.occ: sid}
                c["positions"] += 2 * (WORD + U.local_op(2)) + WORD
                groups = {sid: Group(left, positions, sigma, inputs)}
                c["group"] += U.local_op(4) + U.local_op(2)
                trial = _score(None, groups, n, *summary, c, "generated",
                               stop_on_first=True, reverse=True)
                c["decision"] += 1
                if trial.chosen is not None:
                    return trial
    c["fallback"] += 1
    index = _build_index(root, c, grouped=True, position_check="cardinality", construction=True)
    return _score(*index, *summary, c, "cardinality", stop_on_first=True, reverse=True)


def generate(kind, number, bits, track=False):
    b = builder(kind)
    t = kind(b, track) if kind in TEMPLATES else None
    if number is not None:
        root, x, bits = sample(number, b, repeat=t.repeat if t else None)
    elif t:
        pair = t.repeat(E2["build_g_15op_all_variant"])
        root = b.add(pair, E2["build_g_1op"](b))
        x = 3
    else:
        root, _, _ = mixed_body(b)
        x = 3
    return b, t, root if kind is Plain else b.finish(root), x, bits


def align(tree, original, mapping):
    # Test-only renaming by ordered paths. Never supplied to the solver.
    assert (tree.op, tree.val, len(tree.args)) == (original.op, original.val, len(original.args))
    assert type(tree.occ) is int and tree.occ not in mapping
    mapping[tree.occ] = original.occ
    for node, ref in zip(tree.args, original.args):
        align(node, ref, mapping)


def compare(number=None, bits=None):
    plain, _, original, x, bits = generate(Plain, number, bits)
    base = baseline_run(original, x, bits)
    common = plain.common.total()
    total = common + base["W_run"]
    summary = len(bits), sum(bits)
    if number is None:
        print("mixed N hits output common run total", *summary, base["acc"],
              common, base["W_run"], total)
    rows = {}
    for kind in (Pending, *TEMPLATES):
        ctrl, direct, tree, value, trace = generate(kind, number, bits)
        assert (value, trace, ctrl.common) == (x, bits, plain.common)
        assert baseline_run(tree, value, trace) == base
        b, t, root, value, trace = generate(kind, number, bits, True)
        assert (value, trace, b.common, b.costs) == (x, bits, plain.common, ctrl.costs)
        assert signature(tree) == signature(root)
        mapping = {}
        align(root, original, mapping)
        assert set(mapping) == set(range(plain._next_occ))
        if kind in (Pending, Tape):
            assert all(i == j for i, j in mapping.items())
        if kind is Pending:
            guard = b.costs
            result = Probe().search(root, b, summary)
            build = meta = 0
        else:
            assert b.costs == guard and t.build == direct.build and not direct.meta
            result = search(t, root, summary)
            build, meta = t.build.total(), t.meta.total()
        work, rw, plan = evaluate(root, x, bits, result, base)
        no_search = total + guard.total() + build
        actual = common + guard.total() + build + meta + result.search + rw + plan + work
        assert actual - no_search == meta + result.search + (result.chosen.adopt if result.chosen else 0)
        choice = identity(result)
        if choice:
            positions, region, timing = choice
            choice = frozenset(mapping[i] for i in positions), region, timing
        observed = choice, rw, plan, work, result.costs["fallback"]
        if kind is Tape:
            reference = observed
        if kind in (Twin, Linked, Fused):
            assert observed == reference
        rows[kind] = actual - total, actual - no_search, observed
        if number is None:
            print(kind.__name__, guard.total(), build, meta, result.search, rw, plan,
                  work, no_search, actual, actual - total, actual - no_search, observed[-1])
            if summary == (100, 100):
                assert total == 4238 and base["acc"] == 3003600
                assert choice == (frozenset([30, 61]), "loop", "entry")
                ids = sorted(identity(result)[0])
                assert ids == ([30, 61] if kind in (Pending, Tape) else [60, 61])
                print("positions", ids)
                if kind is Fused:
                    # Sensitivity only: replace each incremental field write by a separate write.
                    fields = t.build["mate_field"]
                    split = actual - fields + fields * WORD
                    assert split == total
                    print("separate-write sensitivity", split, "vs_plain", split - total)
                if t:
                    print("template", dict(t.build), "metadata", dict(t.meta), "search", dict(result.costs))
    return rows


def controls():
    g = E2["build_g_15op_all_variant"]
    for kind in TEMPLATES:
        for case in ("duplicate", "foreign", "discard", "binding", "literal"):
            def invalid(r):
                if case == "binding":
                    return r.var("z")
                if case == "literal":
                    return r.const(True)
                a = r.var("i")
                if case == "duplicate":
                    return r.add(a, a)
                if case == "foreign":
                    other = kind(builder(kind), False)
                    if kind is Tape:
                        other.order = []
                    return r.mul(a, other.const(1))
                return r.const(1)

            b = builder(kind)
            try:
                b.finish(kind(b, False).repeat(invalid))
            except ValueError as exc:
                print("rejected", kind.__name__, case, exc)
            else:
                raise AssertionError(case)

        for lane in (0, 1):
            b = builder(kind)
            pair = kind(b, True).repeat(g)
            try:
                b.add(pair, pair.args[lane])
            except ValueError as exc:
                assert "consumed" in str(exc)
            else:
                raise AssertionError("an instance was consumed twice")
        print("rejected reused roots in both lanes", kind.__name__)

        for leaf in ("i", "x"):
            b = builder(kind)
            t = kind(b, True)
            pair = t.repeat(g)
            extra = g(b) if leaf == "i" else E2["build_g_1op"](b)
            root = b.finish(b.add(pair, extra))
            result = search(t, root, (100, 100))
            positions = frozenset(a.occ for a in pair.args)
            if leaf == "i":
                positions |= {extra.occ}
            assert identity(result) == (positions, "loop", "entry")
            assert result.costs["fallback"] == int(leaf == "i")
            bits = [True] * 100
            evaluate(root, 3, bits, result, baseline_run(root, 3, bits))
            print("copies", kind.__name__, sorted(positions), "reads", result.chosen.reads)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    controls()
    print("mode guard template metadata search rewrite plan run no_search total vs_plain vs_own fallback")
    for n in (0, 96, 97, 100, 110, 111, 138, 139, 144, 145):
        rows = compare(bits=[True] * n)
        if n == 0:
            assert all(v[2][-1] and not v[2][0] for v in rows.values())
        if n == 100:
            assert [v[0] for v in rows.values()] == [347, 400, 93, 0, -31]
        if n in (96, 97):
            assert rows[Fused][0] == (5 if n == 96 else -4)
    rows = compare(bits=[True, False] * 50)
    assert rows[Fused][0] == 833
    totals = Counter()
    for number in range(SAMPLES):
        try:
            rows = compare(number)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        for kind, (delta, own, observed) in rows.items():
            label = kind.__name__
            totals[label + "_paid"] += delta < 0
            totals[label + "_vs_plain"] += delta
            totals[label + "_vs_own"] += own
            totals[label + "_fallback"] += observed[-1]
            totals[label + "_chosen"] += observed[0] is not None
            totals[label + "_choice_diff"] += observed[0] != rows[Pending][2][0]
    assert totals["Pending_vs_plain"] == 18784784
    print("samples", SAMPLES, "seed", SEED, dict(totals))


if __name__ == "__main__":
    main()
