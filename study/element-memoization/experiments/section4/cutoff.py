# SPDX-License-Identifier: Apache-2.0
"""Stop checking inside the original draws. Run with assertions enabled."""

import random
import sys
from collections import Counter

from batch import ALT, DEFAULT, THIRTY, decide
from before import DEEP, FULL, SINGLE, TALL, before, chain, fork, key
from binding import ADAPTER, Seen
from check import SAMPLES, SEED
from closing import BIND, Closed
from consumption import signature
from discovery import U, WORD
from joined import SHAPES, run as controls
from producer import PAIR
from targets import by_minimum


class Edge(Closed):
    """Check inside each existing leaf arm. Only an operation returns Seen."""

    def branch(self, depth):
        r = self.rng
        op = r.choice(("add", "mul"))
        d = depth - 1
        self.costs["child"] += 1
        if not d or r.randrange(4) == 0:
            a = self.raw.leaf(r)
            if a == "i":
                return self.propagate(op, a, self.rest(d))
        else:
            a = self.branch(d)
            if type(a) is Seen:
                return self.propagate(op, a, self.rest(d))
        self.costs["child"] += 1
        if not d or r.randrange(4) == 0:
            b = self.raw.leaf(r)
            if b == "i":
                return self.propagate(op, a, b)
        else:
            b = self.branch(d)
            if type(b) is Seen:
                return self.propagate(op, a, b)
        return op, a, b

    def operation(self, depth):
        # T is the root, so no return mark is needed. Its children have
        # positive depth under the same depth >= 2 contract as by_minimum.
        r = self.rng
        op = r.choice(("add", "mul"))
        d = depth - 1
        self.costs["child"] += 1
        if r.randrange(4) == 0:
            a = self.raw.leaf(r)
            if a == "i":
                return self.unobserved((op, a, self.rest(d)), self.form())
        else:
            a = self.branch(d)
            if type(a) is Seen:
                return self.unobserved((op, a, self.rest(d)), self.form())
        self.costs["child"] += 1
        if r.randrange(4) == 0:
            b = self.raw.leaf(r)
            if b == "i":
                return self.unobserved((op, a, b), self.form())
        else:
            b = self.branch(d)
            if type(b) is Seen:
                return self.unobserved((op, a, b), self.form())
        return self.clean_pair(op, a, b)

    def admit(self, t, form):
        self.costs["outer"] += 1
        if form != 2:
            return self.start_here((t, form, None))
        if not self.outer or self.rng.randrange(4) == 0:
            u = self.raw.leaf(self.rng)
            self.costs["child"] += 1
            if u == "i":
                return self.skip((t, form, u))
            return self.start_here((t, form, u))
        return self.tail(t, form, self.branch(self.outer))

    def tail(self, t, form, u):
        self.costs["child"] += 1
        if type(u) is Seen:
            return self.skip((t, form, u))
        return self.start_here((t, form, u))


class Single(Edge):
    """Only form zero is possible. A leaf T cannot pass."""

    def run(self, number, bits, shape):
        depth, self.outer, self.single = shape
        self.rng = random.Random(SEED + number)
        self.bits = bits
        self.costs = Counter(dispatch=1, root=1)
        if self.rng.randrange(4) == 0:
            return self.skip((self.raw.leaf(self.rng), 0, None))
        return self.operation(depth)

    def clean_pair(self, op, a, b):
        # One non-leaf child suffices only after the old grandchild test.
        self.costs["kinds"] += 2
        source = (op, a, b), 0, None
        if isinstance(a, tuple):
            if isinstance(b, tuple):
                return self.start_here(source)
            if self.tiny(a):
                return self.skip(source)
        elif not isinstance(b, tuple) or self.tiny(b):
            return self.skip(source)
        return self.start_here(source)


