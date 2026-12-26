# SPDX-License-Identifier: Apache-2.0
"""Batch admission followed by checked postorder reduction. Run with assertions."""

import sys
from collections import Counter

from batch import ALT, DEFAULT, THIRTY, decide
from before import DEEP, FULL, INSTALL, SINGLE, TALL, before, chain, compare, fork, key
from check import SAMPLES, SEED
from closing import Closed
from consumption import signature
from discovery import WORD
from producer import PAIR
from stack import BIND_STACK, Reduce, Reducing, receipt
from targets import by_minimum


class Moving(Reduce):
    """Bill moves at the actual list operations. A left-slot overwrite never pushes."""

    def _issue(self, op, val, args):
        node = super()._issue(op, val, args)
        self.costs["up"] += 1
        return node

    def _take(self, node):
        super()._take(node)
        self.costs["down"] += 1


class MovingGate(Reducing):
    builder = Moving


def adjust(fixed, rate, c):
    # For every binary join, two saved deletion steps pay for a push and
    # a pop. Still pay for the bottom, one extra leaf push and the final pop.
    c["adjust"] += 1
    return fixed + (WORD + 2), rate


def moved_chain(shape, suffix, c):
    return adjust(*chain(shape, suffix, c), c)


def moved_fork(shape, suffix, c):
    return adjust(*fork(shape, suffix, c), c)


# Fixed experiment arms, not selected from outcomes.
PROBES = {"spine": (chain, moved_chain, False), "tail": (chain, moved_chain, True),
          "fork": (fork, moved_fork, False)}


def select(count, bits, shape, name, *, revised, postorder):
    """A trusted producer declaration, never an inference from the task sample."""
    old, new, suffix = PROBES[name]
    if postorder:
        plan = before(count, bits, shape, probe=new if revised else old, suffix=suffix,
                      factory=MovingGate, install=INSTALL + BIND_STACK)
    else:
        # Keep the set and its original quote. Never retry a consumption error.
        plan = before(count, bits, shape, probe=old, suffix=suffix)
    plan.costs["order"] += WORD + 1
    return plan


def run(numbers, shape, bits, *, observe=None):
    count = len(numbers)
    plans = {}
    control = decide(count, bits, shape, base_only=False, builder=by_minimum)
    gate = None
    for name in PROBES:
        for revised in (False, True):
            p = select(count, bits, shape, name, revised=revised, postorder=True)
            plans[name + ("_new" if revised else "_old")] = p
            if p.gate is not None:
                assert control.path == "dispatch"
                assert type(p.gate) is MovingGate and key(p.gate) == key(control.gate)
                gate = p.gate

    # Instrumentation only. One fresh execution of the selected MovingGate for
    # equal schedules. Rejected batches use the Plain control and no stack.
    c = Counter()

    def audit(number, reference, ordinary, baseline):
        # The reference is the independently executed unmodified Reduce.
        if observe is not None:
            observe(number, reference, ordinary, baseline)
        if not isinstance(ordinary[1], dict):
            costs = ordinary[1].costs
            c["reference_moves"] += (costs["push"] + costs["pop"]) // WORD
        if gate is None:
            return
        trial = gate.run(number, bits, shape)
        assert gate.receipt == reference.receipt and gate.costs == reference.costs
        fee = gate.costs.total()
        c["fee"] += fee
        if isinstance(ordinary[1], dict):
            assert trial == ordinary == baseline
            c["reject"] += fee
            c["delta"] += fee
            return
        tree, old, expected = ordinary
        root, b, actual = trial
        assert type(b) is Moving and b.stack == [None] and signature(root) == signature(tree)
        assert (b.common, b.meta, b.inputs, b.search) == (old.common, old.meta, old.inputs, old.search)
        assert actual == expected and getattr(b, "ref", None) == getattr(old, "ref", None)
        moves = b.costs["up"] + b.costs["down"]
        assert b.costs["up"] * WORD == old.costs["push"]
        assert b.costs["down"] * WORD == old.costs["pop"]
        assert b.costs == old.costs + Counter(up=b.costs["up"], down=b.costs["down"])
        assert b.costs.total() == receipt(old).total() + moves
        _, work, rw, plan, _ = actual
        total = b.common.total() + b.meta.total() + b.costs.total() + b.search.total() + rw + plan + work
        c["starts"] += 1
        c["up"] += b.costs["up"]
        c["down"] += b.costs["down"]
        c["guard"] += b.costs.total()
        c["binding"] += b.meta.total()
        c["search"] += b.search.total()
        c["fallback"] += bool(b.search["fallback"])
        c["rewrite"] += rw + plan
        c["run"] += work - baseline[1]["W_run"]
        c["delta"] += total + fee - baseline[2]

    prior, path, base, net = compare(numbers, shape, bits, extra=True, stack_audit=audit)
    moves = c["reference_moves"]
    if path == "dispatch":
        # Reconcile the aggregate against the independent set ledger.
        assert net["reduce"] + moves == net["closed"] + BIND_STACK + 4 * base["starts"]
    net["moving"] = net["reduce"] + moves
    if gate is not None:
        assert c["starts"] == base["starts"] and c["up"] + c["down"] == moves
        assert c["delta"] == sum(c[k] for k in ("fee", "guard", "binding", "search", "rewrite", "run"))
        assert c["delta"] + control.costs.total() + INSTALL + BIND_STACK == net["moving"]
    for name, old in prior.items():
        fixed = plans[name + "_old"]
        revised = plans[name + "_new"]
        assert old.path == fixed.path and (not revised.gate or fixed.gate)
        assert fixed.costs.total() == old.costs.total() + WORD + 1 + (BIND_STACK if old.gate else 0)
    for k, p in plans.items():
        net[k] = p.costs.total() + (c["delta"] if p.gate else 0)
    return plans, base, net, c


