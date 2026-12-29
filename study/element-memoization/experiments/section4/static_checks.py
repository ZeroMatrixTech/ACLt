# SPDX-License-Identifier: Apache-2.0
"""Static layout, first rejection, operand sharing and order checks."""

import sys
from types import MethodType
from unittest.mock import patch

from before import DEEP, FULL, SINGLE, TALL
from static_branches import (ALT, SHAPES, Both, Edge, Single, Stream, Suffix, audit,
                             build, by_minimum, cohort, control, decide, emit,
                             match_slots, observe, run, specialize)


class Draw:
    """Full tree except for one optional early leaf. Always draw form two."""
    def __init__(self, _):
        self.leaf = self.kind = 0

    def randrange(self, n):
        if n == 4:
            self.kind += 1
            return int(self.kind != self.cut)
        assert n in (3, 13)
        return 2 if n == 3 else 0

    def choice(self, choices):
        if choices == ("add", "mul"):
            return "mul"
        self.leaf += 1
        return "i" if self.pos in (self.leaf, "all") else 1

    def randint(self, a, b):
        return 1


def forced(bank, shape):
    depth, outer, single = shape
    gate = decide(128, ALT, shape, base_only=False, builder=by_minimum).gate
    kind, _ = specialize(shape, gate)
    cls = Stream if single else Suffix
    fold, checked, raw = (control(cls, gate) for _ in range(3))
    fold.code, _ = emit(depth, kind, True)
    fold.entry = len(fold.code) - 1
    a, b = bank[depth, kind], bank[depth, Single if single else Edge, False]
    checked.operation, raw.operation = MethodType(a[0], checked), MethodType(b[0], raw)
    leaves = 1 << depth
    total = leaves + (0 if single else 1 << outer)

    def verify(cut, pos):
        Draw.cut, Draw.pos = cut, pos
        expected = fold.run(0, ALT, shape)
        raw.run(0, ALT, shape)
        original, _ = observe(stream)
        assert checked.run(0, ALT, shape) == expected
        slots, c = observe(stream)
        assert checked.receipt == raw.receipt == fold.receipt
        match_slots(original, slots)
        assert c["COPY"] == fold.costs["test"]
        assert c["hit"] == fold.costs["hit"] and c["kind_exit"] == fold.costs["kind_exit"]
        if not cut:
            assert len(original) == 6 * (leaves - 1)
            assert c["COPY"] == min(leaves, 1 if pos == "all" else pos)
            assert expected == (pos == total + 1)
        if cut == 2 and kind is Both:
            assert c["kind_exit"] and not c["COPY"]

    with patch("random.Random", Draw), audit(a, b) as stream:
        for pos in (*range(1, total + 2), "all"):
            verify(None, pos)
        for cut in range(1, leaves):
            for pos in (1, total + 1, "all"):
                verify(cut, pos)
    print("shape", shape, "leaves", total, "cuts", leaves - 1)


def check_uninstalled():
    fields = ("setup", "fee", "reject", "after", "starts", "direct")
    for first, count, shape, bits, path, expected in (
        (1_380_000, 512, SHAPES[0], [False] * 100, "plain-entry", (573, 0, 0, 0, 0, 573)),
        (972_000, 64, DEEP, ALT, "whole", (558, 1181, 1056, -1740, 6, -1)),
    ):
        route = decide(count, bits, shape, base_only=False, builder=by_minimum)
        assert route.path == path
        row = run({}, range(first, first + count), shape, bits)
        assert all(k in row for k in fields)
        assert tuple(row[k] for k in fields) == expected


def check(compact):
    bank = build(compact)
    print("compact", compact, "functions", len(bank),
          "source_bytes", sum(n for _, _, n in bank.values()),
          "code_bytes", sum(len(f.__code__.co_code) for f, _, _ in bank.values()))
    for d in range(2, 6):
        functions = [bank[d, k][0].__code__ for k in (Edge, Single, Both)]
        print("depth", d, "code_bytes", *(len(f.co_code) for f in functions),
              "frame_slots", *(f.co_nlocals for f in functions))
    for j, shape in enumerate(SHAPES):
        forced(bank, shape)
        numbers = range(1_850_000 + j * 256, 1_850_128 + j * 256)
        c = run(bank, numbers, shape, ALT)
        assert c == run(bank, numbers[::-1], shape, sorted(ALT))
        assert bool(c["calls"]) == compact
    for shape, bits, first in ((DEEP, ALT, 972_000), (SINGLE, FULL, 1_002_000),
                               (TALL, ALT, 1_006_000)):
        cohort(bank, first, shape, bits, 64 if first == 972_000 else 1024, compact)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    check_uninstalled()
    for mode in (False, True):
        check(mode)