class Both(Single):
    """Form zero with one operation child cannot pass the original table."""

    def operation(self, depth):
        r = self.rng
        op = r.choice(("add", "mul"))
        d = depth - 1
        self.costs["kind_left"] += 1
        if r.randrange(4) == 0:
            return self.skip(((op, self.raw.leaf(r), self.rest(d)), 0, None))
        a = self.branch(d)
        self.costs["child"] += 1
        if type(a) is Seen:
            return self.skip(((op, a, self.rest(d)), 0, None))
        self.costs["kind_right"] += 1
        if r.randrange(4) == 0:
            return self.skip(((op, a, self.raw.leaf(r)), 0, None))
        b = self.branch(d)
        self.costs["child"] += 1
        if type(b) is Seen:
            return self.skip(((op, a, b), 0, None))
        return self.start_here(((op, a, b), 0, None))


# Retain the five original gate fields and return/sibling adapter. Bind
# the Seen constructor and the raw leaf entry. No TOKEN or new leaf list.
EDGE = ADAPTER + 2 * U.local_op(2) + BIND


def specialize(shape, gate):
    # One read and test per actual selection, then publish/read the entry.
    cost = WORD + 1 + 2 * WORD
    if not shape[2]:
        return Edge, cost
    assert gate.zero > 0 and gate.two == 0
    return (Both if gate.one else Single), cost + WORD + 1


def filtered(count, shape, bits, probe):
    # The pilot has no access to the direct route or its outcomes.
    selection = 0

    def bind(base):
        nonlocal selection
        kind, selection = specialize(shape, base)
        return kind(base)

    p = before(count, bits, shape, probe=probe, factory=bind, install=EDGE)
    if p.gate is not None:
        p.costs["select_generator"] += selection
    return p


def run(numbers, shape, bits):
    count = len(numbers)
    route = decide(count, bits, shape, base_only=False, builder=by_minimum)
    pilot = filtered(count, shape, bits, chain)
    alternate = filtered(count, shape, bits, fork)
    gates = {}
    fees = {}
    if route.path == "dispatch":
        kind, extra = specialize(shape, route.gate)
        gates["edge"] = Edge(route.gate)
        if kind is not Edge:
            gates["split"] = kind(route.gate)
        for plan in (pilot, alternate):
            if plan.gate is not None:
                assert type(plan.gate) is kind and key(plan.gate) == key(route.gate)
                assert plan.costs["select_generator"] == extra
    for name in gates:
        fees[name] = Counter()

    def audit(number, reference, ordinary, baseline):
        # Independent generation, construction and execution per distinct
        # producer. Reduce and Closed have the same acceptance and downstream
        # result. Compare on positions and all costs except consumption.
        for name, g in gates.items():
            trial = g.run(number, bits, shape)
            c = fees[name]
            assert g.receipt == reference.receipt
            c.update(g.costs)
            c["fee"] += g.costs.total()
            if isinstance(ordinary[1], dict):
                assert trial == baseline
                c["reject"] += g.costs.total()
                continue
            root, b, actual = trial
            tree, old, expected = ordinary
            assert not b.pending and signature(root) == signature(tree)
            assert (b.common, b.meta, b.inputs, b.search) == (old.common, old.meta, old.inputs, old.search)
            assert actual == expected and getattr(b, "ref", None) == getattr(old, "ref", None)
            assert b.costs.total() == WORD + 8 * b._next_occ + WORD + 1
            _, work, rw, plan, _ = expected
            total = b.common.total() + b.costs.total() + b.meta.total() + b.search.total() + work + rw + plan
            c["after"] += total - baseline[2]
            c["starts"] += 1

    _, base, net, _ = controls(numbers, shape, bits, observe=audit)
    if not gates:
        assert not pilot.gate and not alternate.gate
        net.update(edge=net["closed"], split=net["closed"], guarded=net["spine"], wide=net["fork"])
        return route.path, base, net, fees

    if "split" not in gates:
        fees["split"] = fees["edge"].copy()
    for name, c in fees.items():
        assert 2 * c["fee"] == c.total() - c["reject"] - c["after"] - c["starts"]
        assert c["starts"] == base["starts"] and c["after"] == base["delta"] - base["fee"]
        c["setup"] = route.costs.total() + EDGE + (extra if name == "split" else 0)
        net[name] = c["setup"] + c["fee"] + c["after"]
    # Fixed pilots keep their old quote. Install the specialized gate only
    # after a pass. A rejected batch pays no adapter and no per-task fee.
    for name, p, original in (("guarded", pilot, "spine"), ("wide", alternate, "fork")):
        net[name] = p.costs.total()
        if p.gate:
            net[name] += fees["split"]["fee"] + fees["split"]["after"]
            assert net[name] - net[original] == net["split"] - net["closed"]
        else:
            assert net[name] == net[original]
    return kind.__name__, base, net, fees


