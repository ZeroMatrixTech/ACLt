# SPDX-License-Identifier: Apache-2.0
"""Paired Plain, static, previous native and root-arm execution under each schedule."""

import sys
from collections import Counter
from pathlib import Path
from types import MethodType

import _count_source
import _tail_source
from batch import paired
from before import key
from construction import baseline_run
from discovery import E2, U
from native import bind
from native_compare import (BIND, BIND_PAIR, CONFIG, EDGE, Both, Source, Stream, WORD,
                            build, control, emit, growth, plain, recipe, signature, specialize)
from prep_streams import holdout, streams
from preparation import Preparation, fresh, snapshot
from root_compare import EXITS, One, attach, pattern
from root_code import Audit
from root_summary import UNIT, ledger


def outcome(plan):
    if plan.path == "dispatch":
        return plan.path, key(plan.gate)
    return plan.path, plan.gate and plan.gate.summary


def execute(bank, audit, b, old, selected):
    source = Source()
    numbers = range(b.first, b.first + b.count)
    shape, bits = b.shape, b.bits
    c = Counter()
    if selected.path != "dispatch":
        if selected.gate is None:
            for i in numbers:
                t, x, _ = recipe(i, shape, source, None)
                c["plain"] += plain(t, x, bits)[2]
        else:
            assert selected.path == "whole"
            rows = dict(whole=c, plain=Counter())
            for i in numbers:
                paired(i, bits, shape, None, {"whole": selected.gate}, rows)
            assert c["plain"] == rows["plain"]["plain"]
            c["after"] = c["static"] = c["early"] = c["delta"]
        return c

    kind, _ = specialize(shape, selected.gate)
    both = kind is Both
    static = control(Stream, old.gate)
    static.operation = MethodType(bank[shape[0], kind][0], static)
    fold = control(Stream, old.gate)
    fold.code, _ = emit(shape[0], kind, True)
    fold.entry = len(fold.code) - 1
    early = bind(control(One, old.gate), kind, _count_source, "early")
    actual = attach(One(selected.gate), kind, _tail_source)
    for i in numbers:
        oracle = recipe(i, shape, source, None)
        t, x, _ = oracle
        base = plain(t, x, bits)
        c["plain"] += base[2]
        early._trace = (0,) * 6
        expected = early.run(i, bits, shape)
        assert static.run(i, bits, shape) == fold.run(i, bits, shape) == expected
        result = actual.run(i, bits, shape)
        assert static.receipt == fold.receipt == actual.receipt == early.receipt == oracle
        assert expected == (not isinstance(result[1], dict))
        assert actual.costs == early.costs - Counter(kinds=early.costs["kinds"])
        _, _, _, checks, switch, _ = early._trace
        c["early"] += early.costs.total() + checks * (5 if both else 2) + switch
        assert static.costs == early.costs
        assert checks == fold.costs["test"] + fold.costs["kind_exit"]
        assert switch == fold.costs["hit"] + fold.costs["kind_exit"]
        c["static"] += fold.costs.total()
        c["other"] += actual.costs.total()
        if isinstance(t[0], tuple):
            _, left, right = t[0]
            a, z = pattern(left), pattern(right)
            _, fee, _, wide, change, calls = audit.prices(both, a, z)
            c["control"] += fee
            c["wide"] += wide
            c["replace"] += change + audit.tail_change(calls - 1)
            c["unit"] += UNIT[calls - 1]
        if expected:
            root, builder, out = result
            assert not builder.pending and root.occ == builder._next_occ - 1
            assert signature(root) == signature(base[0])
            assert builder.costs.total() == WORD + 8 * builder._next_occ + WORD + 1
            if out[0] is not None:
                values = [E2["eval_expr"](base[0], {"x": x, "i": k}, {}, U)[0]
                          if hit else k + 1 for k, hit in enumerate(bits)]
                assert out[0] == values and sum(values) == base[1]["acc"]
            else:
                assert baseline_run(root, x, bits) == base[1]
            c["starts"] += 1
            c["after"] += growth(builder, out, base)
        else:
            assert result == base
    c["static"] += c["after"]
    c["early"] += c["after"]
    return c


def charges(shape, old):
    if old.path != "dispatch":
        return 0, 0, 0
    kind, extra = specialize(shape, old.gate)
    static = EDGE + extra + BIND_PAIR + (0 if kind is Both else 2 * WORD) + BIND
    return static, static + CONFIG, static + CONFIG + EXITS


def compare(j, suite):
    prior = ledger()
    bank, audit = build(), Audit(Path(_tail_source.__file__).parent)
    # This is a replay optimization in the test only. Share downstream work
    # only under identical source numbers, ordered bits and complete plans.
    seen = {}
    print("stream batch first n depth hits path plain starts install after other control",
          "wide replace unit static early fresh exact last index")
    for label, inputs in suite(j):
        caches = {mode: Preparation(mode) for mode in ("exact", "last", "index")}
        for k, b in enumerate(inputs):
            ref = fresh(b.count, b.bits, b.shape)
            plans = {name: cache.prepare(b.count, b.bits, b.shape)
                     for name, cache in caches.items()}
            for plan in plans.values():
                assert outcome(plan) == outcome(ref)
            if k == 0 and label.startswith("fixed"):
                plans["exact"].costs["copy"] += snapshot(len(b.bits))
            if k + 1 == len(inputs):
                for name, cache in caches.items():
                    plans[name].costs.update(cache.close())
                if label.startswith("fixed"):
                    plans["exact"].costs["close"] += WORD
            s, e, install = charges(b.shape, ref)
            setup = ref.costs.total()
            c = Counter()
            for offset in range(0, b.count, 128):
                part = b._replace(first=b.first + offset, count=min(b.count-offset, 128))
                ident = (*part[:3], tuple(b.bits), outcome(ref))
                if ident not in seen:
                    seen[ident] = execute(bank, audit, part, ref, plans["last"])
                c.update(seen[ident])
            c["static"] += s + setup
            c["early"] += e + setup
            if label.startswith("old") or label == "grid":
                d = prior[b.first, b.count, sum(b.bits)]
                assert (c["static"], c["early"], c["replace"], c["wide"]) == (
                    d["direct"], d["split_early"], d["plain_tail"], d["near_fused"])
                assert (c["plain"], c["starts"], setup + install, c["after"],
                        c["other"], c["control"]) == tuple(
                    d[f] for f in ("plain", "starts", "setup", "after", "other", "shared"))
            print(label, k, b.first, b.count, b.shape[0], sum(b.bits), ref.path,
                  c["plain"], c["starts"], install,
                  *(c[x] for x in ("after", "other", "control", "wide",
                                   "replace", "unit", "static", "early")),
                  setup, *(p.costs.total() for p in plans.values()), flush=True)


if __name__ == "__main__":
    if (not __debug__ or len(sys.argv) < 2 or sys.argv[1] not in ("single", "tall")
            or sys.argv[2:] not in ([], ["--new"])):
        sys.exit("python3 -B prep_compare.py single|tall [--new]")
    compare(1 if sys.argv[1] == "single" else 3, holdout if sys.argv[2:] else streams)
