# SPDX-License-Identifier: Apache-2.0
"""Same Dispatch admission and E2 execution. Move decisions into source generation."""

import random
import sys
from collections import Counter

from admission import plain
from batch import ALT, DEFAULT, THIRTY, decide, recipe
from check import SAMPLES, SEED, Source
from construction import groups
from discovery import U, WORD, discover
from parent import account
from preflight import Dispatch


class Root(Dispatch):
    """Split at the original root draw. Do not start a watcher for a leaf T."""

    def __init__(self, fixed):
        self.raw = Source()
        self.summary = fixed.summary
        self.actions = fixed.actions
        self.possible = fixed.possible

    def inputs(self, source):
        # Common input draws. Only the test reads the receipt.
        x = self.rng.randint(-3, 3)
        trace = [bool(self.rng.getrandbits(1)) for _ in range(self.rng.randrange(13))]
        self.receipt = source, x, trace
        return x

    def skip(self, source):
        return plain(source, self.inputs(source), self.bits)

    def start_here(self, source):
        self.inputs(source)
        return self.start(source, self.summary)

    def unobserved(self, t, form):
        # Never change which source nodes are generated or their order.
        u = self.raw.tree(self.rng, self.outer) if form == 2 else None
        return self.skip((t, form, u))

    def form(self):
        return 0 if self.single else self.rng.randrange(3)

    def watch(self):
        self.clean = True
        self.costs["init"] += WORD

    def run(self, number, bits, shape):
        depth, self.outer, self.single = shape
        self.rng = random.Random(SEED + number)
        self.bits = bits
        c = self.costs = Counter(dispatch=1, root=1)
        if self.rng.randrange(4) == 0:
            t = Source.leaf(self, self.rng)
            form = self.form()
            c["outer"] += 1
            if form != 2:
                return self.skip((t, form, None))
            c["possible"] += WORD + 1
            if not self.possible:
                return self.unobserved(t, form)
            c["leaf"] += 1
            if t == "i":
                return self.unobserved(t, form)
            c["tail_kind"] += 1
            if not self.outer or self.rng.randrange(4) == 0:
                return self.skip((t, form, Source.leaf(self, self.rng)))
            self.watch()
            return self.tail(t, form, self.branch(self.outer))
        return self.operation(depth)

    def branch(self, depth):
        op = self.rng.choice(("add", "mul"))
        return op, self.tree(self.rng, depth - 1), self.tree(self.rng, depth - 1)

    def tail(self, t, form, u):
        self.costs["tail_flag"] += WORD + 1
        if not self.clean:
            return self.skip((t, form, u))
        return self.start_here((t, form, u))

    def operation(self, depth):
        # Isolate the root change. Even the old kind test is still billed.
        self.watch()
        t = self.branch(depth)
        form = self.form()
        u = self.tree(self.rng, self.outer) if form == 2 else None
        source = t, form, u
        return self.route(source, self.inputs(source), self.bits)


class Direct(Root):
    """Left and right are still the operands of the pending source tuple."""

    def operation(self, depth):
        op = self.rng.choice(("add", "mul"))
        self.watch()
        a = self.tree(self.rng, depth - 1)
        b = self.tree(self.rng, depth - 1)
        return self.finish_pair(op, a, b)

    def finish_pair(self, op, a, b):
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return self.unobserved((op, a, b), self.form())
        # Draw form only after completing both children. No tags written.
        form = self.form()
        c["kinds"] += 2
        left, right = isinstance(a, tuple), isinstance(b, tuple)
        c["lookup"] += U.local_op(3) + 1
        action = self.actions[form, left, right]
        t = op, a, b
        if not action:
            return self.unobserved(t, form)
        c["inspect"] += 1
        if action == 2:
            c["one"] += 1
            child = a if left else b
            c["grandchildren"] += U.local_op(2) + 3
            if not (isinstance(child[1], tuple) or isinstance(child[2], tuple)):
                return self.skip((t, form, None))
        c["outer"] += 1
        if form == 2:
            return self.tail(t, form, self.tree(self.rng, self.outer))
        return self.start_here((t, form, None))


class Open(Direct):
    """Also open the two child-kind branches. An immediate i can exit earlier."""

    def operation(self, depth):
        rng = self.rng
        op = rng.choice(("add", "mul"))
        c = self.costs
        c["left_kind"] += 1
        if rng.randrange(4) == 0:
            a = Source.leaf(self, rng)
            c["leaf"] += 1
            if a == "i":
                b = self.raw.tree(rng, depth - 1)
                return self.unobserved((op, a, b), self.form())
            self.watch()
        else:
            self.watch()
            a = self.branch(depth - 1)
        c["right_kind"] += 1
        if rng.randrange(4) == 0:
            b = Source.leaf(self, rng)
            c["leaf"] += 1
            if b == "i":
                return self.unobserved((op, a, b), self.form())
        else:
            b = self.branch(depth - 1)
        return self.finish_pair(op, a, b)


# Bind producer, plain subtree generator, summary, actions and leaf decision once.
BIND = 2 * U.local_op(5)
PAIR = 2 * U.local_op(2)


