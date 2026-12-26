# SPDX-License-Identifier: Apache-2.0
"""Push structural requirements into the unfinished source. Keep assertions on."""

import random
import sys
from collections import Counter

from admission import plain
from batch import ALT, DEFAULT, THIRTY, decide, recipe
from before import DEEP, FULL, SINGLE, TALL, chain, fork, price
from check import SAMPLES, SEED, Source
from consumption import signature
from cutoff import EDGE, SHAPES, Edge, Seen, Single, filtered, specialize
from discovery import U, WORD
from targets import by_minimum


class Carry(Single):
    """Same yes/no as Single. A left leaf forces an operation grandchild on the right."""

    def operation(self, depth):
        r, d = self.rng, depth - 1
        op = r.choice(("add", "mul"))
        c = self.costs
        c["kinds"] += 1
        if r.randrange(4) == 0:
            a = self.raw.leaf(r)
            c["child"] += 1
            if a == "i":
                return self.skip(((op, a, self.rest(d)), 0, None))
            c["kinds"] += 1
            if r.randrange(4) == 0:
                return self.skip(((op, a, self.raw.leaf(r)), 0, None))
            return self.required(op, a, d)
        a = self.branch(d)
        c["child"] += 1
        if type(a) is Seen:
            return self.skip(((op, a, self.rest(d)), 0, None))
        c["kinds"] += 1
        if r.randrange(4) == 0:
            b = self.raw.leaf(r)
            c["child"] += 1
            if b == "i" or self.tiny(a):
                return self.skip(((op, a, b), 0, None))
        else:
            b = self.branch(d)
            c["child"] += 1
            if type(b) is Seen:
                return self.skip(((op, a, b), 0, None))
        return self.start_here(((op, a, b), 0, None))

    def required(self, op, a, depth):
        # The right-root operation has already been drawn as a kind.
        r, d = self.rng, depth - 1
        p = r.choice(("add", "mul"))
        c = self.costs
        c["required"] += 1
        if not d or r.randrange(4) == 0:
            x = self.raw.leaf(r)
            c["child"] += 1
            if x == "i":
                return self.skip(((op, a, (p, x, self.rest(d))), 0, None))
            c["required"] += 1
            if not d or r.randrange(4) == 0:
                return self.skip(((op, a, (p, x, self.raw.leaf(r))), 0, None))
            y = self.branch(d)
        else:
            x = self.branch(d)
            c["child"] += 1
            if type(x) is Seen:
                return self.skip(((op, a, (p, x, self.rest(d))), 0, None))
            if not d or r.randrange(4) == 0:
                y = self.raw.leaf(r)
                c["child"] += 1
                source = (op, a, (p, x, y)), 0, None
                return self.skip(source) if y == "i" else self.start_here(source)
            y = self.branch(d)
        c["child"] += 1
        source = (op, a, (p, x, y)), 0, None
        return self.skip(source) if type(y) is Seen else self.start_here(source)


