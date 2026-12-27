# SPDX-License-Identifier: Apache-2.0
"""Specialize the existing two child arms. No runtime source generation."""

import sys
from collections import Counter

from admission import plain
from batch import decide
from before import chain, fork, key
from consumption import signature
from cutoff import Both, EDGE, Edge, FRESH, Seen, Single, filtered, specialize
from discovery import U, WORD
from propagate import batches, growth
from targets import by_minimum


class Pair:
    """Fixed two-level expansion of Edge.branch inside the original draws."""

    def branch(self, depth):
        r, d = self.rng, depth - 1
        op = r.choice(("add", "mul"))
        c = self.costs
        if not d or r.randrange(4) == 0:
            a = self.raw.leaf(r)
            c["child"] += 1
            if a == "i":
                return self.propagate(op, a, self.rest(d))
        else:
            # No intermediate return for the left operation. Both inner
            # failures go directly to the outer ordinary right sibling.
            p, e = r.choice(("add", "mul")), d - 1
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                x = self.raw.leaf(r)
                if x == "i":
                    return self.propagate(op, (p, x, self.rest(e)), self.rest(d))
            else:
                x = self.branch(e)
                if type(x) is Seen:
                    return self.propagate(op, (p, x, self.rest(e)), self.rest(d))
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                y = self.raw.leaf(r)
                if y == "i":
                    return self.propagate(op, (p, x, y), self.rest(d))
            else:
                y = self.branch(e)
                if type(y) is Seen:
                    return self.propagate(op, (p, x, y), self.rest(d))
            a = p, x, y
        if not d or r.randrange(4) == 0:
            b = self.raw.leaf(r)
            c["child"] += 1
            if b == "i":
                return self.propagate(op, a, b)
        else:
            # The right operation needs no outer sibling on its failure arm.
            p, e = r.choice(("add", "mul")), d - 1
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                x = self.raw.leaf(r)
                if x == "i":
                    return self.propagate(op, a, (p, x, self.rest(e)))
            else:
                x = self.branch(e)
                if type(x) is Seen:
                    return self.propagate(op, a, (p, x, self.rest(e)))
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                y = self.raw.leaf(r)
                if y == "i":
                    return self.propagate(op, a, (p, x, y))
            else:
                y = self.branch(e)
                if type(y) is Seen:
                    return self.propagate(op, a, (p, x, y))
            b = p, x, y
        return op, a, b


class Mixed(Pair, Edge):
    pass


class UnaryForm(Pair, Single):
    pass


class BinaryChildren(Pair, Both):
    pass


class RootPair:
    """Static expansion at T. Directly enter the original rejection/clean arms."""

    def operation(self, depth):
        r, d = self.rng, depth - 1
        op = r.choice(("add", "mul"))
        c = self.costs
        if r.randrange(4) == 0:
            a = self.raw.leaf(r)
            c["child"] += 1
            if a == "i":
                return self.unobserved((op, a, self.rest(d)), self.form())
        else:
            # No intermediate return for the left operation. Both inner
            # failures go directly to the outer ordinary right sibling.
            p, e = r.choice(("add", "mul")), d - 1
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                x = self.raw.leaf(r)
                if x == "i":
                    return self.unobserved((op, (p, x, self.rest(e)), self.rest(d)), self.form())
            else:
                x = self.branch(e)
                if type(x) is Seen:
                    return self.unobserved((op, (p, x, self.rest(e)), self.rest(d)), self.form())
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                y = self.raw.leaf(r)
                if y == "i":
                    return self.unobserved((op, (p, x, y), self.rest(d)), self.form())
            else:
                y = self.branch(e)
                if type(y) is Seen:
                    return self.unobserved((op, (p, x, y), self.rest(d)), self.form())
            a = p, x, y
        if r.randrange(4) == 0:
            b = self.raw.leaf(r)
            c["child"] += 1
            if b == "i":
                return self.unobserved((op, a, b), self.form())
        else:
            # The right operation needs no outer sibling on its failure arm.
            p, e = r.choice(("add", "mul")), d - 1
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                x = self.raw.leaf(r)
                if x == "i":
                    return self.unobserved((op, a, (p, x, self.rest(e))), self.form())
            else:
                x = self.branch(e)
                if type(x) is Seen:
                    return self.unobserved((op, a, (p, x, self.rest(e))), self.form())
            c["child"] += 1
            if not e or r.randrange(4) == 0:
                y = self.raw.leaf(r)
                if y == "i":
                    return self.unobserved((op, a, (p, x, y)), self.form())
            else:
                y = self.branch(e)
                if type(y) is Seen:
                    return self.unobserved((op, a, (p, x, y)), self.form())
            b = p, x, y
        return self.clean_pair(op, a, b)


