# SPDX-License-Identifier: Apache-2.0
"""Paired continuations for the bounded T generator. Run with assertions."""

import random
import sys
from collections import Counter

from admission import plain
from batch import ALT, decide, recipe
from before import chain, fork, key
from check import SEED, Source
from consumption import signature
from cutoff import Both, EDGE, Edge, FRESH, SHAPES, Single, filtered, specialize
from discovery import U, WORD
from paired_branches import BIND_PAIR, ROOTS, Mixed
from propagate import batches, growth
from targets import by_minimum


def emit(depth, kind, fold):
    """Emit backwards. Even = ordinary. Odd = watching. Next pair is pc - 2."""
    assert 2 <= depth <= 5  # finite experimental domain
    code = []
    cost = Counter(init=WORD, mode=WORD + 2, depth=WORD + 2)
    both = kind is Both

    def put(raw, watch, end=None):
        # One opcode each, one absolute operand each for an early leaf.
        # Read cursor, test layout, compute odd address if needed, store
        # records, advance and publish cursor, return to emitter.
        n = 1 if end is None else 2
        cost["emit"] += WORD + 1 + 2 * (n - 1) + 2 * U.local_op(n) + 1 + WORD + 1
        code.append((raw, end))
        target = None if end is None else end + (watch != "require")
        if fold and watch == "probe":
            # An extra ordinary target. Read and store it even when unused.
            cost["target"] += 2 * WORD
            code.append(("select", target, end))
        else:
            code.append((watch, target))

    def child(d, required):
        # Two arguments and return address written/read, call, depth test,
        # return. With children save the continuation across both emissions.
        cost["walk"] += 2 * U.local_op(3) + 3
        if not d:
            put("leaf", "adjacent" if fold else "check")
            return
        cost["save"] += WORD + 1 + 2 * WORD + 1 + 1
        end = len(code) - 2
        put("join", "join")
        child(d - 1, False)
        child(d - 1, False)
        put("node", "require" if required else "probe", end)

    # Root join consumes its three fields in place. The mixed root draw
    # remains in Root.run, including its original leaf and U handling.
    cost["root"] += 2 + 2 * WORD + 1
    put("ordinary", "start" if both else "clean")
    child(depth - 1, both)
    child(depth - 1, both)
    if kind is Edge:
        put("op", "op")
    else:
        put("root", "single")
    cost["bind"] += 2 * U.local_op(2) + 2
    return code, cost


def execute(g, pc, trace):
    """One operand stack. trace only audits the source operations, never selects."""
    r, c, stack = g.rng, g.costs, []
    while True:
        assert 0 <= pc < len(g.code)
        ins = g.code[pc]
        op = ins[0]
        if op in ("ordinary", "start", "clean"):
            assert len(stack) == 3
            b, a, p = stack.pop(), stack.pop(), stack.pop()
            trace.append(("finish", 0))
            if op == "clean":
                return g.clean_pair(p, a, b)
            if op == "start":
                return g.start_here(((p, a, b), 0, None))
            return g.unobserved((p, a, b), g.form())
        if op == "join":
            b, a, p = stack.pop(), stack.pop(), stack.pop()
            stack.append((p, a, b))
            trace.append(("join", len(stack)))
            pc -= 2
            continue
        if op in ("root", "single"):
            if r.randrange(4) == 0:
                trace.append(("root_leaf", 0))
                return g.skip((g.raw.leaf(r), 0, None))
        elif op in ("node", "require", "probe", "select"):
            if r.randrange(4) == 0:
                v = g.raw.leaf(r)
                stack.append(v)
                trace.append(("short", len(stack)))
                if op == "select":
                    c["test"] += 1
                    if v == "i":
                        c["hit"] += 1
                        pc = ins[2]
                    else:
                        pc = ins[1]
                    continue
                pc = ins[1]
                if op == "require":
                    # Absolute ordinary destination was set at emission.
                    c["kind_exit"] += 1
                elif op == "probe":
                    c["test"] += 1
                    if v == "i":
                        c["hit"] += 1
                        c["move"] += 1
                        pc -= 1
                continue
        elif op in ("leaf", "check", "adjacent"):
            v = g.raw.leaf(r)
            stack.append(v)
            trace.append(("leaf", len(stack)))
            if op == "adjacent":
                c["test"] += 1
                if v == "i":
                    c["hit"] += 1
                    pc -= 3
                else:
                    pc -= 2
                continue
            pc -= 2
            if op == "check":
                c["test"] += 1
                if v == "i":
                    c["hit"] += 1
                    c["move"] += 1
                    pc -= 1
            continue
        else:
            assert op == "op"
        stack.append(r.choice(("add", "mul")))
        trace.append(("push", len(stack)))
        pc -= 2


