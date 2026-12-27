# SPDX-License-Identifier: Apache-2.0
"""Differential checks for mutable records, invalidation and live execution."""

import sys
from itertools import product

import _tail_source
from batch import ALT
from check import Source
from cutoff import SHAPES, specialize
from native import One
from preparation import Preparation, Saved, fresh, snapshot
from prep_compare import charges, outcome
from prep_held import Installed, VOLATILE
from prep_streams import Batch, holdout, streams
from static_branches import WORD, build
from root_arms import attach

MODES = ("exact", "last", "index")


def check_records():
    # Same object mutated at the very last bit. Neither a stale pointer
    # nor a stale entry count may short-circuit the comparison.
    for mode in MODES:
        cache = Preparation(mode)
        bits = list(ALT)

        def step(expected):
            p = cache.prepare(128, bits, SHAPES[1])
            assert outcome(p) == outcome(fresh(128, bits, SHAPES[1]))
            assert bool(p.costs["restore"]) == expected
            return p

        initial = step(False)
        assert not initial.costs["restore"]
        if mode == "exact":
            assert initial.costs["copy"] == snapshot(len(bits))
            assert cache.record is not bits and cache.record == tuple(bits)
        # Mutating a returned live miss must not change its frozen copy.
        initial.gate.one = 99
        hit = step(True)
        assert isinstance(hit.gate, Saved)
        bits[-1] = True
        changed = step(False)
        bits[-1] = False
        back = step(mode == "index")
        bits.reverse()
        rotated = step(mode != "exact")
        if mode == "exact":
            assert changed.costs["equal"] > rotated.costs["equal"]
            assert changed.costs["invalidate"] and back.costs["build"]
        if mode == "index":
            assert initial.costs["allocate"] and not changed.costs["allocate"]
        assert cache.close()["close"] > 0
        assert cache.saved is cache.domain is cache.record is None
        step(False)
        cache.close()
        print(mode, "mutated alias, last bit, reversal and reset passed")


def boundaries():
    # Include every hit count at the two original budget transitions.
    for mode in MODES:
        cache = Preparation(mode)
        calls = 0
        paths = set()
        for h, shape, n in product(range(101), SHAPES[1:4:2], (58, 59, 113, 114, 128)):
            bits = [True] * h + [False] * (100-h)
            for record in (bits, bits[::-1]):
                r = cache.prepare(n, record, shape)
                assert outcome(r) == outcome(fresh(n, record, shape))
                paths.add(r.path)
                calls += 1
        assert paths == {"plain-small", "plain-price", "plain-entry", "whole", "dispatch"}
        for n, shape, record in ((128, (3, 2, True), tuple(ALT)),
                                 (128, (3, 2, True), tuple(ALT[:-1])),
                                 (128, (3, 1, True), tuple(ALT[:-1])),
                                 (128, (3, 1, False), tuple(ALT[:-1]))):
            r = cache.prepare(n, record, shape)
            assert not r.costs["restore"] and outcome(r) == outcome(fresh(n, record, shape))
        cache.close()
        print(mode, "budget and count checks", calls, "paths", *sorted(paths))


def payload():
    # Identical hit count; all positions change. Compare every value on
    # launched tasks and every Plain result on the other tasks.
    fixed = tuple(ALT)
    shape = SHAPES[1]
    columns = []
    for mode in ("fresh", *MODES):
        cache = None if mode == "fresh" else Preparation(mode)
        prepare = cache.prepare if cache else fresh
        records = []
        for j, bits in enumerate((fixed, fixed, fixed[::-1], fixed)):
            route = prepare(128, bits, shape)
            if j == 1 and mode == "exact":
                assert route.costs["restore"] and not route.costs["scan"]
            if j == 2 and mode in ("last", "index"):
                assert route.costs["scan"] and route.costs["restore"]
            kind = specialize(shape, route.gate)[0]
            generator = attach(One(route.gate), kind, _tail_source)
            assert isinstance(generator.raw, Source)
            values = []
            for number in range(2_400_000, 2_400_128):
                result = generator.run(number, bits, shape)
                if isinstance(result[1], dict):
                    values.append((False, result))
                else:
                    _, b, out = result
                    assert not b.pending and out[0] is not None
                    values.append((True, out))
            records.append(values)
        if cache:
            cache.close()
        assert records[0] == records[1] == records[3]
        assert any(a[0] and a[1][0] != b[1][0]
                   for a, b in zip(records[0], records[2], strict=True))
        columns.append(records)
    assert all(c == columns[0] for c in columns)
    print("reversed live record", sum(a[0] for a in records[0]), "starts out of 128")


def installed():
    stream = Installed()
    fixed = tuple(ALT)
    previous = None
    for j, n, bits, reuse in (
        (1, 128, fixed, False), (1, 128, fixed, True),
        (1, 256, fixed, True), (3, 256, fixed, False),
        (3, 256, fixed[::-1], True), (3, 256, list(fixed), True),
        (3, 256, ALT[:-1]+[True], False), (3, 64, fixed, False),
        (1, 128, fixed, False), (1, 58, fixed, False), (1, 128, fixed, False),
    ):
        b = Batch(2_400_000, n, SHAPES[j], bits)
        route = fresh(n, bits, b.shape)
        path, g, c = stream.begin(b)
        assert path == route.path
        if path != "dispatch":
            assert not stream.g and not stream.alias and not stream.owner
            previous = None
            continue
        assert (g is previous) == reuse and bool(c["install"]) != reuse
        assert (path, (g.summary, g.possible, g.zero, g.one, g.two)) == outcome(route)
        g.run(b.first, bits, b.shape)
        stream.finish(c)
        assert set(vars(g)).isdisjoint(VOLATILE)
        previous = g
    stream.close()
    assert not stream.owner and not stream.alias and not stream.g
    assert "operation" not in vars(previous)
    print("installed aliases, size, shape, count, fallback and final release passed")


def paired_installations():
    # Independently check the static comparator's binding fees for every
    # declared batch, including setup paid by the final batch on close.
    bank = build()
    pairs = 0
    for j in (1, 3):
        for suite in (streams, holdout):
            for _, inputs in suite(j):
                native, static = Installed(), Installed(bank)
                for k, b in enumerate(inputs):
                    path, g, c = native.begin(b)
                    other, h, d = static.begin(b)
                    assert path == other
                    extra = 0
                    if path == "dispatch":
                        short, _, full = charges(b.shape, fresh(b.count, b.bits, b.shape))
                        assert (c["install"], d["install"]) in ((0, 0), (full, short))
                        extra = 2 * WORD - (full - short if c["install"] else 0)
                        a = g.run(b.first, b.bits, b.shape)
                        z = h.run(b.first, b.bits, b.shape)
                        assert g.receipt == h.receipt
                        if isinstance(a[1], dict):
                            assert a == z
                        else:
                            assert not a[1].pending and not z[1].pending and a[2] == z[2]
                        native.finish(c)
                        static.finish(d)
                    if k == len(inputs)-1:
                        c.update(native.close())
                        d.update(static.close())
                    assert d.total() == c.total() + extra
                    pairs += 1
    print("static and native installation costs paired", pairs)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    check_records()
    boundaries()
    payload()
    installed()
    paired_installations()