def cohort(first, shape, bits, count=SAMPLES):
    plans, base, net, c = run(range(first, first + count), shape, bits)
    print("first", first, "seed", SEED + first, "count", count, "shape", *shape,
          "hits", sum(bits), "plain", base["plain"], "starts", base["starts"],
          "free", base["free"], *(f"{k}={v}" for k, v in net.items()))
    print("execution", *(f"{k}={c[k]}" for k in ("reference_moves", "starts", "fee", "reject",
          "guard", "up", "down", "binding", "search", "fallback", "rewrite", "run", "delta")))
    for name, p in plans.items():
        enabled = p.gate is not None
        free = net[name] + (base["free"] if enabled else 0)
        print(name, p.path, "setup", p.costs.total(), "total", base["plain"] + net[name],
              "container", net[name] - (c["reference_moves"] if enabled else 0),
              "cursor", net[name] + (2 * WORD * c["reference_moves"] if enabled else 0),
              "free_pairs", free, "stress", free + (PAIR * count if enabled else 0),
              "missed", 0 if enabled else max(0, -net["moving"]), flush=True)


FRESH = dict(mix=(1_100_000, DEFAULT, ALT), single=(1_120_000, SINGLE, ALT),
             deep=(1_140_000, DEEP, ALT), tall=(1_160_000, TALL, ALT),
             sparse=(1_180_000, DEFAULT, THIRTY), single_full=(1_120_000, SINGLE, FULL),
             full=(1_100_000, DEFAULT, FULL))


SHAPES = (DEFAULT, SINGLE, DEEP, TALL, (2, 1, False), (5, 4, False))


def grid():
    for j, shape in enumerate(SHAPES):
        for hits in (0, 20, 25, 30, 35, 40, 45, 50, 60, 75, 100):
            bits = ALT if hits == 50 else [True] * hits + [False] * (100 - hits)
            cohort(1_200_000 + j * 1000, shape, bits, 512)


def short():
    for j, shape in enumerate((DEFAULT, SINGLE, DEEP, TALL)):
        for count in (1, 32, 64, 100, 113, 114, 128, 256, 512):
            cohort(1_210_000 + j * 1000, shape, ALT, count)
        for k in range(10):
            first = 1_220_000 + j * 4000 + k * (128 + 256)
            cohort(first, shape, ALT, 128)
            cohort(first + 128, shape, ALT, 256)


def boundaries():
    # Exhaust only decision changes, selected before seeing a single task.
    for j, shape in enumerate(SHAPES):
        for hits in range(101):
            bits = ALT if hits == 50 else [True] * hits + [False] * (100 - hits)
            changed = [name for name in PROBES
                       if select(512, bits, shape, name, revised=False, postorder=True).path
                       != select(512, bits, shape, name, revised=True, postorder=True).path]
            if changed:
                print("changed", *changed)
                cohort(1_200_000 + j * 1000, shape, bits, 512)


def counterexamples():
    # Re-execute old failures, including the lost Whole opportunity.
    cohort(972_000, DEEP, ALT, 64)
    cohort(1_006_000, TALL, ALT, 1024)
    cohort(1_004_000, DEEP, [True] * 30 + [False] * 70, 1024)
    cohort(1_002_000, SINGLE, FULL, 1024)


