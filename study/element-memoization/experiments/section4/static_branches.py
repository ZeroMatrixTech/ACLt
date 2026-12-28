# SPDX-License-Identifier: Apache-2.0
"""Static T branches and a separate CPython operand audit. Keep assertions on."""

import dis
import sys
from collections import Counter
from contextlib import contextmanager
from functools import cache
from types import FunctionType, MethodType

from admission import plain
from batch import ALT, decide, recipe
from before import chain, fork, key
from check import Source
from consumption import signature
from cutoff import Both, EDGE, Edge, FRESH, SHAPES, Single, filtered, specialize
from discovery import U, WORD
from paired_branches import BIND_PAIR, ROOTS
from propagate import batches, growth
from tape import Stream, Suffix, emit
from targets import by_minimum


def program(depth, kind, watch, compact=False):
    """Compile only fixed grammar fragments. No input, seed or batch here."""
    assert 2 <= depth <= 5 and kind in (Edge, Single, Both)
    lines = ["def operation(g, depth):", "    r = g.rng"]
    exits = {}

    def put(indent, statement):
        lines.append("    " * indent + statement)

    def join(indent, s):
        put(indent, f"v{s} = v{s}, v{s+1}, v{s+2}")

    def ordinary(indent, frames, reason):
        # Left failure: draw each pending right in its original slot.
        # Right failure: both children already exist. Never carry a flag.
        for s, d, left in reversed(frames):
            if left and d and compact:
                put(indent, f"v{s+2} = g.raw.tree(r, {d})")
            elif left:
                child(indent, s + 2, d, None)
            if s:
                join(indent, s)
        put(indent, "return g.unobserved((v0, v1, v2), g.form())")
        exits[len(lines)] = reason

    def child(indent, s, d, frames):
        arm = indent
        if d:
            put(indent, "if r.randrange(4) == 0:")
            arm += 1
        if frames is None:
            put(arm, f"v{s} = g.raw.leaf(r)")
        elif kind is Both and len(frames) == 1:
            put(arm, f"v{s} = g.raw.leaf(r)")
            ordinary(arm, frames, "kind_exit")
        else:
            put(arm, f'if (v{s} := g.raw.leaf(r)) == "i":')
            ordinary(arm + 1, frames, "hit")
        if d:
            put(indent, "else:")
            binary(arm, s, d - 1, frames)
            join(arm, s)

    def binary(indent, s, d, frames):
        put(indent, f'v{s} = r.choice(("add", "mul"))')
        for left in (True, False):
            todo = None if frames is None else (*frames, (s, d, left))
            child(indent, s + (1 if left else 2), d, todo)

    if kind is not Edge:
        put(1, "if r.randrange(4) == 0:")
        put(2, "return g.skip((g.raw.leaf(r), 0, None))")
    binary(1, 0, depth - 1, () if watch else None)
    if not watch:
        ordinary(1, (), None)
    elif kind is Both:
        put(1, "return g.start_here(((v0, v1, v2), 0, None))")
    else:
        put(1, "return g.clean_pair(v0, v1, v2)")
    source = "\n".join(lines) + "\n"
    module = compile(source, "<static T>", "exec")
    fn = FunctionType(module.co_consts[0], {"__builtins__": {}})
    return fn, tuple(exits.items()), len(source)


def build(compact=False):
    # The single-form controls share a plain function.
    bank = {}
    for d in range(2, 6):
        for kind in (Edge, Single, Both):
            bank[d, kind] = program(d, kind, True, compact)
            if kind is not Both:
                bank[d, kind, False] = program(d, kind, False)
    return bank


# An independent observer, only active on the generated code. Record LOADs
# and STOREs individually even when CPython fuses two adjacent operations.
@cache
def decode(fn, exits):
    exits = dict(exits)
    events = {}
    for ins in dis.get_instructions(fn):
        op, arg = ins.opname, ins.argval
        if op == "RETURN_VALUE":
            events[ins.offset] = ("return", exits.get(ins.positions.lineno))
        elif op in ("COPY", "EXTENDED_ARG", "JUMP_FORWARD"):
            events[ins.offset] = (op, None)
        elif op == "LOAD_ATTR" and arg == "tree":
            events[ins.offset] = ("delegate", None)
        elif "FAST" in op:
            args = arg if isinstance(arg, tuple) else (arg,)
            slots = []
            for part, name in zip(op.replace("_BORROW", "").split("_FAST")[:-1], args, strict=True):
                if name.startswith("v"):
                    slots.append((part.strip("_"), int(name[1:])))
            if slots:
                events[ins.offset] = ("slots", slots)
    return events


