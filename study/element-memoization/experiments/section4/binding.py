# SPDX-License-Identifier: Apache-2.0
"""First i switches the rest of the source to ordinary generation. No lookahead."""

import sys
from collections import namedtuple

from batch import ALT, DEFAULT, decide
from check import SAMPLES, SEED, Source
from discovery import U, WORD
from producer import PAIR, compare
from targets import BATCHES, EXTRA, Minimum, by_minimum


class Returning(Minimum):
    """Stop observing at the first i. Only an unvisited right sibling needs work."""

    def __init__(self, base):
        super().__init__(base.summary, base.possible)
        self.zero, self.one, self.two = base.zero, base.one, base.two

    def watch(self):
        # Root.run also calls this for a leaf T followed by an operation U.
        # Neither return convention starts a flag.
        pass

    def rest(self, depth):
        self.costs["switch"] += 1
        return self.raw.tree(self.rng, depth)

    def branch(self, depth):
        op = self.rng.choice(("add", "mul"))
        a = self.tree(self.rng, depth - 1)
        if self.hit(a):
            return self.propagate(op, self.payload(a), self.rest(depth - 1))
        b = self.tree(self.rng, depth - 1)
        if self.hit(b):
            return self.propagate(op, a, self.payload(b))
        return op, a, b

    def tree(self, rng, depth):
        if not depth or rng.randrange(4) == 0:
            return self.leaf(rng)
        return self.branch(depth)

    def operation(self, depth):
        # At T's root there is no further parent to notify.
        op = self.rng.choice(("add", "mul"))
        a = self.tree(self.rng, depth - 1)
        if self.hit(a):
            t = op, self.payload(a), self.rest(depth - 1)
            return self.unobserved(t, self.form())
        b = self.tree(self.rng, depth - 1)
        if self.hit(b):
            return self.unobserved((op, a, self.payload(b)), self.form())
        return self.clean_pair(op, a, b)

    def tail(self, t, form, u):
        if self.hit(u):
            return self.skip((t, form, self.payload(u)))
        return self.start_here((t, form, u))


class Slot(Returning):
    """None is not a source value. Write and read the payload only on that edge."""

    def leaf(self, rng):
        value = Source.leaf(self, rng)
        self.costs["leaf"] += 1
        if value == "i":
            self.costs["write"] += WORD
            self.saved = value
            return None
        return value

    def hit(self, value):
        self.costs["check"] += 1
        return value is None

    def propagate(self, op, a, b):
        self.costs["write"] += WORD
        self.saved = op, a, b
        return None

    def payload(self, value):
        self.costs["read"] += WORD
        return self.saved


# Same three fields as the source triple. The token exists only at the return
# boundary. Never publish it in the source or pass it to an E2 constructor.
Seen = namedtuple("Seen", "op left right")
TOKEN = Seen("i", None, None)
LEAVES = ("x", TOKEN, -1, 0, 1, 2)


class Tagged(Returning):
    """Fuse leaf detection and child-return test, using a distinct triple type."""

    def leaf(self, rng):
        return rng.choice(LEAVES)

    def hit(self, value):
        self.costs["check"] += 1
        return type(value) is Seen

    def propagate(self, op, a, b):
        # Same source fields, charge the distinct constructor selection.
        self.costs["tag"] += 1
        return Seen(op, a, b)

    def payload(self, value):
        self.costs["decode"] += 1
        return "i" if value is TOKEN else value


# Both producers copy the same five inputs, bind a return convention and
# the ordinary sibling path. Also charge writing/binding token and leaf choices.
ADAPTER = 2 * U.local_op(5) + 2 * U.local_op(2)
EXTRA_SETUP = dict(slot=ADAPTER + WORD,
                   tagged=ADAPTER + U.local_op(3) + U.local_op(6) + 2 * U.local_op(2))
CASES = dict(BATCHES, **EXTRA, clean_a=(520_000, DEFAULT, ALT), clean_b=(540_000, DEFAULT, ALT))


# On these previous inputs replay the common execution once, after checking
# the selected branch and receipt of each producer. No historical bill is read.
SHARED = {"earlier", "later", "prior", "recent", "fresh", "new", "unseen", "next",
          "fresh_a", "fresh_b", "reserve_a", "reserve_b"}


