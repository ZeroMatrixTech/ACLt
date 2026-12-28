# SPDX-License-Identifier: Apache-2.0
"""Path, ownership, failure cleanup and order checks for native T."""

import sys
from types import SimpleNamespace
from unittest.mock import patch

from before import DEEP, FULL, SINGLE, TALL
from native_compare import (ALT, SHAPES, Both, bind, build, by_minimum, cohort,
                            control, counted, decide, emit, factory, native, run,
                            specialize, Stream, Suffix)
from static_checks import Draw


class Indexed(Draw):
    def randrange(self, n):
        if n == 2:
            return 1
        if n == 6:
            return 1 if self.choice(None) == "i" else 4
        return super().randrange(n)


def forced(shape):
    depth, outer, single = shape
    gate = decide(128, ALT, shape, base_only=False, builder=by_minimum).gate
    kind, _ = specialize(shape, gate)
    fold = control(Stream if single else Suffix, gate)
    fold.code, _ = emit(depth, kind, True)
    fold.entry = len(fold.code) - 1
    streams = [bind(control(factory(kind), gate), kind, mod, mode)
               for mod in (counted, native) for mode in ("early", "late", "plain")]
    leaves = 1 << depth
    total = leaves + (0 if single else 1 << outer)

    def verify(cut, pos):
        Indexed.cut, Indexed.pos = cut, pos
        expected = fold.run(0, ALT, shape)
        for j, g in enumerate(streams):
            g._trace = (0,) * 6
            answer = g.run(0, ALT, shape)
            assert g.receipt == fold.receipt
            assert answer == (False if j % 3 == 2 and cut != 1 else expected)
        early, late, raw = (g._trace for g in streams[:3])
        assert early[:3] == late[:3] == raw[:3] and not any(raw[3:])
        if not cut:
            assert early[:3] == (leaves - 1, leaves - 2, leaves)
            assert early[3] == late[3] == min(leaves, 1 if pos == "all" else pos)
            assert expected == (pos == total + 1)
        if cut == 2 and kind is Both:
            assert early[3:5] == (1, 1) and not expected
            if pos == total + 1:
                assert late[4:] == (0, 1)

    with patch("random.Random", Indexed):
        for pos in (*range(1, total + 2), "all"):
            verify(None, pos)
        for cut in range(1, leaves):
            for pos in (1, total + 1, "all"):
                verify(cut, pos)
    print("shape", shape, "leaves", total, "cuts", leaves - 1)


def cleanup(module, exits=2):
    # Non-immortal sentinels. Interrupt every draw in a full depth-five T,
    # including after a child has transferred ownership into a tuple.
    class Interrupted(Exception):
        pass

    class Draws:
        def randrange(self, n):
            self.calls += 1
            if self.calls == self.stop:
                raise Interrupted
            return int(n == 4)

    def end(*args):
        return None

    g = SimpleNamespace(rng=Draws())
    values = tuple(object() for _ in range(8))
    g._native = values[:6], values[6:], (end,) * exits

    def refs():
        return [sys.getrefcount(v) for v in values]

    original = refs()
    entries = (module.raw, module.single, module.both)
    if exits == 2:
        entries += (module.late,)
    for entry in entries:
        for depth in (1, 6):
            try:
                entry(g, depth)
            except ValueError:
                pass
            else:
                raise AssertionError("depth")
        g.rng.calls = g.rng.stop = 0
        entry(g, 5)
        calls = g.rng.calls
        assert calls == 93 and refs() == original
        for stop in range(1, calls + 1):
            g.rng.calls, g.rng.stop = 0, stop
            try:
                entry(g, 5)
            except Interrupted:
                pass
            else:
                raise AssertionError(stop)
            assert refs() == original
    print(module.__name__, "interrupted draws per entry", calls, "entries", len(entries))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for mod in (native, counted):
        cleanup(mod)
    bank = build()
    for j, shape in enumerate(SHAPES):
        forced(shape)
        numbers = range(1_950_000 + j * 256, 1_950_128 + j * 256)
        assert run(bank, numbers, shape, ALT) == run(bank, numbers[::-1], shape, sorted(ALT))
    for shape, bits, first in ((DEEP, ALT, 972_000), (SINGLE, FULL, 1_002_000),
                               (TALL, ALT, 1_006_000)):
        cohort(bank, first, shape, bits, 64 if first == 972_000 else 1024)
