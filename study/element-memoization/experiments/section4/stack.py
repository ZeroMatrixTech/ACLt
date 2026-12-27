# SPDX-License-Identifier: Apache-2.0
"""Postorder consumption on the closed route. The set remains the general control."""

import sys
from collections import Counter

from batch import ALT, DEFAULT, decide
from check import SAMPLES, SEED, materialize
from closing import CASES, Closed, Closing, paired as controls
from consumption import Handle, signature
from discovery import U, WORD
from producer import PAIR
from targets import by_minimum


class Pop(Closing):
    """Private, one-shot builder, left subtree first. Abort on any error."""

    def __init__(self):
        self._next_occ = 0
        self.common = Counter(counter_init=WORD)
        self.inputs = set()
        self.meta = Counter(inputs=WORD)
        # One permanent non-Handle at the bottom, including for a leaf root.
        self.stack = [None]
        self.costs = Counter(stack_init=WORD, bottom=WORD)

    def _node(self, op, val, args):
        node = Handle(self._next_occ, op, val, args)
        self._next_occ += 1
        self.common["counter"] += 2 * WORD + 1
        self.common["nodes"] += U.local_op(2 + (len(args) or 1))
        return node

    def _issue(self, op, val, args):
        node = self._node(op, val, args)
        self.stack.append(node)
        self.costs["push"] += WORD
        return node

    def _match(self, node):
        self.costs["type_test"] += 1
        if type(node) is not Handle:
            raise ValueError("invalid subtree type")
        self.costs["peek"] += WORD
        self.costs["identity"] += 1
        if self.stack[-1] is not node:
            raise ValueError("expected the current builder's top subtree")

    def _take(self, node):
        self._match(node)
        self.stack.pop()
        self.costs["pop"] += WORD

    def _binary(self, op, a, b):
        self._take(b)
        self._take(a)
        return self._issue(op, None, (a, b))

    def add(self, a, b):
        return self._binary("add", a, b)

    def mul(self, a, b):
        return self._binary("mul", a, b)

    def finish(self, root):
        self._take(root)
        self.costs["empty_test"] += WORD + 1
        if len(self.stack) != 1:
            raise ValueError("unconsumed subtree")
        return root


class Reduce(Pop):
    """The matching left slot is consumed by writing the parent into it."""

    def _binary(self, op, a, b):
        self._take(b)
        self._match(a)
        parent = self._node(op, None, (a, b))
        self.stack[-1] = parent
        self.costs["replace"] += WORD
        return parent


# Bind issue, binary reduction and final check once. No different gate or cut.
BIND_STACK = 2 * U.local_op(3)


class StackGate(Closed):
    def start_here(self, source):
        x = self.inputs(source)
        builder = self.builder()
        root = materialize(source, builder)
        return root, builder, builder.complete(root, self.summary, x, self.bits)


class Popping(StackGate):
    builder = Pop


class Reducing(StackGate):
    builder = Reduce


def receipt(b):
    # Test-only cost oracle independent of the actual push/pop instrumentation.
    n = b._next_occ
    reduced = n // 2 if type(b) is Reduce else 0
    return Counter(stack_init=WORD, bottom=WORD, push=(n - reduced) * WORD,
                   type_test=n, peek=n * WORD, identity=n, pop=(n - reduced) * WORD,
                   replace=reduced * WORD, empty_test=WORD + 1)