def cohort(first, shape, bits, count=SAMPLES):
    path, base, net, fees = run(range(first, first + count), shape, bits)
    print("first", first, "count", count, "shape", *shape, "hits", sum(bits),
          "path", path, "plain", base["plain"], "starts", base["starts"],
          "free", base["free"], *(f"{k}={v}" for k, v in net.items()))
    if fees:
        print("closed", "fee", base["fee"], "reject", base["reject"], "after", base["delta"] - base["fee"])
        for name, c in fees.items():
            free = net[name] + base["free"]
            print(name, *(f"{k}={c[k]}" for k in ("setup", "fee", "reject", "after", "child",
                  "tag", "switch", "kind_left", "kind_right", "kinds", "cut", "outer", "leaf",
                  "possible", "tail_kind", "inspect", "read_child", "grandchildren")),
                  "fetch", net[name] + WORD * c["switch"], "header", net[name] + 2 * WORD * c["tag"],
                  "branch", net[name] + c["child"], "free_pairs", free, "stress", free + PAIR * count)
    sys.stdout.flush()


FRESH = dict(mix=(1_300_000, DEFAULT, ALT), single=(1_320_000, SINGLE, ALT),
             deep=(1_340_000, DEEP, ALT), tall=(1_360_000, TALL, ALT),
             sparse=(1_300_000, DEFAULT, THIRTY), single_full=(1_320_000, SINGLE, FULL),
             full=(1_300_000, DEFAULT, FULL))


def grid():
    for j, shape in enumerate(SHAPES):
        for h in (0, 20, 25, 30, 35, 40, 45, 50, 60, 75, 100):
            bits = ALT if h == 50 else [True] * h + [False] * (100 - h)
            cohort(1_380_000 + j * 1000, shape, bits, 512)


def short(previous=False):
    for j, shape in enumerate(SHAPES[:4]):
        if not previous:
            for n in (1, 32, 64, 100, 113, 114, 128, 256, 512):
                cohort(1_390_000 + j * 1000, shape, ALT, n)
        for k in range(10):
            first = (1_220_000 if previous else 1_400_000) + j * 4000 + k * 384
            cohort(first, shape, ALT, 128)
            cohort(first + 128, shape, ALT, 256)


def counterexamples():
    # Prior misses, two false starts and the 72/73 price boundary.
    cohort(972_000, DEEP, ALT, 64)
    cohort(1_002_000, SINGLE, FULL, 1024)
    cohort(1_006_000, TALL, ALT, 1024)
    cohort(1_004_000, DEEP, [True] * 30 + [False] * 70, 1024)
    for h in (72, 73):
        cohort(1_203_000, TALL, [True] * h + [False] * (100 - h), 512)