class Capacity(Edge):
    """A live upper bound on operations in T, then on the remaining room in U."""

    def __init__(self, base, shape, floor):
        super().__init__(base)
        depth, outer, single = shape
        self.top = (1 << depth) - 1
        self.tail_max = (1 << outer) - 1
        self.floor = floor
        # The live T capacity is compared with the minimum T size needed in
        # the largest still possible form. A single never draws a suffix.
        self.need = floor if single else max(0, (floor - 1 - self.tail_max) // 2)

    def lost(self, d):
        # A leaf drawn before the depth limit erases a full potential subtree.
        c = self.costs
        c["depth"] += 1
        if not d:
            return False
        c["shrink"] += 2 * WORD + 3 + WORD + 1
        self.room -= (1 << d) - 1
        if self.room < self.minimum:
            c["cutoff"] += 1
            return True
        return False

    def branch(self, depth):
        r, d = self.rng, depth - 1
        op = r.choice(("add", "mul"))
        c = self.costs
        c["child"] += 1
        if not d or r.randrange(4) == 0:
            a = self.raw.leaf(r)
            if a == "i" or self.lost(d):
                return self.propagate(op, a, self.rest(d))
        else:
            a = self.branch(d)
            if type(a) is Seen:
                return self.propagate(op, a, self.rest(d))
        c["child"] += 1
        if not d or r.randrange(4) == 0:
            b = self.raw.leaf(r)
            if b == "i" or self.lost(d):
                return self.propagate(op, a, b)
        else:
            b = self.branch(d)
            if type(b) is Seen:
                return self.propagate(op, a, b)
        return op, a, b

    def run(self, number, bits, shape):
        depth, self.outer, self.single = shape
        self.bits = bits
        r = self.rng = random.Random(SEED + number)
        c = self.costs = Counter(dispatch=1, root=1)
        if r.randrange(4) == 0:
            t = self.raw.leaf(r)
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
            c["init_t"] += WORD
            self.room = 0
            return self.suffix(t, form)
        c["init_t"] += 2 * U.local_op(2)
        self.room, self.minimum = self.top, self.need
        t = self.branch(depth)
        c["root_test"] += 1
        if type(t) is Seen:
            return self.unobserved(t, self.form())
        # Preserve the old action table including its single-tree exclusions.
        c["unpack"] += U.local_op(3)
        return self.clean_pair(*t)

    def admit(self, t, form):
        self.costs["outer"] += 1
        if form == 2:
            return self.suffix(t, form)
        self.costs["form_floor"] += 2 * WORD + 2
        n = self.room
        if form:
            self.costs["twice"] += 2
            n = 2 * n + 1
        if n < self.floor:
            self.costs["cutoff"] += 1
            return self.skip((t, form, None))
        return self.start_here((t, form, None))

    def suffix(self, t, form):
        c = self.costs
        c["init_u"] += 3 * WORD + 3 + 2 * WORD + 1
        self.minimum = self.floor - 2 * self.room - 2
        self.room = self.tail_max
        if self.room < self.minimum:
            c["cutoff"] += 1
            return self.unobserved(t, form)
        c["tail_kind"] += 1
        if not self.outer or self.rng.randrange(4) == 0:
            u = self.raw.leaf(self.rng)
            c["leaf_test"] += WORD + 1
            if self.minimum > 0:
                c["cutoff"] += 1
                return self.skip((t, form, u))
            c["child"] += 1
            if u == "i":
                return self.skip((t, form, u))
            return self.start_here((t, form, u))
        return self.tail(t, form, self.branch(self.outer))


def limits(count, shape, bits):
    def save(floor, sub, tail, summary, c):
        p = by_minimum(floor, sub, tail, summary, c)
        p.gate.floor = floor
        return p

    route = decide(count, bits, shape, base_only=False, builder=save)
    assert route.path == "dispatch"
    old = route.gate.floor
    # Compare against a literal Closed start without the already sunk fee.
    # No fitting and no assumption that the old Whole quote still applies.
    c = Counter(read=2 * WORD, transfer=2 * U.local_op(2))
    hits = route.gate.summary[1]
    for n in range(3, old):
        c["next"] += 3
        fixed, rate = price(n, 0, c)
        c["test"] += 2
        if hits * rate > fixed:
            break
    else:
        c["next"] += 2
        n = old
    return route, old, n, c.total()


def prep(shape):
    # Publish/read old floor, bind branch and suffix, transfer shape, form
    # two capacities, read single, publish and read four constants.
    return (2 * WORD + 2 * U.local_op(2) + 2 * U.local_op(3) + 4
            + WORD + 1 + (0 if shape[2] else 4) + 2 * U.local_op(4))


def growth(b, out, baseline):
    _, work, rw, plan, _ = out
    return b.common.total() + b.costs.total() + b.meta.total() + b.search.total() + work + rw + plan - baseline[2]


def count_ops(t):
    return 0 if not isinstance(t, tuple) else 1 + count_ops(t[1]) + count_ops(t[2])


def run(numbers, shape, bits):
    from cutoff import run as previous
    count = len(numbers)
    if decide(count, bits, shape, base_only=False, builder=by_minimum).path != "dispatch":
        path, base, net, _ = previous(numbers, shape, bits)
        assert net["split"] == net["closed"]
        return path, base["plain"], {}, {"split": net["split"], "guarded": net["guarded"],
                                        "carry": net["split"], "old": net["split"], "literal": net["split"]}

    route, old, lower, scan = limits(count, shape, bits)
    gate = route.gate
    kind, extra = specialize(shape, gate)
    direct = kind(gate)
    # Both already enforces the full old predicate, as does Edge on mixed.
    carried = Carry(gate) if kind is Single else direct
    arms = {"split": direct, "old": Capacity(gate, shape, old), "literal": Capacity(gate, shape, lower)}
    if carried is not direct:
        arms["carry"] = carried
    pilot = filtered(count, shape, bits, chain)
    wide = filtered(count, shape, bits, fork)
    setup = route.costs.total() + EDGE
    rows = {name: Counter() for name in arms}
    total = 0
    for number in numbers:
        source, x, trace = recipe(number, shape, Source(), None)
        baseline = plain(source, x, bits)
        total += baseline[2]
        t, form, tail = source
        n = count_ops(t) * (1 if not form else 2) + form + count_ops(tail)
        for name, g in arms.items():
            r = rows[name]
            trial = g.run(number, bits, shape)
            assert g.receipt == (source, x, trace)
            start = not isinstance(trial[1], dict)
            fee = g.costs.total()
            r["fee"] += fee
            r["shrink"] += g.costs["shrink"]
            r["cuts"] += g.costs["cutoff"]
            r["switch"] += g.costs["switch"]
            r["required"] += g.costs["required"]
            if not start:
                assert trial == baseline
                r["reject"] += fee
                delta = 0
            else:
                root, b, out = trial
                assert not b.pending and signature(root) == signature(baseline[0])
                assert out[0] is not None and sum(out[0]) == baseline[1]["acc"]
                delta = growth(b, out, baseline)
                r["after"] += delta
                r["starts"] += 1
            if name == "split":
                accepted, reference, benefit = start, trial, delta
                continue
            bound = old if name == "old" else lower if name == "literal" else 0
            assert start == (accepted and n >= bound), (name, number, n, bound, shape)
            if start:
                assert out == reference[2] and delta == benefit
                assert b.costs == reference[1].costs and b.search == reference[1].search
            elif accepted:
                r["pruned"] += 1
                r["avoided"] += max(0, benefit)
                r["missed"] += max(0, -benefit)
                r["wins_lost"] += benefit < 0
                if name == "literal":
                    assert benefit >= 0
    if carried is direct:
        rows["carry"] = rows["split"].copy()
    rows["split"]["setup"] = setup + extra
    rows["carry"]["setup"] = setup + extra + (2 * WORD if kind is Single else 0)
    rows["old"]["setup"] = setup + prep(shape)
    rows["literal"]["setup"] = setup + prep(shape) + scan
    rows["old"]["floor"] = old
    rows["literal"]["floor"] = lower
    net = {name: r["setup"] + r["fee"] + r["after"] for name, r in rows.items()}
    for label, p in (("guarded", pilot), ("wide", wide)):
        net[label] = p.costs.total() + (net["split"] - setup - extra if p.gate else 0)
    return kind.__name__, total, rows, net


def cohort(first, shape, bits, count=SAMPLES):
    path, total, rows, net = run(range(first, first + count), shape, bits)
    print("first", first, "count", count, "shape", *shape, "hits", sum(bits),
          "path", path, "plain", total, *(f"{k}={v}" for k, v in net.items()))
    for name, r in rows.items():
        print(name, *(f"{k}={r[k]}" for k in ("setup", "fee", "reject", "after", "starts", "floor",
              "shrink", "cuts", "switch", "required", "pruned", "avoided", "wins_lost", "missed")))
    sys.stdout.flush()


def checks():
    from unittest.mock import patch
    from deferred import CHECK, local

    def trees(d):
        yield 1
        if d:
            for a in trees(d - 1):
                for b in trees(d - 1):
                    yield "add", a, b

    def events(t, d):
        if d:
            yield 4, int(isinstance(t, tuple))
        if isinstance(t, tuple):
            yield ("add", "mul"), 0
            yield from events(t[1], d - 1)
            yield from events(t[2], d - 1)
        else:
            yield 6, 1 if t == "i" else 4

    class Draw:
        def __init__(self, _):
            self.trace = iter(draws)

        def randrange(self, n):
            kind, value = next(self.trace)
            assert kind == n
            return value

        def choice(self, choices):
            return choices[self.randrange(choices if len(choices) == 2 else len(choices))]

        def randint(self, a, b):
            return 3

    counts = Counter()
    witness = False
    for shape in (SINGLE, TALL, DEFAULT):
        d, u, single = shape
        suffixes = [(0, None)] if single else [(0, None), (1, None), *((2, x) for x in trees(u))]
        for bits in (THIRTY, ALT, FULL):
            if decide(512, bits, shape, base_only=False, builder=by_minimum).path != "dispatch":
                continue
            route, high, low, _ = limits(512, shape, bits)
            gate = route.gate
            kind, _ = specialize(shape, gate)
            regular = kind(gate)
            late = CHECK[kind](gate)
            late.floor = low
            small, _ = local(kind, gate)
            variants = [(Capacity(gate, shape, high), high), (Capacity(gate, shape, low), low),
                        (late, low)]
            if kind is Single:
                variants.append((Carry(gate), 0))
            if small:
                variants.append((small, None))
            with patch("random.Random", Draw):
                for t in trees(d):
                    for form, tail in suffixes:
                        draws = list(events(t, d))
                        if not single:
                            draws.append((3, form))
                        if form == 2:
                            draws.extend(events(tail, u))
                        draws.append((13, 0))
                        source = t, form, tail
                        baseline = plain(source, 3, bits)
                        n = count_ops(t) * (1 if not form else 2) + form + count_ops(tail)
                        ref = regular.run(0, bits, shape)
                        accept = not isinstance(ref[1], dict)
                        if accept:
                            actual = growth(ref[1], ref[2], baseline)
                            fixed, rate = price(n, 0, Counter())
                            assert actual == fixed - sum(bits) * rate
                            if not witness and shape == SINGLE and bits == ALT and low <= n < high:
                                assert actual < 0
                                witness = True
                                print("miss", t, "floor", high, low, "downstream", actual,
                                      "split fee", regular.costs.total())
                        counts["sources"] += 1
                        for g, floor in variants:
                            trial = g.run(0, bits, shape)
                            assert g.receipt == regular.receipt == (source, 3, [])
                            start = not isinstance(trial[1], dict)
                            if floor is not None:
                                assert start == (accept and n >= floor)
                            if start:
                                assert accept and trial[2] == ref[2] and not trial[1].pending
                                assert signature(trial[0]) == signature(baseline[0])
                            else:
                                assert trial == baseline
                                if accept and floor != high:
                                    assert actual >= 0
                            counts[type(g).__name__] += 1
    assert witness
    print("literal shapes", sorted(counts.items()))
    for shape in (DEFAULT, SINGLE, DEEP, TALL, (2, 0, False)):
        numbers = range(1_480_000, 1_480_128)
        observed = run(numbers, shape, ALT)
        assert observed == run(numbers[::-1], shape, ALT) == run(numbers, shape, sorted(ALT))
        print("order matched", shape)
    for count in (1, 32, 64, 100, 113):
        path, _, rows, net = run(range(count), DEFAULT, ALT)
        assert not rows and net["split"] == net["carry"] == net["old"] == net["literal"]
        print("unchanged", count, path, net["split"])


def batches(label):
    from cutoff import FRESH
    if label == "grid":
        for j, shape in enumerate(SHAPES):
            for h in (0, 20, 25, 30, 35, 40, 45, 50, 60, 75, 100):
                bits = ALT if h == 50 else [True] * h + [False] * (100 - h)
                yield 1_380_000 + j * 1000, shape, bits, 512
    elif label in ("short", "fresh"):
        for j, shape in enumerate(SHAPES[:4]):
            if label == "fresh":
                yield 1_450_000 + j * 5000, shape, ALT, 5000
                continue
            for k in range(10):
                first = 1_400_000 + j * 4000 + k * 384
                yield first, shape, ALT, 128
                yield first + 128, shape, ALT, 256
    else:
        yield (*FRESH[label], SAMPLES)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    from cutoff import FRESH
    for label in sys.argv[1:] or FRESH:
        print("batch", label)
        if label == "checks":
            checks()
        else:
            for args in batches(label):
                cohort(*args)