def paired(numbers, shape, bits, *, closed_gate=None, stack_audit=None):
    route = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
    assert route.path == "dispatch"
    gates = dict(pop=Popping(route.gate), reduce=Reducing(route.gate))
    stats = {k: Counter() for k in gates}
    charges = {k: Counter() for k in gates}

    def observe(number, gate, control, baseline):
        # Run the real producer and evaluator independently. Share only the
        # comparison against Plain after checking every common term.
        for name, g in gates.items():
            trial = g.run(number, bits, shape)
            if name == "reduce" and stack_audit is not None:
                stack_audit(number, g, trial, baseline)
            assert g.receipt == gate.receipt and g.costs == gate.costs
            if isinstance(control[1], dict):
                assert trial == control == baseline
                continue
            root, b, actual = trial
            tree, old, expected = control
            assert signature(root) == signature(tree)
            assert b.stack == [None] and b.costs == receipt(b)
            assert (b.common, b.meta, b.inputs, b.search) == (old.common, old.meta, old.inputs, old.search)
            assert actual == expected and getattr(b, "ref", None) == getattr(old, "ref", None)
            charges[name].update(b.costs)
            _, work, rw, plan, _ = actual
            total = (b.common.total() + b.costs.total() + b.meta.total() + b.search.total()
                     + work + rw + plan + g.costs.total())
            stats[name]["paid"] += total < baseline[2]
            stats[name]["started_delta"] += total - baseline[2]

    bills, rows = controls(numbers, shape, bits, observe=observe, closed_gate=closed_gate)
    c = rows["closed"]
    for name in gates:
        bills[name] = bills["closed"] + BIND_STACK
        row = rows[name] = c.copy()
        row["paid"] = stats[name]["paid"]
        row["guard"] = charges[name].total()
        row["build_extra"] = row["guard"] + row["binding"]
        row["delta"] = stats[name]["started_delta"] + row["reject"]
        assert row["delta"] == sum(row[k] for k in ("fee", "build_extra", "search", "rewrite", "run"))
        assert row["delta"] - c["delta"] == row["guard"] - c["guard"]
    return bills, rows, charges


SINGLE = (3, 2, True)
BATCHES = dict(CASES, next_mix_a=(660_000, DEFAULT, ALT), next_mix_b=(680_000, DEFAULT, ALT),
               single_a=(700_000, SINGLE, ALT), single_b=(720_000, SINGLE, ALT),
               single_deep=(740_000, (4, 2, True), ALT))


def cohort(first, shape, bits, count=SAMPLES):
    bills, rows, charges = paired(range(first, first + count), shape, bits)
    c = rows["closed"]
    print("first", first, "seed", SEED + first, "count", count, "shape", shape,
          "record", len(bits), sum(bits), "plain", c["plain"], "starts", c["starts"],
          "guard", c["guard"], "binding", c["binding"], "free", c["free"])
    for name, r in rows.items():
        net = r["delta"] + bills[name]
        free = net + r["free"]
        print(name, "setup", bills[name],
              *(f"{k}={r[k]}" for k in ("fee", "reject", "build_extra", "search", "fallback",
                                          "rewrite", "run", "reads", "paid")),
              "total", r["plain"] + net, "net", net, "free_pairs", free,
              "stress", free + PAIR * count, flush=True)
        if name in charges:
            costs = charges[name]
            changes = (costs["push"] + costs["pop"]) // WORD
            print("stack", name, "guard", r["guard"],
                  *(f"{k}={v}" for k, v in sorted(costs.items())),
                  "move", net + changes, "cursor", net + changes * (2 * WORD + 1), flush=True)


def short(first, count, shape=DEFAULT):
    bills, rows, _ = paired(range(first, first + count), shape, ALT)
    c = rows["closed"]
    print("prefix", first, count, "plain", c["plain"], "starts", c["starts"], "free", c["free"],
          *(f"{k}={v['delta'] + bills[k]}" for k, v in rows.items()), flush=True)


def rejected(kind, case):
    from construction import Plain

    b = kind()
    try:
        if case == "empty":
            b.finish(Handle(0, "const", 1, ()))
        if case == "bottom":
            b.finish(None)
        a = b.var("x")
        if case == "duplicate":
            b.add(a, a)
        elif case == "internal":
            t = b.mul(a, b.const(1))
            b.add(t, b.mul(t, b.const(2)))
        elif case == "foreign":
            b.add(kind().var("x"), b.const(1))
        elif case == "foreign_root":
            b.finish(kind().var("x"))
        elif case == "forged":
            b.finish(Handle(a.occ, a.op, a.val, a.args))
        elif case == "plain":
            b.finish(Plain().var("x"))
        elif case == "stale":
            b.add(a, b.const(1))
            b.finish(a)
        elif case == "twice":
            b.finish(a)
            b.finish(a)
        elif case == "orphan":
            b.complete(b.const(2), (100, 50), 3, ALT)
        elif case == "reversed":
            other = b.const(1)
            b.mul(other, a)
    except ValueError as exc:
        assert not hasattr(b, "search") and not hasattr(b, "ref")
        print(kind.__name__, case, b.common.total(), b.costs.total(), str(exc))
    else:
        raise AssertionError(case)