@contextmanager
def audit(*programs):
    # CPython monitoring is test scaffolding. Generated functions have no
    # audit parameters, recording calls, counters or per-step dispatch loop.
    api = sys.monitoring
    tool = next(i for i in range(6) if api.get_tool(i) is None)
    codes = [fn.__code__ for fn, _, _ in programs]
    events = {id(fn.__code__): decode(fn, exits) for fn, exits, _ in programs}
    stream = []

    def step(code, offset):
        event = events[id(code)].get(offset)
        if event is not None:
            stream.append(event)

    api.use_tool_id(tool, "section4 static operand audit")
    try:
        api.register_callback(tool, api.events.INSTRUCTION, step)
        for code in codes:
            api.set_local_events(tool, code, api.events.INSTRUCTION)
        yield stream
    finally:
        for code in codes:
            api.set_local_events(tool, code, 0)
        api.register_callback(tool, api.events.INSTRUCTION, None)
        api.free_tool_id(tool)


def observe(stream):
    slots, c = [], Counter()
    for op, value in stream:
        if op == "slots":
            slots.extend(value)
        elif op == "delegate":
            slots.append(("call", None))
            c["calls"] += 1
        elif op == "return":
            if value:
                c[value] += 1
        else:
            c[op] += 1
    stream.clear()
    return slots, c


def match_slots(full, events):
    # A delegated right tree writes just its root. Only its children can use
    # higher slots before the root is stored again. Check all surviving events.
    p = 0
    for event in events:
        if event[0] == "call":
            tag, target = full[p]
            assert tag == "STORE" and target >= 2
            if full[p + 1] == ("STORE", target + 1):
                p = full.index(("STORE", target), p + 1)
        else:
            assert event == full[p]
            p += 1
    assert p == len(full)


class Inputs:
    """Stop the controls just before materialization. Check receipt and route."""
    def skip(self, source):
        self.inputs(source)
        return False

    def start_here(self, source):
        self.inputs(source)
        return True


def control(cls, gate):
    return type("Control", (Inputs, cls), {})(gate)


# Depth and kind read, two range checks, two-field lookup, bind receiver
# and function, publish and read back. Keep the existing per-item dispatch.
BIND = 2 * WORD + 2 + U.local_op(2) + 2 * U.local_op(2) + 2 * WORD


def checked_totals(c):
    assert c["direct"] == c["setup"] + c["fee"] + c["after"]
    assert 0 <= c["reject"] <= c["fee"]
    return c