def compare(numbers, shape, bits, *, variants=None):
    route = decide(len(numbers), bits, shape, base_only=False)
    assert route.path == "dispatch"
    fixed = route.gate
    if variants is None:
        variants = dict(root=Root, direct=Direct, opened=Open)
    gates = dict(fixed=fixed)
    gates.update((name, variant(fixed)) for name, variant in variants.items())
    rows = {name: Counter() for name in gates}
    fees = {name: Counter() for name in gates}
    for number in numbers:
        source, x, trace = recipe(number, shape, Source(), None)
        baseline = plain(source, x, bits)
        fixed.clean = True
        fixed.costs = Counter(init=WORD, dispatch=1)
        assert recipe(number, shape, fixed, None) == (source, x, trace)
        original = fixed.route(source, x, bits)
        accepted = not isinstance(original[1], dict)
        reference = None
        if accepted:
            reference = groups(discover(baseline[0], len(bits), sum(bits), grouped=True,
                                        position_check="cardinality"))
        for name, gate in gates.items():
            if gate is fixed:
                selected = original
            else:
                selected = gate.run(number, bits, shape)
                assert gate.receipt == (source, x, trace)
                assert (not isinstance(selected[1], dict)) == accepted
            fee = gate.costs.total()
            fees[name].update(gate.costs)
            row = rows[name]
            delta = account(row, baseline, selected, fee, x, bits, reference)
            if gate is fixed:
                common = delta - fee
                old_fee = fee
            else:
                assert delta - fee == common
            row["less"] += fee < old_fee
            row["more"] += fee > old_fee
    for name, c in rows.items():
        assert c["fee"] == fees[name].total()
        assert c["delta"] == sum(c[k] for k in ("fee", "build_extra", "search", "rewrite", "run"))
    return route.costs.total(), rows, fees


def cohort(first, shape, bits):
    setup, rows, fees = compare(range(first, first + SAMPLES), shape, bits)
    c = rows["fixed"]
    print("first", first, "first_seed", SEED + first, "count", SAMPLES, "shape", shape,
          "record", len(bits), sum(bits), "plain", c["plain"], "setup", setup)
    shared = ("starts", "fallback", "build_extra", "search", "rewrite", "run", "free")
    print("common", *(f"{k}={c[k]}" for k in shared))
    for name, row in rows.items():
        assert all(row[k] == c[k] for k in shared)
        bind = 0 if name == "fixed" else BIND
        net = row["delta"] + setup + bind
        free = net + row["free"]
        extra = 0
        if name in ("direct", "opened"):
            calls, remainder = divmod(fees[name]["lookup"], U.local_op(3) + 1)
            assert not remainder
            extra = calls * PAIR
        print(name, "bind", bind, "fee", row["fee"], "reject", row["reject"],
              "less", row["less"], "more", row["more"], "total", row["plain"] + net,
              "net", net, "free_pairs", free, "stress", free + PAIR * SAMPLES,
              "spill", net + extra, "spill_free", free + extra)
        print("fees", *(f"{k}={v}" for k, v in sorted(fees[name].items())), flush=True)


BATCHES = {
    "anchor": (120_000, DEFAULT, ALT),
    "repeat": (220_000, DEFAULT, ALT),
    "earlier": (240_000, DEFAULT, ALT),
    "later": (260_000, DEFAULT, ALT),
    "prior": (300_000, DEFAULT, ALT),
    "recent": (320_000, DEFAULT, ALT),
    "fresh": (360_000, DEFAULT, ALT),
    "new": (380_000, DEFAULT, ALT),
    "single": (160_000, (3, 2, True), ALT),
    "deep": (140_000, (4, 3, False), ALT),
    "middle": (220_000, DEFAULT, THIRTY),
    "full": (220_000, DEFAULT, [True] * 100),
}


def checks():
    # Keep one producer across tasks, including a rejected U followed by a clean T.
    for bits, cases in (
        (ALT, [(120000, False, 15), (120009, False, 6), (120086, False, 28),
               (120001, True, 23)]),
        ([True] * 100, [(120009, True, 15), (120035, False, 18), (120013, True, 27)]),
    ):
        fixed = decide(SAMPLES, bits, DEFAULT, base_only=False).gate
        gate = Direct(fixed)
        for number, start, fee in cases:
            selected = gate.run(number, bits, DEFAULT)
            fixed.clean = True
            fixed.costs = Counter(init=WORD, dispatch=1)
            control = fixed.run(number, bits)
            assert gate.receipt == fixed.receipt == Source().recipe(number)
            assert (not isinstance(control[1], dict)) == start
            assert (not isinstance(selected[1], dict)) == start
            assert gate.costs.total() == fee
            print("record", sum(bits), "task", number, "start", start,
                  "fixed", fixed.costs.total(), "direct", fee)
    # Smaller depth, absent suffix operations, and a leaf T that can pass.
    for shape, bits in ((DEFAULT, ALT), ((2, 0, False), ALT), (DEFAULT, [True] * 100)):
        numbers = range(340_000, 340_256)
        forward = compare(numbers, shape, bits)
        assert forward == compare(numbers[::-1], shape, bits)
        print("reverse matched", shape, sum(bits), len(numbers))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or BATCHES:
        print("batch", label)
        if label == "checks":
            checks()
        else:
            cohort(*BATCHES[label])