class Program:
    def operation(self, depth):
        return execute(self, self.entry, self.audit)

    def run(self, number, bits, shape):
        self.audit = []
        return super().run(number, bits, shape)


class Stream(Program, Single):
    def run(self, number, bits, shape):
        depth, self.outer, self.single = shape
        self.rng = random.Random(SEED + number)
        self.bits = bits
        self.audit = []
        self.costs = Counter(dispatch=1)
        return self.operation(depth)


class Suffix(Program, Mixed):
    pass


def source_cost(events, totals):
    # Gross traffic on both lanes, including stack writes, reads and clears.
    # No extra value is pushed on an exit. One opcode, step and branch per
    # instruction, plus the early-leaf operand where actually consumed.
    totals["fetch"] += (WORD + 2) * len(events)
    totals["peak"] = max(totals["peak"], max((n for _, n in events), default=0))
    for op, _ in events:
        if op == "short":
            totals["fetch"] += WORD
        if op in ("join", "finish"):
            totals["stack"] += 6 * WORD
        if op not in ("finish", "root_leaf"):
            totals["stack"] += WORD


def run(numbers, shape, bits, fold):
    count = len(numbers)
    route = decide(count, bits, shape, base_only=False, builder=by_minimum)
    pilot = filtered(count, shape, bits, chain)
    wide = filtered(count, shape, bits, fork)
    if route.path != "dispatch":
        from cutoff import run as controls
        _, base, net, _ = controls(numbers, shape, bits)
        assert not pilot.gate and not wide.gate
        return Counter(plain=base["plain"], pair=net["split"], tape=net["split"],
                       strict=net["split"], combined=net["guarded"], wide=net["wide"])
    kind, extra = specialize(shape, route.gate)
    for plan in (pilot, wide):
        if plan.gate is not None:
            assert type(plan.gate) is kind and key(plan.gate) == key(route.gate)
    old = ROOTS[kind](route.gate)
    factory = Suffix if kind is Edge else Stream
    g, raw = factory(route.gate), factory(route.gate)
    code, build = emit(shape[0], kind, fold)
    g.code = raw.code = code
    raw.entry, g.entry = len(code) - 2, len(code) - 1
    pair_bind = BIND_PAIR + (2 * WORD if kind is not Both else 0)
    install = build.total() + pair_bind
    c = Counter(setup=route.costs.total() + EDGE + extra + install,
                emit=build.total(), slots=len(code))
    for i in numbers:
        oracle = recipe(i, shape, Source(), None)
        base = plain(oracle[0], oracle[1], bits)
        c["plain"] += base[2]
        ref = old.run(i, bits, shape)
        ordinary = raw.run(i, bits, shape)
        trial = g.run(i, bits, shape)
        assert old.receipt == raw.receipt == g.receipt == oracle
        assert raw.audit == g.audit
        if raw.audit:
            assert ordinary == base
        source_cost(g.audit, c)
        d = g.costs
        assert d["hit"] + d["kind_exit"] <= 1 and d["move"] == (0 if fold else d["hit"])
        c["pair_fee"] += old.costs.total()
        c["fee"] += d.total()
        for field in ("hit", "test", "move", "kind_exit"):
            c[field] += d[field]
        if kind is not Edge:
            assert not (d["child"] or d["switch"] or d["tag"])
            c["legacy"] += old.costs["root"] + old.costs["kind_left"] + old.costs["kind_right"]
        if isinstance(ref[1], dict):
            assert trial == ref == base
            c["reject"] += d.total()
        else:
            root, b, out = trial
            assert not b.pending and signature(ref[0]) == signature(root) == signature(base[0])
            assert (b.common, b.costs, b.meta, b.inputs, b.search) == (
                ref[1].common, ref[1].costs, ref[1].meta, ref[1].inputs, ref[1].search)
            assert ref[2] == out and sum(out[0]) == base[1]["acc"]
            c["after"] += growth(b, out, base)
            c["starts"] += 1
    delta = c["fee"] + c["after"]
    c["pair"] = c["setup"] - build.total() + c["pair_fee"] + c["after"]
    c["tape"] = c["setup"] + delta
    c["strict"] = c["tape"] + c["legacy"]
    c["combined"] = pilot.costs.total() + (delta + install if pilot.gate else 0)
    c["wide"] = wide.costs.total() + (delta + install if wide.gate else 0)
    return c