def checks():
    from unittest.mock import patch
    from admission import plain
    from check import materialize, mixed_body
    from closing import Closing
    from stack import rejected, shapes

    for case in ("empty", "bottom", "duplicate", "internal", "foreign", "foreign_root",
                 "forged", "plain", "stale", "twice", "orphan", "reversed"):
        rejected(Moving, case)

    def verify(source, bits):
        summary = len(bits), sum(bits)
        old, b = Closing(), Moving()
        tree, root = materialize(source, old), materialize(source, b)
        actual = b.complete(root, summary, 3, bits)
        assert old.complete(tree, summary, 3, bits) == actual
        assert signature(tree) == signature(root) and b.stack == [None] and not old.pending
        assert root.occ == b._next_occ - 1
        if source[1]:
            repeated = root if source[1] == 1 else root.args[0]
            a, z = repeated.args
            assert a is not z and a.occ != z.occ
        assert b.costs["up"] == b.costs["down"] == b._next_occ // 2 + 1
        assert b.costs.total() == old.costs.total() + 4
        assert (b.common, b.meta, b.search) == (old.common, old.meta, old.search)
        return b, actual

    n = 0
    for ops in range(6):
        for tree in shapes(ops):
            for form in range(3):
                verify((tree, form, ("add", 2, "x") if form == 2 else None), ALT)
                n += 1
    print("ordered", n)

    # Reach both outcomes of the ordinary scorer, bypassing task admission.
    pair = (("add", "x", 1), 1, None)
    v = ("mul", ("add", "i", 1), ("mul", "i", "i"))
    for label, src, bits, adopted in (("leaf", ("x", 0, None), ALT, False),
                                      ("miss", pair, [False] * 100, False),
                                      ("tie", pair, [True] * 19, True),
                                      ("variant", (("add", v, v), 1, None), FULL, True)):
        b, (values, work, rw, plan, reads) = verify(src, bits)
        _, base, total, _ = plain(src, 3, bits)
        assert b.search["fallback"] == 6 and (values is not None) == adopted
        if adopted:
            assert sum(values) == base["acc"]
        else:
            assert work == base["W_run"] and rw == plan == reads == 0
        prep = b.common.total() + b.costs.total() + b.meta.total() + b.search.total()
        delta = prep + work + rw + plan - total
        print(label, "guard", b.costs.total(), "moves", b.costs["up"] + b.costs["down"],
              "binding", b.meta.total(), "search", b.search.total(), "transfer", b.search["fallback"],
              "rw", rw, "plan", plan, "run", work - base["W_run"], "delta", delta)

    b = Closing()
    root, left, right = mixed_body(b)
    values, *bill = b.complete(root, (100, 100), 3, FULL)
    assert (left.occ, right.occ, root.occ) == (30, 61, 66)
    assert sum(values) == 3003600 and bill == [2700, 34, 2, 200]
    print("mixed set", sum(values), *bill)
    trial = Moving()
    try:
        mixed_body(trial)
    except ValueError:
        live = [node.occ for node in trial.stack[1:]]
        assert live == [6, 13, 20, 27] and not hasattr(trial, "search")
        print("mixed aborted", live, trial.common.total(), trial.meta.total(), sorted(trial.costs.items()))
    else:
        raise AssertionError("out of order")

    with patch("random.Random", side_effect=AssertionError):
        for shape in SHAPES:
            for name, (probe, moved, suffix) in PROBES.items():
                fixed, rate = probe(shape, suffix, Counter())
                assert moved(shape, suffix, Counter()) == (fixed + 4, rate)
                for hits in range(101):
                    bits = [True] * hits + [False] * (100 - hits)
                    old = before(512, bits, shape, suffix=suffix, probe=probe)
                    safe = select(512, bits, shape, name, revised=True, postorder=False)
                    assert old.path == safe.path and safe.costs == old.costs + Counter(order=3)
                    if old.gate:
                        assert type(safe.gate) is Closed and key(safe.gate) == key(old.gate)
                    else:
                        assert safe.gate is None
                    p = select(512, bits, shape, name, revised=True, postorder=True)
                    assert p.costs["adjust"] == 1 and p.costs["order"] == 3
                    assert bool(p.gate) == (bool(old.gate) and hits * rate > fixed + 4)
    print("no draws, declared and unknown order matched", len(SHAPES) * len(PROBES) * 101)

    class Forced:
        def __init__(self, seed):
            pass

        def randrange(self, n):
            assert n in (3, 4, 13)
            return 0 if n == 13 else 2

        def choice(self, choices):
            return "add" if choices == ("add", "mul") else choices[leaf]

        def randint(self, a, b):
            return 1

    with patch("random.Random", Forced):
        for leaf in (4, 1):
            plans, base, net, _ = run(range(128), DEFAULT, ALT)
            assert all(p.gate for p in plans.values())
            assert (net["spine_new"] < 0) == (leaf == 4)
            print("full trees", "literal" if leaf == 4 else "i", "starts", base["starts"], "net", net)

    for shape in SHAPES[:4]:
        numbers = range(1_240_000, 1_240_128)
        expected = run(numbers, shape, ALT)[1:]
        assert run(numbers[::-1], shape, ALT)[1:] == run(numbers, shape, sorted(ALT))[1:] == expected
        print("reversed and clustered matched", shape)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or FRESH:
        print("batch", label)
        if label == "checks":
            checks()
        elif label == "boundaries":
            boundaries()
        elif label == "counter":
            counterexamples()
        elif label == "grid":
            grid()
        elif label == "short":
            short()
        else:
            cohort(*FRESH[label])
