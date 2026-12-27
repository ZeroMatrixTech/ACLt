# SPDX-License-Identifier: Apache-2.0
"""Keep child kinds in control flow. Same source draws and Dispatch predicate."""

import sys

from batch import ALT, DEFAULT, decide
from check import SAMPLES, SEED, Source
from discovery import U, WORD
from producer import BATCHES, BIND, PAIR, Direct, compare


# In addition to Direct's binding, read the old table, pass two literals to
# each row builder, make three 3-key reads, write a three-word row and
# publish/read the four fixed row handles. No per-program code generation.
ROW_SETUP = WORD + 4 * (2 * U.local_op(2) + 3 * U.local_op(3) + U.local_op(3))
ROW_SETUP += 2 * U.local_op(4)


class Late(Direct):
    """Test both kinds only after the T binding check, before drawing form."""

    def __init__(self, fixed):
        super().__init__(fixed)
        actions = self.actions

        def row(left, right):
            return actions[0, left, right], actions[1, left, right], actions[2, left, right]

        self.ll = row(False, False)
        self.lo = row(False, True)
        self.ol = row(True, False)
        self.oo = row(True, True)

    def finish_pair(self, op, a, b):
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return self.unobserved((op, a, b), self.form())
        return self.clean_pair(op, a, b)

    def clean_pair(self, op, a, b):
        self.costs["kinds"] += 2
        if isinstance(a, tuple):
            if isinstance(b, tuple):
                return self.both((op, a, b))
            return self.left((op, a, b))
        if isinstance(b, tuple):
            return self.right((op, a, b))
        return self.neither((op, a, b))

    # Each arm receives the finished T only. Across the form draw there is
    # no extra operand, row selector, closure or saved kind. actions_for
    # can request grandchild inspection only on the two mixed arms.
    def neither(self, t):
        form = self.form()
        self.costs["row"] += WORD + 1
        if not self.ll[form]:
            return self.unobserved(t, form)
        return self.admit(t, form)

    def both(self, t):
        form = self.form()
        self.costs["row"] += WORD + 1
        if not self.oo[form]:
            return self.unobserved(t, form)
        return self.admit(t, form)

    def left(self, t):
        form = self.form()
        self.costs["row"] += WORD + 1
        action = self.ol[form]
        if not action:
            return self.unobserved(t, form)
        self.costs["inspect"] += 1
        if action == 2 and self.tiny(t[1]):
            return self.skip((t, form, None))
        return self.admit(t, form)

    def right(self, t):
        form = self.form()
        self.costs["row"] += WORD + 1
        action = self.lo[form]
        if not action:
            return self.unobserved(t, form)
        self.costs["inspect"] += 1
        if action == 2 and self.tiny(t[2]):
            return self.skip((t, form, None))
        return self.admit(t, form)

    def tiny(self, child):
        self.costs["read_child"] += WORD
        self.costs["grandchildren"] += U.local_op(2) + 3
        return not (isinstance(child[1], tuple) or isinstance(child[2], tuple))

    def admit(self, t, form):
        self.costs["outer"] += 1
        if form == 2:
            return self.tail(t, form, self.tree(self.rng, self.outer))
        return self.start_here((t, form, None))


class Early(Late):
    """Split at each original kind draw. The left arm contains its own right draw."""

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
            c["right_kind"] += 1
            if rng.randrange(4) == 0:
                b = Source.leaf(self, rng)
                c["leaf"] += 1
                if b == "i":
                    return self.unobserved((op, a, b), self.form())
                # A non-leaf U can still follow. Initialise the observer
                # only if the two known-clean leaves actually need it.
                return self.clean_leaves((op, a, b))
            self.watch()
            b = self.branch(depth - 1)
            c["flag"] += WORD + 1
            if not self.clean:
                return self.unobserved((op, a, b), self.form())
            return self.right((op, a, b))

        self.watch()
        a = self.branch(depth - 1)
        c["right_kind"] += 1
        if rng.randrange(4) == 0:
            b = Source.leaf(self, rng)
            c["leaf"] += 1
            if b == "i":
                return self.unobserved((op, a, b), self.form())
            c["flag"] += WORD + 1
            if not self.clean:
                return self.unobserved((op, a, b), self.form())
            return self.left((op, a, b))
        b = self.branch(depth - 1)
        c["flag"] += WORD + 1
        if not self.clean:
            return self.unobserved((op, a, b), self.form())
        return self.both((op, a, b))

    def clean_leaves(self, t):
        form = self.form()
        self.costs["row"] += WORD + 1
        if not self.ll[form]:
            return self.unobserved(t, form)
        self.costs["outer"] += 1
        if form == 2:
            self.watch()
            return self.tail(t, form, self.tree(self.rng, self.outer))
        return self.start_here((t, form, None))


VARIANTS = dict(direct=Direct, early=Early, late=Late)
CASES = dict(BATCHES, unseen=(400_000, DEFAULT, ALT), next=(420_000, DEFAULT, ALT))