def run(bank, numbers, shape, bits):
    count = len(numbers)
    route = decide(count, bits, shape, base_only=False, builder=by_minimum)
    pilot = filtered(count, shape, bits, chain)
    wide = filtered(count, shape, bits, fork)
    if route.path != "dispatch":
        from cutoff import run as controls
        path, base, net, _ = controls(numbers, shape, bits)
        assert path == route.path and not pilot.gate and not wide.gate
        # The original route still pays for the quote and may start work.
        n = net["split"]
        c = Counter(plain=base["plain"], starts=base["starts"], setup=route.costs.total(),
                    fee=base["fee"], reject=base["reject"], after=base["delta"] - base["fee"],
                    pair=n, folded=n, direct=n, copy=n, traffic=n,
                    guarded=net["guarded"], wide=net["wide"])
        return checked_totals(c)

    gate, depth = route.gate, shape[0]
    kind, extra = specialize(shape, gate)
    for plan in (pilot, wide):
        if plan.gate:
            assert type(plan.gate) is kind and key(plan.gate) == key(gate)
    assert 2 <= depth <= 5
    cls = Suffix if kind is Edge else Stream
    static = cls(gate)
    checked = bank[depth, kind]
    static.operation = MethodType(checked[0], static)
    ordinary = bank[depth, Edge if kind is Edge else Single, False]
    raw = control(cls, gate)
    raw.operation = MethodType(ordinary[0], raw)
    pair, fold = control(ROOTS[kind], gate), control(cls, gate)
    fold.code, build_cost = emit(depth, kind, True)
    fold.entry = len(fold.code) - 1
    bind = BIND_PAIR + (2 * WORD if kind is not Both else 0)
    common = route.costs.total() + EDGE + extra + bind
    c = Counter(setup=common + BIND, emit=build_cost.total())

    with audit(checked, ordinary) as log:
        for i in numbers:
            oracle = recipe(i, shape, Source(), None)
            base = plain(oracle[0], oracle[1], bits)
            c["plain"] += base[2]
            expected = pair.run(i, bits, shape)
            assert fold.run(i, bits, shape) == expected
            raw.run(i, bits, shape)
            before, u = observe(log)
            actual = static.run(i, bits, shape)
            after, v = observe(log)
            assert raw.receipt == pair.receipt == fold.receipt == static.receipt == oracle
            assert not u["COPY"] and not u["calls"]
            if v["calls"]:
                match_slots(before, after)
            else:
                assert before == after
            assert len(before) == 6 * sum(tag == "push" for tag, _ in fold.audit)
            c["slots"] += len(after) - v["calls"]
            c["calls"] += v["calls"]
            c["copies"] += v["COPY"]
            c["prefix"] += v["EXTENDED_ARG"] - u["EXTENDED_ARG"]
            c["jump"] += v["JUMP_FORWARD"] - u["JUMP_FORWARD"]
            d = static.costs
            d["test"] += v["COPY"]
            for name in ("hit", "kind_exit"):
                d[name] += v[name]
                c[name] += v[name]
            assert d == fold.costs and d["hit"] + d["kind_exit"] <= 1
            # Charge a transfer and a full write/read of the depth argument.
            d["handoff"] += (1 + 2 * WORD) * v["calls"]
            c["fee"] += d.total()
            c["old"] += pair.costs.total()
            if kind is not Edge:
                c["legacy"] += sum(pair.costs[k] for k in ("root", "kind_left", "kind_right"))
            if not expected:
                assert actual == base
                c["reject"] += d.total()
            else:
                root, b, out = actual
                assert not b.pending and signature(root) == signature(base[0])
                assert sum(out[0]) == base[1]["acc"]
                c["after"] += growth(b, out, base)
                c["starts"] += 1
    # Only the selected backend runs. No control is used to choose a route.
    delta = c["fee"] + c["after"]
    c["pair"] = common + c["old"] + c["after"]
    c["folded"] = common + c["emit"] + delta - (1 + 2 * WORD) * c["calls"]
    c["direct"] = c["setup"] + delta
    c["copy"] = c["direct"] + c["copies"]
    c["traffic"] = c["copy"] + c["prefix"] + c["jump"]
    c["guarded"] = pilot.costs.total() + (bind + BIND + delta if pilot.gate else 0)
    c["wide"] = wide.costs.total() + (bind + BIND + delta if wide.gate else 0)
    return checked_totals(c)


def cohort(bank, first, shape, bits, count, compact=False):
    c = run(bank, range(first, first + count), shape, bits)
    print("first", first, "count", count, "hits", sum(bits),
          *(f"{k}={c[k]}" for k in ("plain", "starts", "setup", "emit", "fee", "reject",
            "after", "slots", "copies", "prefix", "jump", "hit", "kind_exit", "legacy",
            "pair", "folded", "direct", "copy", "traffic", "guarded", "wide")),
          *([f'calls={c["calls"]}'] if compact else []), flush=True)


def samples(label):
    if label in ("new_single", "new_tall", "blind_single", "blind_tall"):
        j = int(label.endswith("tall"))
        base = 1_700_000 if label.startswith("new") else 1_800_000
        yield base + 20_000 * j, SHAPES[1 + 2 * j], ALT, 20_000
    elif label in ("holdout", "new"):
        for j, shape in enumerate(SHAPES[:4]):
            base = 1_500_000 if label == "holdout" else 1_600_000
            yield base + 5000 * j, shape, ALT, 5000
    else:
        yield from batches(label)


if __name__ == "__main__":
    if not __debug__ or not hasattr(sys, 'monitoring'):
        sys.exit('Run with assertions and sys.monitoring (tested on CPython 3.14)')
    compact = sys.argv[1:2] == ["--compact"]
    bank = build(compact)
    if compact:
        print("compact exits")
    for label in sys.argv[2 if compact else 1:] or FRESH:
        print("batch", label)
        for args in samples(label):
            cohort(bank, *args, compact=compact)
