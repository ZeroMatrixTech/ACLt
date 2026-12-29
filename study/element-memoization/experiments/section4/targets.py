# SPDX-License-Identifier: Apache-2.0
"""Bind code targets directly from the original prefix decisions, without action rows."""

import sys

from batch import ALT, DEFAULT, Route, decide
from check import SAMPLES, SEED, Source
from discovery import U, WORD
from flow import CASES, ROW_SETUP, Late
from preflight import compile_table
from producer import BIND, PAIR, compare


class Bound(Late):
    def __init__(self, summary, possible):
        # No Dispatch.actions, Late rows, generated Python code or bound closures.
        self.raw = Source()
        self.summary = summary
        self.possible = possible

    def finish_pair(self, op, a, b):
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return self.unobserved((op, a, b), self.form())
        # One code word read and one indirect transfer, even on rejection.
        c["target"] += WORD + 1
        return self.enter(op, a, b)


class ByShape(Bound):
    def enter(self, op, a, b):
        self.costs["kinds"] += 2
        if isinstance(a, tuple):
            if isinstance(b, tuple):
                return self.two(self, (op, a, b))
            return self.first(self, (op, a, b))
        if isinstance(b, tuple):
            return self.second(self, (op, a, b))
        return self.zero(self, (op, a, b))


def any_form(g, t):
    return g.admit(t, g.form())


def no_form(g, t):
    return g.unobserved(t, g.form())


def repeated(g, t):
    form = g.form()
    g.costs["repeat"] += 1
    if not form:
        return g.skip((t, form, None))
    return g.admit(t, form)


def with_suffix(g, t):
    form = g.form()
    g.costs["outer"] += 1
    if form != 2:
        return g.skip((t, form, None))
    return g.tail(t, form, g.tree(g.rng, g.outer))


def inspect_left(g, t):
    form = g.form()
    g.costs["inspect"] += 1
    if not form and g.tiny(t[1]):
        return g.skip((t, form, None))
    return g.admit(t, form)


def inspect_right(g, t):
    form = g.form()
    g.costs["inspect"] += 1
    if not form and g.tiny(t[2]):
        return g.skip((t, form, None))
    return g.admit(t, form)


class ByForm(Bound):
    def enter(self, op, a, b):
        # Finish the source tuple before drawing form. Only T travels forward.
        return self.dispatch_form((op, a, b))

    def dispatch_form(self, t):
        form = self.form()
        return self.targets[form](self, t, form)


def skip(g, t, form):
    return g.unobserved(t, form)


def start(g, t, form):
    return g.start_here((t, form, None))


def suffix(g, t, form):
    return g.tail(t, form, g.tree(g.rng, g.outer))


def both(g, t):
    g.costs["children"] += U.local_op(2) + 1
    a, b = t[1], t[2]
    if not isinstance(a, tuple):
        return False
    g.costs["children"] += 1
    return isinstance(b, tuple)


def either(g, t):
    g.costs["children"] += U.local_op(2) + 1
    a, b = t[1], t[2]
    if isinstance(a, tuple):
        return True
    g.costs["children"] += 1
    return isinstance(b, tuple)


def need_both(g, t, form):
    return start(g, t, form) if both(g, t) else skip(g, t, form)


def need_either(g, t, form):
    return start(g, t, form) if either(g, t) else skip(g, t, form)


def suffix_both(g, t, form):
    return suffix(g, t, form) if both(g, t) else skip(g, t, form)


def suffix_either(g, t, form):
    return suffix(g, t, form) if either(g, t) else skip(g, t, form)


def single_mixed(g, t, form):
    # The single-tree floor is at least three. Two leaves cannot pass.
    c = g.costs
    c["children"] += U.local_op(2) + 2
    a, b = t[1], t[2]
    if isinstance(a, tuple):
        if isinstance(b, tuple):
            return start(g, t, form)
        child = a
    else:
        if not isinstance(b, tuple):
            return skip(g, t, form)
        child = b
    c["grandchildren"] += U.local_op(2) + 3
    if isinstance(child[1], tuple) or isinstance(child[2], tuple):
        return start(g, t, form)
    return skip(g, t, form)