class RootMixed(RootPair, Mixed):
    pass


class RootSingle(RootPair, UnaryForm):
    pass


# Both has a different operation entry. Retain its earlier rejection.
ROOTS = {Edge: RootMixed, Single: RootSingle, Both: BinaryChildren}


KINDS = {Edge: Mixed, Single: UnaryForm, Both: BinaryChildren}
# Bind the alternative recursive entry and ordinary sibling entry once.
BIND_PAIR = 2 * U.local_op(2)


def run(numbers, shape, bits, *, root=False):
    route = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
    pilot = filtered(len(numbers), shape, bits, chain)
    wide = filtered(len(numbers), shape, bits, fork)
    if route.path != "dispatch":
        from cutoff import run as controls
        _, base, net, _ = controls(numbers, shape, bits)
        assert not pilot.gate and not wide.gate
        return Counter(plain=base["plain"], split=net["split"], pair=net["split"],
                       guarded=net["guarded"], combined=net["guarded"], wide=net["wide"])
    kind, extra = specialize(shape, route.gate)
    choice = ROOTS if root else KINDS
    bind = BIND_PAIR + (2 * WORD if root and kind is not Both else 0)
    old, pair = kind(route.gate), choice[kind](route.gate)
    for plan in (pilot, wide):
        if plan.gate is not None:
            assert type(plan.gate) is kind and key(plan.gate) == key(route.gate)
    c = Counter(setup=route.costs.total() + EDGE + extra + bind)
    old_fee = 0
    for i in numbers:
        ref = old.run(i, bits, shape)
        old_fee += old.costs.total()
        trial = pair.run(i, bits, shape)
        assert old.receipt == pair.receipt
        src, x, _ = pair.receipt
        base = plain(src, x, bits)
        c["plain"] += base[2]
        saved = old.costs["child"] - pair.costs["child"]
        marks = old.costs["tag"] - pair.costs["tag"]
        assert 0 <= marks <= saved
        assert old.costs == pair.costs + Counter(child=saved, tag=marks)
        c["returns"] += saved
        c["marks"] += marks
        c["fee"] += pair.costs.total()
        if isinstance(ref[1], dict):
            assert trial == ref == base
            c["reject"] += pair.costs.total()
            c["reject_saved"] += saved + marks
        else:
            root, b, out = trial
            assert not b.pending and signature(ref[0]) == signature(root) == signature(base[0])
            assert (b.common, b.costs, b.meta, b.search) == (ref[1].common, ref[1].costs,
                                                           ref[1].meta, ref[1].search)
            assert ref[2] == out and sum(out[0]) == base[1]["acc"]
            c["after"] += growth(b, out, base)
            c["starts"] += 1
    c["pair"] = c["setup"] + c["fee"] + c["after"]
    change = bind - c["returns"] - c["marks"]
    delta = c["after"] + old_fee
    c["split"] = route.costs.total() + EDGE + extra + delta
    assert c["pair"] == c["split"] + change
    c["guarded"] = pilot.costs.total() + (delta if pilot.gate else 0)
    c["combined"] = c["guarded"] + (change if pilot.gate else 0)
    c["wide"] = wide.costs.total() + (c["fee"] + c["after"] + bind if wide.gate else 0)
    return c