def shapes(ops):
    if not ops:
        yield "x"
    for size in range(ops):
        for left in shapes(size):
            for right in shapes(ops - size - 1):
                yield ("mul" if size & 1 else "add"), left, right


def check_source(source, bits):
    summary = len(bits), sum(bits)
    for kind in (Closing, Pop, Reduce):
        b = kind()
        root = materialize(source, b)
        actual = b.complete(root, summary, 3, bits)
        result = signature(root), b.common, b.meta, b.search, actual, getattr(b, "ref", None)
        if kind is Closing:
            expected = result
        else:
            assert result == expected and b.stack == [None] and b.costs == receipt(b)
    return actual


def checks():
    from check import mixed_body

    for kind in (Pop, Reduce):
        for case in ("empty", "bottom", "duplicate", "internal", "foreign", "foreign_root",
                     "forged", "plain", "stale", "twice", "orphan", "reversed"):
            rejected(kind, case)
    # A perfectly legal consumption order for a set need not be postorder.
    b = Closing()
    left, right = b.const(1), b.const(2)
    assert b.finish(b.mul(right, left)).args == (right, left)

    # Keep the original mixed producer and its occurrence numbers. It prepares
    # all four products first, then joins the first two beneath the stack top.
    b = Closing()
    root, left, right = mixed_body(b)
    values, work, rw, plan, reads = b.complete(root, (100, 100), 3, [True] * 100)
    assert (left.occ, right.occ, root.occ) == (30, 61, 66)
    assert (sum(values), work, rw, plan, reads) == (3003600, 2700, 34, 2, 200)
    print("mixed set", sum(values), work, rw, plan, reads, "search", b.search.total())
    for kind in (Pop, Reduce):
        trial = kind()
        try:
            mixed_body(trial)
        except ValueError:
            live = [n.occ for n in trial.stack[1:]]
            assert live == [6, 13, 20, 27] and not hasattr(trial, "search")
            print("mixed unsupported", kind.__name__, live, "build", trial.common.total(),
                  "guard", trial.costs.total(), "binding", trial.meta.total())
        else:
            raise AssertionError("out-of-order products")
    # Test-only re-emission in postorder. This is a different producer.
    def source(e):
        if not e.args:
            return e.val
        return e.op, source(e.args[0]), source(e.args[1])
    assert check_source((source(root), 0, None), [True] * 100) == (values, work, rw, plan, reads)

    count = 0
    for ops in range(6):
        for tree in shapes(ops):
            for form in range(3):
                tail = ("add", 2, "x") if form == 2 else None
                check_source((tree, form, tail), ALT)
                count += 1
    print("ordered shapes including all forms", count)
    for bits in ([], [False] * 100, [True] * 19, ALT):
        check_source((("add", "x", 1), 1, None), bits)
        check_source((("mul", "i", "x"), 1, None), bits)
    print("empty, miss, tie and alternating matched")

    for label in ("next_mix_a", "single_a", "single_deep", "deep", "middle", "full"):
        start, shape, bits = BATCHES[label]
        numbers = range(start, start + 128)
        assert paired(numbers, shape, bits) == paired(numbers[::-1], shape, bits)
        print("reverse matched", label)
    for shape in (DEFAULT, SINGLE):
        for count in (1, 32, 64, 100, 113):
            route = decide(count, ALT, shape, base_only=False, builder=by_minimum)
            assert route.path != "dispatch"
            print("unchanged", shape, count, route.path, route.costs.total())
        short(800_000 if shape == DEFAULT else 801_000, 114, shape)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or BATCHES:
        print("batch", label)
        if label == "checks":
            checks()
        elif label == "prefixes":
            for count in (128, 256):
                for first, shape, bits in BATCHES.values():
                    if shape == DEFAULT and bits == ALT:
                        short(first, count)
        elif label in ("holdout", "single_short", "new_short"):
            start = {"holdout": 640_000, "single_short": 760_000, "new_short": 780_000}[label]
            shape = SINGLE if label == "single_short" else DEFAULT
            for j in range(20):
                first = start + j * (128 + 256)
                short(first, 128, shape)
                short(first + 128, 256, shape)
        else:
            cohort(*BATCHES[label])