def bind(kind, floor, sub, tail, summary, costs):
    # Retain compile_table and replace the old second pass (actions_for).
    # All selection constants below describe the grammar, never the sample.
    assert floor >= 3 and sub >= 1 and tail >= 0
    table, costs["prefix"] = compile_table(floor, sub, tail)
    costs["adapter"] = 2 * U.local_op(2) + 1  # kind and builder selection
    costs["table"] = 2 * WORD
    possible = table[2, 0]
    costs["possible"] = U.local_op(2) + WORD
    gate = kind(summary, possible)

    def test(form, k):
        costs["prefix_test"] += U.local_op(2) + 1  # fixed indices, prefix read and branch
        return table[form, k]

    if kind is ByShape:
        # Increasing form at a fixed prefix can only increase the stored maximum.
        def choose(k, first):
            costs["arguments"] += 2 * U.local_op(2)
            if test(0, k):
                return first
            if test(1, k):
                return repeated
            if test(2, k):
                return with_suffix
            return no_form

        gate.zero = choose(1, any_form)
        gate.first = choose(2, inspect_left)
        gate.second = choose(2, inspect_right)
        gate.two = choose(3, any_form)
        slots = 4
    else:
        # At a fixed form, increasing the number of binary children increases
        # the prefix maximum. The mixed single-tree case keeps the tiny check.
        def choose(form, all_ok, mixed, two):
            costs["arguments"] += 2 * U.local_op(4)
            if test(form, 1):
                return all_ok
            if test(form, 2):
                return mixed
            if test(form, 3):
                return two
            return skip

        gate.targets = (choose(0, start, single_mixed, need_both),
                        choose(1, start, need_either, need_both),
                        choose(2, suffix, suffix_either, suffix_both))
        slots = 3
    # Charge all target returns, writes, publication and initial binding.
    # Per-task target reads and jumps are additional.
    costs["slots"] = slots * (2 * WORD + WORD) + 2 * U.local_op(slots)
    costs["bind"] = BIND
    return Route("dispatch", costs, gate)


def by_shape(*args):
    return bind(ByShape, *args)


def by_form(*args):
    return bind(ByForm, *args)


class Minimum(Late):
    """Fixed arms. Read one scalar operand, not a row or callable."""

    def __init__(self, summary, possible):
        self.raw = Source()
        self.summary = summary
        self.possible = possible

    def neither(self, t):
        form = self.form()
        self.costs["cut"] += WORD + 1
        if form < self.zero:
            return self.unobserved(t, form)
        return self.admit(t, form)

    def both(self, t):
        form = self.form()
        self.costs["cut"] += WORD + 1
        if form < self.two:
            return self.unobserved(t, form)
        return self.admit(t, form)

    def left(self, t):
        form = self.form()
        self.costs["cut"] += WORD + 1
        if form < self.one:
            return self.unobserved(t, form)
        self.costs["inspect"] += 1
        if not form and self.tiny(t[1]):
            return self.skip((t, form, None))
        return self.admit(t, form)

    def right(self, t):
        form = self.form()
        self.costs["cut"] += WORD + 1
        if form < self.one:
            return self.unobserved(t, form)
        self.costs["inspect"] += 1
        if not form and self.tiny(t[2]):
            return self.skip((t, form, None))
        return self.admit(t, form)


def by_minimum(floor, sub, tail, summary, costs):
    table, costs["prefix"] = compile_table(floor, sub, tail)
    costs.update(adapter=2 * U.local_op(2) + 1, table=2 * WORD,
                 possible=U.local_op(2) + WORD, bind=BIND)
    gate = Minimum(summary, table[2, 0])

    def first(k):
        costs["arguments"] += 2 * WORD
        costs["prefix_test"] += U.local_op(2) + 1
        if table[0, k]:
            return 0
        costs["prefix_test"] += U.local_op(2) + 1
        if table[1, k]:
            return 1
        costs["prefix_test"] += U.local_op(2) + 1
        return 2 if table[2, k] else 3

    gate.zero, gate.one, gate.two = first(1), first(2), first(3)
    costs["slots"] = 3 * (2 * WORD + WORD) + 2 * U.local_op(3)
    return Route("dispatch", costs, gate)