def shared_compare(numbers, shape, bits, variants):
    from collections import Counter
    from admission import plain
    from batch import recipe
    from construction import groups
    from discovery import discover
    from parent import account

    def stop_at_builder(g):
        def finish(source, start):
            g.inputs(source)
            return start

        g.start_here = lambda source: finish(source, True)
        g.skip = lambda source: finish(source, False)

    route = decide(len(numbers), bits, shape, base_only=False)
    fixed = route.gate
    gates = {name: build(fixed) for name, build in variants.items()}
    for gate in gates.values():
        stop_at_builder(gate)
    row = Counter()
    fees = {name: Counter() for name in ("fixed", *gates)}
    rejected = Counter()
    for number in numbers:
        fixed.clean = True
        fixed.costs = Counter(init=WORD, dispatch=1)
        source, x, trace = recipe(number, shape, fixed, None)
        expected = Source().recipe(number) if shape == DEFAULT else recipe(number, shape, Source(), None)
        assert (source, x, trace) == expected
        selected = fixed.route(source, x, bits)
        accepted = not isinstance(selected[1], dict)
        fees["fixed"].update(fixed.costs)
        for name, g in gates.items():
            assert g.run(number, bits, shape) == accepted
            assert g.receipt == (source, x, trace)
            fees[name].update(g.costs)
            if not accepted:
                rejected[name] += g.costs.total()
        baseline = plain(source, x, bits) if accepted else selected
        reference = None
        if accepted:
            reference = groups(discover(baseline[0], len(bits), sum(bits), grouped=True,
                                        position_check="cardinality"))
        account(row, baseline, selected, fixed.costs.total(), x, bits, reference)
    rows = {"fixed": row}
    for name in gates:
        fee = fees[name].total()
        rows[name] = row.copy()
        rows[name]["fee"] = fee
        rows[name]["reject"] = rejected[name]
        rows[name]["delta"] += fee - row["fee"]
    for r in rows.values():
        assert r["delta"] == sum(r[k] for k in ("fee", "build_extra", "search", "rewrite", "run"))
    return route.costs.total(), rows, fees


def paired(numbers, shape, bits, *, shared=False):
    route = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
    assert route.path == "dispatch"
    base = route.gate
    variants = dict(minimum=lambda _: base, slot=lambda _: Slot(base), tagged=lambda _: Tagged(base))
    test = shared_compare if shared else compare
    setup, rows, fees = test(numbers, shape, bits, variants=variants)
    minimum = route.costs.total()
    bills = dict(fixed=setup, minimum=minimum,
                 **{k: minimum + v for k, v in EXTRA_SETUP.items()})
    for name in EXTRA_SETUP:
        c = fees[name]
        assert not any(c[k] for k in ("init", "flag", "tail_flag", "mark"))
        assert all(c[k] == fees["minimum"][k] for k in ("cut", "inspect", "grandchildren"))
    assert fees["slot"]["write"] == fees["slot"]["read"] == WORD * fees["tagged"]["decode"]
    assert fees["slot"]["check"] == fees["tagged"]["check"]
    assert fees["slot"]["switch"] == fees["tagged"]["switch"]
    return bills, rows, fees


def cohort(first, shape, bits, count=SAMPLES, *, shared_execution=False):
    bills, rows, fees = paired(range(first, first + count), shape, bits, shared=shared_execution)
    base = rows["fixed"]
    print("first", first, "first_seed", SEED + first, "count", count, "shape", shape,
          "record", len(bits), sum(bits), "plain", base["plain"])
    shared = ("starts", "fallback", "build_extra", "search", "rewrite", "run", "free")
    print("common", *(f"{k}={base[k]}" for k in shared))
    for name, row in rows.items():
        assert all(row[k] == base[k] for k in shared)
        net = row["delta"] + bills[name]
        free = net + row["free"]
        c = fees[name]
        # Independent sensitivities: extra header write/read, a separate tag
        # on every observed return, or a separately fetched generator handle.
        print(name, "setup", bills[name], "fee", row["fee"], "reject", row["reject"],
              "total", row["plain"] + net, "net", net, "free_pairs", free,
              "header", net + 2 * WORD * c["tag"], "separate", net + 2 * WORD * c["check"],
              "fetch", net + WORD * c["switch"], "stress", free + PAIR * count)
        print("fees", *(f"{k}={v}" for k, v in sorted(c.items())), flush=True)