def checks():
    from unittest.mock import patch
    from check import Source

    class Draw:
        def __init__(self, number):
            self.kinds, self.index = 0, 0

        def randrange(self, n):
            if n == 4:
                self.kinds += 1
                return 0 if self.kinds == leaf_child else 2
            assert n in (3, 13)
            return 0 if n == 13 else 2

        def choice(self, choices):
            if choices == ("add", "mul"):
                return "add"
            self.index += 1
            return choices[1 if pos == "all" or self.index == pos else 4]

        def randint(self, a, b):
            return 1

    class Raw(Source):
        # Observe actual ordinary recursive calls, including any remaining U.
        def __init__(self):
            self.leaves = set()

        def tree(self, rng, depth):
            first = rng.index + 1
            t = super().tree(rng, depth)
            self.leaves.update(range(first, rng.index + 1))
            return t

    base = decide(128, ALT, DEFAULT, base_only=False, builder=by_minimum).gate
    old, new = Closed(base), Edge(base)
    new.raw = Raw()
    leaf_child = None
    with patch("random.Random", Draw):
        for pos in ("none", *range(1, 13), "all"):
            new.raw.leaves.clear()
            ref = old.run(0, ALT, DEFAULT)
            actual = new.run(0, ALT, DEFAULT)
            assert old.receipt == new.receipt == Source().recipe(0)
            assert new.costs["child"] == old.costs["check"] and not new.costs["decode"]
            assert old.costs.total() - new.costs.total() == old.costs["decode"]
            if pos == "none":
                assert actual[2] == ref[2] and not actual[1].pending and not new.raw.leaves
                left, right = actual[0].args[0].args
                assert left is not right and left.occ != right.occ
            else:
                assert actual == ref and isinstance(actual[1], dict)
                i = 1 if pos == "all" else pos
                assert new.raw.leaves == set(range(i + 1, 13))
            print("full", pos, "child", new.costs["child"], "ordinary leaves", sorted(new.raw.leaves),
                  "old", old.costs.total(), "new", new.costs.total())

        for pos in ("none", "all"):
            _, _, net, _ = run(range(128), DEFAULT, ALT)
            assert (net["guarded"] < 0) == (pos == "none")
            print("same descriptor", pos, "spine", net["spine"], "guarded", net["guarded"])

        # If both children must be operations, a left leaf rules out every
        # possible right subtree. Even an i in that right subtree is ignored.
        pos, leaf_child = 2, 2
        base = decide(128, ALT, SINGLE, base_only=False, builder=by_minimum).gate
        assert specialize(SINGLE, base)[0] is Both
        old, direct = Closed(base), Both(base)
        direct.raw = Raw()
        assert direct.run(1, ALT, SINGLE) == old.run(1, ALT, SINGLE)
        assert old.receipt == direct.receipt and direct.raw.leaves == {2, 3, 4, 5}
        assert direct.costs == Counter(dispatch=1, root=1, kind_left=1, switch=1)
        print("single left leaf", "old", old.costs.total(), "both", direct.costs.total())

    seen = set()
    for shape in (*SHAPES, (2, 0, False), (5, 0, True)):
        for bits in (THIRTY, ALT, FULL):
            route = decide(128, bits, shape, base_only=False, builder=by_minimum)
            if route.path != "dispatch":
                continue
            kind, _ = specialize(shape, route.gate)
            seen.add(kind)
            ref, new = Closed(route.gate), kind(route.gate)
            for i in range(1_420_000, 1_420_064):
                old = ref.run(i, bits, shape)
                actual = new.run(i, bits, shape)
                assert new.receipt == ref.receipt
                if isinstance(old[1], dict):
                    assert actual == old
                else:
                    assert actual[2] == old[2] and signature(actual[0]) == signature(old[0])
    assert seen == {Edge, Both, Single}
    print("producer paths", sorted(cls.__name__ for cls in seen))

    for shape in SHAPES[:4]:
        numbers = range(1_430_000, 1_430_128)
        expected = run(numbers, shape, ALT)
        assert run(numbers[::-1], shape, ALT) == expected == run(numbers, shape, sorted(ALT))
        print("reverse and clustered matched", shape)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or FRESH:
        print("batch", label)
        if label == "checks":
            checks()
        elif label == "counter":
            counterexamples()
        elif label == "grid":
            grid()
        elif label in ("short", "previous"):
            short(previous=label == "previous")
        else:
            cohort(*FRESH[label])
