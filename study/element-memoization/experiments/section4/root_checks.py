# SPDX-License-Identifier: Apache-2.0
"""Exercise both root arms, every index, terminal signals, and ownership."""

from itertools import product
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import _count_flat
import _count_fused
import _count_root
import _count_tail
import _flat_source
import _fused_source
import _root_source
import _tail_source
from native_checks import Indexed, cleanup
from root_summary import UNIT
from root_compare import (ALT, Audit, Both, One, SHAPES, attach, build, by_minimum,
                          control, decide, run, specialize)
from static_branches import Stream, emit

MODULES = (_root_source, _fused_source, _tail_source, _count_root, _count_fused, _count_tail)


class Draw:
    def randrange(self, n):
        width, value = next(self.draws)
        assert n == width
        return value


def children():
    for k in range(6):
        yield k, [(4, 0), (6, k)], k == 1
    for op, a, b in product(range(2), range(6), range(6)):
        yield (op, a, b), [(4, 1), (2, op), (6, a), (6, b)], 1 in (a, b)


def observation(a, b, both):
    # Independent depth-two oracle. A direct leaf that already rules out
    # the shape cannot incur a binding check, even when it happens to be i.
    checked = 0
    for side, child in enumerate((a, b)):
        if isinstance(child, tuple):
            leaves = child[1:]
        elif both or (side and not isinstance(a, tuple)):
            return checked, 0, 1
        else:
            leaves = (child,)
        for k in leaves:
            checked += 1
            if k == 1:
                return checked, 1, 0
    return checked, 0, 0


def exhaustive():
    # Keep both numeric indices and ordered arguments visible at every exit.
    ends = tuple(lambda g, *values, k=k: (k, values) for k in range(4))
    rng = Draw()
    g = SimpleNamespace(rng=rng, _native=(tuple(range(6)), (0, 1), ends))
    cases = 0
    for (a, x, i), (b, y, j) in product(children(), repeat=2):
        left, right = isinstance(a, tuple), isinstance(b, tuple)
        both = int(left and right and not (i or j))
        single = both
        if left != right and not (i or j):
            single = 2 if left else 3
        for mod in MODULES:
            for fn, expected in ((mod.raw, 0), (mod.both, both), (mod.single, single)):
                rng.draws = iter([(2, 1)] + x + y)
                assert fn(g, 2) == (expected, (1, a, b))
                assert next(rng.draws, None) is None
                if mod.__name__.startswith("_count_"):
                    checks = (0, 0, 0) if fn is mod.raw else observation(a, b, fn is mod.both)
                    assert g._trace[3:] == checks
        cases += 1
    print("depth 2 ordered child pairs", cases, "modules", len(MODULES))


def forced(shape):
    depth = shape[0]
    gate = decide(128, ALT, shape, base_only=False, builder=by_minimum).gate
    kind, _ = specialize(shape, gate)
    fold = control(Stream, gate)
    fold.code, _ = emit(depth, kind, True)
    fold.entry = len(fold.code) - 1
    paths = [attach(control(One, gate), kind, m) for m in MODULES]
    leaves = 1 << depth
    with patch("random.Random", Indexed):
        for cut in range(1, leaves + 1):
            Indexed.cut = cut
            for pos in (*range(1, leaves + 2), "all"):
                Indexed.pos = pos
                expected = fold.run(0, ALT, shape)
                for g in paths:
                    g._trace = (0,) * 6
                    assert g.run(0, ALT, shape) == expected and g.receipt == fold.receipt
                trace = paths[-1]._trace
                assert paths[3]._trace == paths[4]._trace == trace
                if kind is Both and cut == 2:
                    assert trace[3:] == (0, 0, 1)
    print("depth", depth, kind.__name__, "cuts and full", leaves, "positions", leaves + 2)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    exhaustive()
    for module in MODULES:
        cleanup(module, exits=4)
    for module in (_flat_source, _count_flat):
        cleanup(module)
    for shape in (SHAPES[1], SHAPES[3], (5, 2, True)):
        forced(shape)
    bank, audit = build(), Audit(Path(_root_source.__file__).parent)
    assert tuple(audit.unit_moves()) == UNIT
    print("tail generation instruction difference by operation children", *UNIT)
    assert [audit.tail_change(n) for n in range(3)] == [4, -5, -14]
    for j in (1, 3):
        numbers = range(2_060_000 + j * 256, 2_060_128 + j * 256)
        c = run(bank, audit, numbers, SHAPES[j], ALT)
        assert c == run(bank, audit, numbers[::-1], SHAPES[j], sorted(ALT))
        print("order matched", j, len(numbers), c["fused_all"])
