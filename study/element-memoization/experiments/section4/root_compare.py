# SPDX-License-Identifier: Apache-2.0
"""Root-only comparison. Retain the previous batch, gate, controls and backend."""

import sys
from collections import Counter
from pathlib import Path

import _count_flat
import _count_fused
import _count_root
import _fused_source
import _root_source
from native import One, bind
from native_compare import (ALT, SHAPES, U, Both, build, by_minimum, control, decide,
                            run as old_run, samples, signature, specialize)
from root_arms import attach
from root_code import Audit

EXITS = 2 * (U.local_op(4) - U.local_op(2))


def pattern(t):
    if not isinstance(t, tuple):
        return "1" if t == "i" else "0"
    return pattern(t[1]) + pattern(t[2])


def run(bank, audit, numbers, shape, bits):
    assert shape[2]
    plan = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
    c = Counter()
    if plan.path != "dispatch":
        prev = old_run(bank, numbers, shape, bits)
        c.update(setup=prev["setup"], flat=prev["early"], root=prev["early"], fused=prev["early"])
    else:
        gate = plan.gate
        kind, _ = specialize(shape, gate)
        both = kind is Both
        flat = bind(control(One, gate), kind, _count_flat, "early")
        raw = attach(control(One, gate), None, _count_root)
        split = attach(control(One, gate), kind, _count_root)
        flags = attach(control(One, gate), kind, _count_fused)
        release = attach(control(One, gate), kind, _root_source)
        selected = attach(One(gate), kind, _fused_source)

        def observe(i, expected, original, old, trace):
            for g in (raw, split, flags, release, flat):
                g._trace = (0,) * 6
                assert g.run(i, bits, shape) == (False if g is raw else expected)
                assert g.receipt == original.receipt
            result = selected.run(i, bits, shape)
            assert selected.receipt == original.receipt
            assert flat._trace == trace and flat.costs == original.costs
            assert raw._trace[:3] == trace[:3] and not any(raw._trace[3:])
            assert split._trace == flags._trace and split._trace[:3] == trace[:3]
            assert selected.costs == split.costs == flags.costs == release.costs
            assert selected.costs == original.costs - Counter(kinds=original.costs["kinds"])
            if expected:
                root, b, out = result
                assert not b.pending and signature(root) == signature(old[0])
                assert (b.common, b.costs, b.meta, b.search, out) == (
                    old[1].common, old[1].costs, old[1].meta, old[1].search, old[2])
            else:
                assert result == old
            c["other"] += selected.costs.total()
            if trace[0]:
                t = original.receipt[0][0]
                a, b = pattern(t[1]), pattern(t[2])
                checks, switches, kinds = split._trace[3:]
                assert switches + kinds <= 1
                direct = int(len(a) == 1) + int(len(b) == 1)
                assert len(a + b) == trace[2]
                plain, combined, wide, long, change, calls = audit.prices(both, a, b)
                c.update(tests=checks, hits_i=switches, kind_exit=kinds, calls=calls,
                         control=plain, shared=combined, near=wide, near_fused=long,
                         replace=change, near_replace=trace[2] - 2 * direct - 1)
                c["side" + str(2 - direct)] += change
                c["count" + str(2 - direct)] += 1
                if not expected:
                    c["reject"] += combined
            if not expected:
                c["reject"] += selected.costs.total()

        prev = old_run(bank, numbers, shape, bits, observe=observe)
        # Without the root split, the combined loop has one extra jump
        # on either completion or rejection, and one branch per checked leaf.
        c["flat"] = prev["early"] - prev["switch"] + prev["roots"]
        setup = prev["setup"] + EXITS
        base = setup + c["other"] + prev["after"]
        c.update(setup=setup, root=base + c["control"], fused=base + c["shared"])
        assert prev["roots"] == c["count0"] + c["count1"] + c["count2"]
    for field in ("plain", "starts", "after", "pair", "folded", "direct", "split_early", "split_late"):
        c[field] = prev[field]
    c["root_all"] = c["root"] + c["replace"]
    c["fused_all"] = c["fused"] + c["replace"]
    c["wide"] = c["fused_all"] + c["near_fused"] + c["near_replace"]
    return c


def cases(label):
    if label in ("extra", "next", "reserve"):
        first = {"extra": 1_900_000, "next": 2_000_000, "reserve": 2_100_000}[label]
        for offset, j in enumerate((1, 3)):
            yield first + offset * 20000, SHAPES[j], ALT, 20000
    else:
        for args in samples(label):
            if args[1][2]:
                yield args


def cohort(bank, audit, first, shape, bits, count):
    c = run(bank, audit, range(first, first + count), shape, bits)
    print("first", first, "count", count, "hits", sum(bits),
          *(f"{k}={c[k]}" for k in ("plain", "starts", "setup", "other", "after", "reject",
            "tests", "hits_i", "kind_exit", "control", "shared", "calls", "near", "near_fused",
            "count0", "count1", "count2", "side0", "side1", "side2", "replace", "near_replace",
            "pair", "folded", "direct", "split_early", "split_late", "flat", "root", "fused",
            "root_all", "fused_all", "wide")), flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    bank = build()
    audit = Audit(Path(_root_source.__file__).parent)
    for label in sys.argv[1:] or ("single", "tall"):
        print("batch", label)
        for args in cases(label):
            cohort(bank, audit, *args)