BUILDERS = {"shape": by_shape, "form": by_form}
BATCHES = dict(CASES, fresh_a=(440_000, DEFAULT, ALT), fresh_b=(460_000, DEFAULT, ALT))


EXTRA = {"reserve_a": (480_000, DEFAULT, ALT), "reserve_b": (500_000, DEFAULT, ALT)}


def paired(numbers, shape, bits, include_minimum=False):
    # Each new producer is built by its own batch decision before any draw.
    # Only the test controls use the fixed producer and the late adapter.
    builders = dict(BUILDERS, minimum=by_minimum) if include_minimum else BUILDERS
    routes = {k: decide(len(numbers), bits, shape, base_only=False, builder=builder)
              for k, builder in builders.items()}
    assert all(r.path == "dispatch" for r in routes.values())
    variants = dict(late=Late, shape=lambda _: routes["shape"].gate,
                    form=lambda _: routes["form"].gate)
    if include_minimum:
        variants["minimum"] = lambda _: routes["minimum"].gate
    setup, rows, fees = compare(numbers, shape, bits, variants=variants)
    bills = dict(fixed=setup, late=setup + BIND + ROW_SETUP)
    for name, route in routes.items():
        bills[name] = route.costs.total()
        key = "cut" if name == "minimum" else "target"
        assert fees[name][key] == fees["late"]["row"]
        assert fees[name]["grandchildren"] == fees["late"]["grandchildren"]
    return bills, rows, fees, routes


