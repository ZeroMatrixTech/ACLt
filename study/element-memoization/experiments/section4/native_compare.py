# SPDX-License-Identifier: Apache-2.0
"""Paired source controls, real Plain and selected backend. Assertions required."""

import sys
from collections import Counter
from types import MethodType

import _count_source as counted
import _native_source as native

from native import bind, factory
from propagate import count_ops
from static_branches import (ALT, BIND, BIND_PAIR, EDGE, ROOTS, SHAPES, U, WORD,
                             Both, Edge, Source, Stream, Suffix, build, by_minimum,
                             control, decide, emit, growth, plain, recipe, samples,
                             signature, specialize)

# Publish/read the configuration and the pair of exits. The two grammar
# constants are shared by every caller. See NATIVE.md for the GCC audit.
CONFIG = 2 * (U.local_op(3) + U.local_op(2))
BRIDGE = 2 * (U.local_op(2) + U.local_op(4)) + 2


def run(bank, numbers, shape, bits, *, observe=None):
    route = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
    if route.path != "dispatch":
        from cutoff import run as controls
        _, base, net, _ = controls(numbers, shape, bits)
        n = net["split"]
        setup = route.costs.total()
        assert n == setup + base["delta"]
        return Counter(plain=base["plain"], starts=base["starts"], setup=setup,
                       other=base["fee"], reject=base["reject"], after=n - setup - base["fee"],
                       pair=n, folded=n, direct=n, early=n, late=n,
                       split_early=n, split_late=n, bridge=n)

    depth, gate = shape[0], route.gate
    kind, extra = specialize(shape, gate)
    cls = Suffix if kind is Edge else Stream
    pair = control(ROOTS[kind], gate)
    fold, static = control(cls, gate), control(cls, gate)
    fold.code, emission = emit(depth, kind, True)
    fold.entry = len(fold.code) - 1
    static.operation = MethodType(bank[depth, kind][0], static)
    common = route.costs.total() + EDGE + extra + BIND_PAIR + (0 if kind is Both else 2 * WORD)
    c = Counter(setup=common + BIND + CONFIG)
    make = factory(kind)
    raw, early, late = (bind(control(make, gate), kind, counted, mode)
                        for mode in ("plain", "early", "late"))
    actual = bind(make(gate), kind, native, "early")
    for i in numbers:
        oracle = recipe(i, shape, Source(), None)
        base = plain(oracle[0], oracle[1], bits)
        c["plain"] += base[2]
        expected = pair.run(i, bits, shape)
        assert fold.run(i, bits, shape) == static.run(i, bits, shape) == expected
        for g in (raw, early, late):
            g._trace = (0,) * 6
            answer = g.run(i, bits, shape)
            assert answer == (False if g is raw and g._trace[0] else expected)
        result = actual.run(i, bits, shape)
        if observe is not None:
            observe(i, expected, actual, result, early._trace)
        for g in (pair, fold, static, raw, early, late, actual):
            assert g.receipt == oracle
        assert static.costs == actual.costs == early.costs == late.costs
        ops, joins, leaves, checks, switch, children = early._trace
        assert (ops, joins, leaves) == raw._trace[:3] == late._trace[:3]
        assert not any(raw._trace[3:]) and not children
        assert ops == count_ops(oracle[0][0])
        assert joins == max(0, ops - 1) and leaves == ops + bool(ops)
        d = fold.costs
        assert switch == d["hit"] + d["kind_exit"] <= 1
        assert checks == d["test"] + d["kind_exit"] <= leaves
        assert d == actual.costs + Counter(test=d["test"], hit=d["hit"], kind_exit=d["kind_exit"])
        other, exit_late, types = late._trace[3:]
        if kind is Both:
            assert checks <= other <= leaves and exit_late <= 1
            assert bool(types) == bool(ops and not exit_late)
            assert types <= 2
        else:
            assert early._trace == late._trace
        c["ops"] += ops
        c["roots"] += bool(ops)
        c["leaves"] += leaves
        c["checks"] += checks
        c["switch"] += switch
        c["extra"] += 3 * checks if kind is Both else 0
        c["later"] += other
        c["exit_late"] += exit_late
        c["first"] += types > 0
        c["second"] += types == 2
        c["wrapper"] += 14 if ops and kind is Both else 0
        c["other"] += actual.costs.total()
        c["old"] += pair.costs.total()
        c["fixed"] += d.total()
        if expected:
            root, b, out = result
            assert not b.pending and signature(root) == signature(base[0])
            assert sum(out[0]) == base[1]["acc"]
            c["after"] += growth(b, out, base)
            c["starts"] += 1
        else:
            assert result == base
            c["reject"] += actual.costs.total() + checks * (4 if kind is Both else 1) + switch
    c["pair"] = common + c["old"] + c["after"]
    c["folded"] = common + emission.total() + c["fixed"] + c["after"]
    c["direct"] = common + BIND + c["fixed"] + c["after"]
    total = c["setup"] + c["other"] + c["after"]
    c["early"] = total + c["checks"] + c["switch"] + c["extra"]
    c["late"] = (total + c["later"] + c["exit_late"] + c["wrapper"]
                 + 9 * c["first"] + 7 * c["second"])
    c["split_early"] = c["early"] + c["checks"]
    c["split_late"] = c["late"] + c["later"]
    c["bridge"] = c["split_early"] + BRIDGE * c["roots"]
    return c


def cohort(bank, first, shape, bits, count):
    c = run(bank, range(first, first + count), shape, bits)
    print("first", first, "count", count, "hits", sum(bits),
          *(f"{k}={c[k]}" for k in ("plain", "starts", "setup", "ops", "roots", "leaves",
            "checks", "switch", "extra", "later", "exit_late", "wrapper", "first",
            "second", "other", "reject", "after", "pair", "folded", "direct", "early",
            "late", "split_early", "split_late", "bridge")), flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    bank = build()
    for label in sys.argv[1:] or ("single", "tall"):
        print("batch", label)
        if label == "extra":
            for j in (1, 3):
                cohort(bank, 1_890_000 + j * 10_000, SHAPES[j], ALT, 20_000)
        else:
            for args in samples(label):
                cohort(bank, *args)