def cohort(first, shape, bits, count=SAMPLES):
    setup, rows, fees = compare(range(first, first + count), shape, bits, variants=VARIANTS)
    base = rows["fixed"]
    print("first", first, "first_seed", SEED + first, "count", count, "shape", shape,
          "record", len(bits), sum(bits), "plain", base["plain"], "setup", setup)
    shared = ("starts", "fallback", "build_extra", "search", "rewrite", "run", "free")
    print("common", *(f"{k}={base[k]}" for k in shared))
    lookups, rem = divmod(fees["direct"]["lookup"], U.local_op(3) + 1)
    assert not rem
    for name, row in rows.items():
        assert all(row[k] == base[k] for k in shared)
        bind = 0 if name == "fixed" else BIND
        layout = ROW_SETUP if name in ("early", "late") else 0
        if layout:
            assert fees[name]["row"] == lookups * (WORD + 1)
            assert fees[name]["grandchildren"] == fees["direct"]["grandchildren"]
        net = row["delta"] + setup + bind + layout
        free = net + row["free"]
        # Separate sensitivity checks: a non-inline jump or an indirect row
        # address for the new arms, versus a spill of both operands for Direct.
        print(name, "bind", bind, "layout", layout, "fee", row["fee"], "reject", row["reject"],
              "total", row["plain"] + net, "net", net, "free_pairs", free,
              "jump", net + (lookups if layout else 0),
              "indirect", net + (WORD * lookups if layout else 0),
              "spill", net + (PAIR * lookups if name == "direct" else 0),
              "stress", free + PAIR * count)
        print("fees", *(f"{k}={v}" for k, v in sorted(fees[name].items())), flush=True)


def checks():
    from parent import Observe

    assert ROW_SETUP == 100
    for bits, cases in (
        (ALT, [(120000, False, 17, 15), (120072, False, 4, 13), (120004, False, 12, 15),
               (120256, False, 21, 24), (120074, True, 16, 19), (120001, True, 20, 20)]),
        ([True] * 100, [(120013, True, 26, 26), (120046, True, 27, 27)]),
    ):
        fixed = decide(SAMPLES, bits, DEFAULT, base_only=False).gate
        gates = Early(fixed), Late(fixed)
        for gate in gates:
            for form in range(3):
                for left, right, row in ((False, False, gate.ll), (False, True, gate.lo),
                                         (True, False, gate.ol), (True, True, gate.oo)):
                    assert row[form] == fixed.actions[form, left, right]
                    if row[form] == 2:
                        assert left != right and form == 0
        for number, start, early, late in cases:
            for gate, price in zip(gates, (early, late)):
                root, result, _, _ = gate.run(number, bits, DEFAULT)
                assert gate.receipt == Source().recipe(number)
                assert (not isinstance(result, dict)) == start
                assert gate.costs.total() == price
                if number == 120001:
                    a, b = root.args
                    assert a is not b and a.occ != b.occ
            print("record", sum(bits), "task", number, "start", start, "early", early, "late", late)
    # Exercise the actual builder used by Whole.start, including a dangling handle.
    for case in ("twice", "foreign", "orphan"):
        b = Observe()
        leaf = b.const(1)
        try:
            if case == "twice":
                b.add(leaf, leaf)
            elif case == "foreign":
                b.mul(leaf, Observe().const(1))
            else:
                b.finish(b.const(2))
        except ValueError as exc:
            expected = "unconsumed subtree" if case == "orphan" else "foreign or already consumed subtree"
            assert str(exc) == expected
            print("rejected", case, exc)
        else:
            raise AssertionError(case)

    for shape, bits in ((DEFAULT, ALT), ((2, 0, False), ALT), (DEFAULT, [True] * 100)):
        numbers = range(340_000, 340_256)
        forward = compare(numbers, shape, bits, variants=VARIANTS)
        assert forward == compare(numbers[::-1], shape, bits, variants=VARIANTS)
        print("reverse matched", shape, sum(bits), len(numbers))
    # Concentrated inputs, not new independent samples. Pay for every copy.
    for number in (120000, 120072, 120074, 120001):
        copies = [number] * 256
        setup, rows, _ = compare(copies, DEFAULT, ALT, variants=VARIANTS)
        costs = {name: setup + row["delta"] for name, row in rows.items()}
        costs["direct"] += BIND
        for name in ("early", "late"):
            costs[name] += BIND + ROW_SETUP
        print("copies", len(copies), "task", number, "starts", rows["fixed"]["starts"],
              "plain", rows["fixed"]["plain"], *(f"{k}={v}" for k, v in costs.items()))
    for count in (128, 256, 512):
        cohort(*CASES["anchor"], count=count)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or CASES:
        print("batch", label)
        if label == "checks":
            checks()
        else:
            cohort(*CASES[label])