def short(first, count):
    bills, rows, _ = paired(range(first, first + count), DEFAULT, ALT)
    print("prefix", first, count, "plain", rows["fixed"]["plain"],
          "free", rows["fixed"]["free"],
          *(f"{k}={bills[k] + v['delta']}" for k, v in rows.items()), flush=True)


def checks():
    from unittest.mock import patch

    # Exercise every possible first i on a full T and U, and two extremes.
    class Draw:
        def __init__(self, number):
            self.index = 0

        def randrange(self, n):
            assert n in (3, 4, 13)
            return 0 if n == 13 else 2

        def choice(self, choices):
            if choices == ("add", "mul"):
                return "add"
            assert len(choices) == 6
            self.index += 1
            return choices[1 if pos == "all" or self.index == pos else 4]

        def randint(self, a, b):
            assert self.index == 12
            return 1

    with patch("random.Random", Draw):
        for pos in ("none", *range(1, 13), "all"):
            bills, rows, fees = paired(range(128), DEFAULT, ALT)
            assert rows["tagged"]["starts"] == (128 if pos == "none" else 0)
            assert fees["slot"]["leaf"] == 128 * (12 if pos == "none" else 1 if pos == "all" else pos)
            # T's root exits directly. U's root must return to tail(): both
            # paths propagate through two triples on these full trees.
            assert fees["tagged"]["tag"] == 128 * (0 if pos == "none" else 2)
            assert fees["tagged"]["decode"] == 128 * (0 if pos == "none" else 3)
            print("full", pos, "plain", rows["fixed"]["plain"],
                  *(f"{k}={bills[k] + v['delta']}" for k, v in rows.items()),
                  "checks", fees["tagged"]["check"] // 128, "switch", fees["tagged"]["switch"] // 128)

    # Same gate across dirty, clean, optional U, and leaf-T receipts.
    for bits in (ALT, [True] * 100):
        base = decide(SAMPLES, bits, DEFAULT, base_only=False, builder=by_minimum).gate
        gates = (base, Slot(base), Tagged(base))
        for number in (120000, 120001, 120009, 120035, 120072, 120256, 120074, 120086):
            starts = []
            for g in gates:
                root, result, _, _ = g.run(number, bits, DEFAULT)
                assert g.receipt == Source().recipe(number)
                starts.append(not isinstance(result, dict))
                if number == 120001:
                    assert starts[-1]
                    a, b = root.args
                    assert a is not b and a.occ != b.occ
            assert len(set(starts)) == 1
            print("record", sum(bits), number, "start", starts[0], *(g.costs.total() for g in gates))
    for label in ("earlier", "deep", "full", "middle", "single"):
        first, shape, bits = CASES[label]
        numbers = range(first, first + 128)
        bills, rows, fees = paired(numbers, shape, bits)
        assert (bills, rows, fees) == paired(numbers[::-1], shape, bits)
        other, compact, charges = paired(numbers, shape, bits, shared=True)
        assert (bills, fees) == (other, charges)
        for k, row in rows.items():
            for field in ("plain", "fee", "reject", "delta", "free", "starts", "fallback",
                          "build_extra", "search", "rewrite", "run"):
                assert row[field] == compact[k][field]
        print("reverse and common execution matched", label, len(numbers))

    # These batch decisions never invoke the minimum builder.
    for n in (1, 32, 64, 100, 113):
        old = decide(n, ALT, DEFAULT, base_only=False)
        new = decide(n, ALT, DEFAULT, base_only=False, builder=by_minimum)
        assert old.path != "dispatch" and old.path == new.path
        assert old.costs == new.costs and type(old.gate) is type(new.gate)
        print("unchanged", n, old.path, old.costs.total())
    for first in (120_000, 520_000):
        for count in (114, 512):
            short(first, count)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or CASES:
        print("batch", label)
        if label == "checks":
            checks()
        elif label == "prefixes":
            for count in (128, 256):
                for first, shape, bits in CASES.values():
                    if shape == DEFAULT and bits == ALT:
                        short(first, count)
        else:
            cohort(*CASES[label], shared_execution=label in SHARED)