def cohort(first, shape, bits, count, *, root=False):
    c = run(range(first, first + count), shape, bits, root=root)
    print("first", first, "count", count, "hits", sum(bits),
          *(f"{k}={c[k]}" for k in ("plain", "starts", "setup", "fee", "reject", "reject_saved",
            "after", "returns", "marks", "split", "pair", "guarded", "combined", "wide")),
          "jump", c["pair"] + c["returns"], "spill", c["pair"] + 2 * WORD * c["returns"], flush=True)


def checks():
    from unittest.mock import patch
    from batch import ALT, recipe
    from check import Source
    from cutoff import DEEP, DEFAULT, FULL, SINGLE, TALL

    class Draw:
        def __init__(self, _):
            self.index = 0

        def randrange(self, n):
            assert n in (3, 4, 13)
            return 0 if n == 13 else 2

        def choice(self, choices):
            if choices == ("add", "mul"):
                return "add"
            self.index += 1
            return choices[1 if pos == "all" or self.index == pos else 4]

        def randint(self, a, b):
            assert self.index == leaves
            return 1

    # Count the suppressed intermediate checks independently on full trees.
    for shape in (DEFAULT, SINGLE, DEEP, TALL):
        d, u, single = shape
        leaves = (1 << d) + (0 if single else 1 << u)
        gate = decide(128, ALT, shape, base_only=False, builder=by_minimum).gate
        kind, _ = specialize(shape, gate)
        with patch("random.Random", Draw):
            for pos in ("none", *range(1, leaves + 1), "all"):
                oracle = recipe(0, shape, Source(), None)
                expected = plain(oracle[0], oracle[1], ALT)
                for root in (False, True):
                    old, new = kind(gate), (ROOTS if root else KINDS)[kind](gate)
                    reference, actual = old.run(0, ALT, shape), new.run(0, ALT, shape)
                    assert old.receipt == new.receipt == oracle
                    if pos == "none":
                        assert actual[2] == reference[2] and not actual[1].pending
                        assert signature(actual[0]) == signature(expected[0])
                        first = 1 if root and kind is not Both else 2
                        removed = sum(1 << level for level in range(first, d, 2))
                        if not single:
                            removed += sum(1 << level for level in range(1, u, 2))
                        assert old.costs["child"] - new.costs["child"] == removed
                    else:
                        assert actual == reference == expected
                        assert old.costs["switch"] == new.costs["switch"]
            print("full", shape, "first positions", leaves, "plus none and all")
    for j, shape in enumerate((DEFAULT, SINGLE, DEEP, TALL, (2, 0, False), (5, 4, False))):
        numbers = range(1_550_000 + j * 256, 1_550_128 + j * 256)
        for root in (False, True):
            c = run(numbers, shape, ALT, root=root)
            assert c == run(numbers[::-1], shape, ALT, root=root)
            assert c == run(numbers, shape, sorted(ALT), root=root)
        print("reverse and clustered", shape)
    for shape, bits, first in ((DEEP, ALT, 972_000), (SINGLE, FULL, 1_002_000),
                               (TALL, ALT, 1_006_000)):
        for root in (False, True):
            print("counter", root)
            cohort(first, shape, bits, 64 if first == 972_000 else 1024, root=root)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    root = sys.argv[1:2] == ["--root"]
    if root:
        print("root expansion")
    for label in sys.argv[2 if root else 1:] or FRESH:
        print("batch", label)
        if label == "checks":
            checks()
        elif label == "holdout":
            from batch import ALT
            from cutoff import SHAPES
            for j, shape in enumerate(SHAPES[:4]):
                cohort(1_500_000 + 5_000 * j, shape, ALT, 5000, root=root)
        else:
            for args in batches(label):
                cohort(*args, root=root)