def cohort(first, shape, bits, count, *, fold):
    c = run(range(first, first + count), shape, bits, fold)
    print("first", first, "count", count, "hits", sum(bits),
          *(f"{k}={c[k]}" for k in ("plain", "starts", "setup", "emit", "slots", "peak",
            "stack", "fetch", "test", "hit", "kind_exit", "move", "fee", "reject", "after",
            "pair", "tape", "strict", "combined", "wide")), flush=True)


def checks():
    from unittest.mock import patch
    from before import DEEP, FULL, SINGLE, TALL

    class Draw:
        def __init__(self, _):
            self.node = self.leaf = 0

        def randrange(self, n):
            if n == 4:
                self.node += 1
                return 0 if self.node == cut else 1
            assert n in (3, 13)
            return 0 if n == 13 else 2

        def choice(self, options):
            if options == ("add", "mul"):
                return "add"
            self.leaf += 1
            return "i" if pos in (self.leaf, "all") else 1

        def randint(self, a, b):
            return 1

    def one():
        oracle = recipe(0, shape, Source(), None)
        base = plain(oracle[0], oracle[1], ALT)
        ref, result = old.run(0, ALT, shape), g.run(0, ALT, shape)
        assert old.receipt == g.receipt == oracle
        c = g.costs.copy()
        source_cost(g.audit, c)
        if isinstance(ref[1], dict):
            assert result == ref == base
        else:
            assert ref[2] == result[2] and not result[1].pending
            assert signature(result[0]) == signature(base[0])
            c["starts"] = 1
        return c

    # Hit each leaf in T and U, then force a leaf at every possible T
    # nonterminal. In both tests later draws must still produce the same T/U.
    for shape in SHAPES[:4]:
        depth, outer, single = shape
        leaves = 1 << depth
        total = leaves + (0 if single else 1 << outer)
        gate = decide(128, ALT, shape, base_only=False, builder=by_minimum).gate
        kind, _ = specialize(shape, gate)
        old = ROOTS[kind](gate)
        for fold in (False, True):
            g = (Stream if single else Suffix)(gate)
            g.code, _ = emit(depth, kind, fold)
            g.entry = len(g.code) - 1
            with patch("random.Random", Draw):
                cut = None
                for pos in ("none", *range(1, total + 1), "all"):
                    c = one()
                    index = 1 if pos == "all" else total + 1 if pos == "none" else pos
                    assert c["starts"] == (index > total)
                    assert c["test"] == min(leaves, index)
                    assert c["hit"] == (index <= leaves)
                    assert c["peak"] == 2 * depth + 1
                    assert c["stack"] == (leaves - 1) * 9 * WORD
                for cut in range(1, leaves):
                    for pos in ("none", 1, "all"):
                        c = one()
                        if cut == 1:
                            assert not (c["hit"] or c["test"] or c["kind_exit"])
                        if shape == SINGLE and cut == 2:
                            assert c["kind_exit"] == 1 and not c["test"]
            print("fold", fold, shape, "leaves", total, "cuts", leaves - 1)
    for j, shape in enumerate(SHAPES):
        numbers = range(1_640_000 + j * 256, 1_640_128 + j * 256)
        a, b = [run(numbers, shape, ALT, f) for f in (False, True)]
        assert a["tape"] - b["tape"] == a["hit"] - (b["emit"] - a["emit"])
        for field in ("after", "test", "hit", "kind_exit", "stack", "fetch", "starts"):
            assert a[field] == b[field]
        assert b == run(numbers[::-1], shape, sorted(ALT), True)
        print("reverse and clustered", shape)
    for shape, bits, first in ((DEEP, ALT, 972_000), (SINGLE, FULL, 1_002_000),
                               (TALL, ALT, 1_006_000)):
        cohort(first, shape, bits, 64 if first == 972_000 else 1024, fold=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    fold = sys.argv[1:2] == ["--fold"]
    if fold:
        print("folded destinations")
    for label in sys.argv[2 if fold else 1:] or FRESH:
        print("batch", label)
        if label == "checks":
            checks()
        elif label in ("new_single", "new_tall"):
            j = int(label == "new_tall")
            cohort(1_700_000 + 20_000 * j, SHAPES[1 + 2 * j], ALT, 20_000, fold=fold)
        elif label in ("holdout", "new"):
            for j, shape in enumerate(SHAPES[:4]):
                start = 1_500_000 if label == "holdout" else 1_600_000
                cohort(start + 5000 * j, shape, ALT, 5000, fold=fold)
        else:
            for args in batches(label):
                cohort(*args, fold=fold)