def cohort(first, shape, bits, count=SAMPLES, *, include_minimum=False):
    bills, rows, fees, routes = paired(range(first, first + count), shape, bits, include_minimum)
    base = rows["fixed"]
    print("first", first, "first_seed", SEED + first, "count", count, "shape", shape,
          "record", len(bits), sum(bits), "plain", base["plain"])
    shared = ("starts", "fallback", "build_extra", "search", "rewrite", "run", "free")
    print("common", *(f"{k}={base[k]}" for k in shared))
    for name, row in rows.items():
        assert all(row[k] == base[k] for k in shared)
        net = row["delta"] + bills[name]
        free = net + row["free"]
        extra = WORD * (fees[name]["target"] // (WORD + 1))
        print(name, "setup", bills[name], "fee", row["fee"], "reject", row["reject"],
              "total", row["plain"] + net, "net", net, "free_pairs", free,
              "extra_word", net + extra, "stress", free + PAIR * count)
        print("fees", *(f"{k}={v}" for k, v in sorted(fees[name].items())))
        if name in routes:
            print("setup", *(f"{k}={v}" for k, v in sorted(routes[name].costs.items())))
    sys.stdout.flush()


def replay_minimum():
    """Only for the supplemental comparison. Stop at the common builder boundary."""
    def intercept(gate):
        def finish(source, start):
            gate.inputs(source)
            return start

        gate.start_here = lambda source: finish(source, True)
        gate.skip = lambda source: finish(source, False)

    for label, (first, shape, bits) in BATCHES.items():
        fixed = decide(SAMPLES, bits, shape, base_only=False)
        new = decide(SAMPLES, bits, shape, base_only=False, builder=by_minimum)
        late, minimum = Late(fixed.gate), new.gate
        intercept(late)
        intercept(minimum)
        fee = starts = reject = 0
        for n in range(first, first + SAMPLES):
            chosen = late.run(n, bits, shape)
            assert chosen == minimum.run(n, bits, shape)
            assert late.receipt == minimum.receipt
            price = minimum.costs.total()
            assert late.costs.pop("row", 0) == minimum.costs.pop("cut", 0)
            assert late.costs == minimum.costs
            fee += price
            starts += chosen
            if not chosen:
                reject += price
        setup = new.costs.total()
        print(label, "starts", starts, "fee", fee, "reject", reject, "setup", setup,
              "saving_vs_late", fixed.costs.total() + BIND + ROW_SETUP - setup, flush=True)


def checks():
    from collections import Counter
    from batch import Full, QUARTER, build_dispatch, paired as shared_trial

    # Exercise the actual branches, including both orientations of action 2.
    small = ("add", 1, 1)
    parts = (1, small, ("mul", small, 1), ("mul", 1, small))
    builders = dict(BUILDERS, minimum=by_minimum)
    profiles = cases = 0
    for sub in (1, 3, 7, 15):
        for tail in (0, 1, 3, 7, 15):
            for floor in range(3, 2 * (1 + 2 * sub) + 2 + tail + 2):
                profiles += 1
                args = floor, sub, tail, (100, 50)
                original = build_dispatch(*args, Counter()).gate
                for builder in builders.values():
                    g = builder(*args, Counter()).gate
                    assert g.possible == original.possible
                    assert not hasattr(g, "actions") and not hasattr(g, "ll")
                    g.clean, g.rng, g.outer = True, Full(1), 0
                    g.start_here = lambda source: True
                    g.skip = lambda source: False
                    for form in range(3):
                        g.form = lambda f=form: f
                        for a in parts:
                            for b in parts:
                                g.costs = Counter()
                                act = original.actions[form, isinstance(a, tuple), isinstance(b, tuple)]
                                expected = act == 1 or (act == 2 and small not in (a, b))
                                assert g.finish_pair("add", a, b) == expected
                                assert bool(g.costs["grandchildren"]) == (act == 2)
                                cases += 1
    print("prefix profiles", profiles, "branches", cases, "matched")

    # Before Dispatch all four arms have the same route. Execute it once.
    for count, bits in [(n, ALT) for n in (1, 32, 64, 100, 113)] + [(128, QUARTER)]:
        fixed = decide(count, bits, DEFAULT, base_only=False)
        assert fixed.path != "dispatch"
        for builder in builders.values():
            r = decide(count, bits, DEFAULT, base_only=False, builder=builder)
            assert (r.path, r.costs, type(r.gate)) == (fixed.path, fixed.costs, type(fixed.gate))
        gates = {} if fixed.gate is None else {fixed.path: fixed.gate}
        rows = {name: Counter() for name in ("plain", *gates)}
        for n in range(120_000, 120_000 + count):
            shared_trial(n, bits, DEFAULT, None, gates, rows)
        delta = rows[fixed.path]["delta"] if gates else 0
        print("common", count, sum(bits), fixed.path, "plain", rows["plain"]["plain"],
              "setup", fixed.costs.total(), "net", delta + fixed.costs.total())

    for first in (120_000, 480_000):
        for count in (114, 128, 256, 512):
            bills, rows, _, _ = paired(range(first, first + count), DEFAULT, ALT, True)
            print("short", first, count, "plain", rows["fixed"]["plain"],
                  *(f"{k}={bills[k] + v['delta']}" for k, v in rows.items()))
    for number in (120000, 120072, 120074, 120001):
        bills, rows, _, _ = paired([number] * 256, DEFAULT, ALT, True)
        print("copies", number, 256, "starts", rows["fixed"]["starts"],
              *(f"{k}={bills[k] + v['delta']}" for k, v in rows.items()))
    numbers = range(340_000, 340_128)
    assert paired(numbers, DEFAULT, ALT, True)[:3] == paired(numbers[::-1], DEFAULT, ALT, True)[:3]
    print("reverse matched", len(numbers))


def prefixes():
    # Matched short runs across every default cohort, with a cold batch each time.
    for count in (128, 256):
        for first, shape, bits in (*BATCHES.values(), *EXTRA.values()):
            if shape != DEFAULT or bits != ALT:
                continue
            bills, rows, _, _ = paired(range(first, first + count), shape, bits, True)
            assert all(row["free"] == rows["late"]["free"] for row in rows.values())
            print("prefix", first, count, "plain", rows["fixed"]["plain"],
                  "free", rows["fixed"]["free"],
                  *(f"{k}={bills[k] + v['delta']}" for k, v in rows.items()), flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or BATCHES:
        print("batch", label)
        if label == "prefixes":
            prefixes()
        elif label == "checks":
            checks()
        elif label == "replay":
            replay_minimum()
        elif label in EXTRA:
            cohort(*EXTRA[label], include_minimum=True)
        else:
            cohort(*BATCHES[label])
