# SPDX-License-Identifier: Apache-2.0
"""Cold scalar and two-at-a-time position allocation for the original E2 path."""

from collections import Counter

from adjacent import LinkedConsecutive, generate
from check import SEED, SAMPLES, mixed_body, sample
from construction import Plain, baseline_run, identity
from discovery import E2, Expr, U, WORD
from representation import evaluate
from templates import align, search


class Reserve(Plain):
    """Unchanged scalar frontend. The counter is private until finish()."""

    def __init__(self):
        super().__init__()
        self.spare = None
        self.extra = Counter(init=WORD)

    def _new(self, op, val=None, args=()):
        pos = self.spare
        self.extra["read_test"] += WORD + 1
        if pos is None:
            pos = self._next_occ
            second = pos + 1
            self._next_occ = second + 1
            self.common["counter"] += 2 * WORD + 2
            self.spare = second
        else:
            self.spare = None
        self.extra["write"] += WORD
        self.common["nodes"] += U.local_op(2 + (len(args) or 1))
        return Expr(pos, op, val, args)

    def finish(self, root):
        pos = self.spare
        self.extra["tail"] += WORD + 1
        if pos is not None:
            self._next_occ = pos
            self.spare = None
            self.extra["tail"] += 2 * WORD
        return root


class Pairs(Plain):
    """Record arbitrary construction order. Pair adjacent instructions, never trees."""

    def __init__(self):
        super().__init__()
        self.code = []
        self.extra = Counter(init=WORD)

    def _new(self, op, val=None, args=()):
        # The producer sees only opaque references to earlier instructions.
        index = len(self.code)
        self.extra["ordinal"] += WORD
        self.code.append((op, val, args))
        self.extra["record"] += U.local_op(1 + (len(args) or 1))
        self.extra["transfer"] += 2 * WORD
        return index

    def finish(self, root):
        nodes = []
        c = self.extra
        c["workspace"] += WORD
        size = len(self.code)
        c["length"] += WORD

        def issue(pos):
            op, val, args = self.code[pos]
            c["fetch"] += U.local_op(1 + (len(args) or 1))
            c["dispatch"] += 1
            if args:
                c["resolve"] += 2 * WORD
                args = nodes[args[0]], nodes[args[1]]
            nodes.append(Expr(pos, op, val, args))
            self.common["nodes"] += U.local_op(2 + (len(args) or 1))
            c["store"] += WORD

        # No inspection of the operation, tree shape, or future workload.
        # Issue in order: the second operation may depend on the first.
        c["pair_count"] += 1
        for _ in range(size // 2):
            c["loop"] += 2  # test and increment
            pos = self._next_occ
            second = pos + 1
            self._next_occ = second + 1
            self.common["counter"] += 2 * WORD + 2
            issue(pos)
            issue(second)
        c["loop"] += 1
        c["tail"] += 2  # remainder and test
        if size % 2:
            pos = self._next_occ
            self._next_occ = pos + 1
            self.common["counter"] += 2 * WORD + 1
            issue(pos)
        c["root"] += WORD
        return nodes[root]


def direct(kind, number, bits):
    b = kind()
    if number is None:
        root, _, _ = mixed_body(b)
        x = 3
    else:
        root, x, generated = sample(number, b)
        if bits is None:
            bits = generated
    if kind is not Plain:
        root = b.finish(root)
    return b, root, x, bits


def compare(number=None, bits=None, *, report=False):
    totals = {}
    for kind in (Plain, Reserve, Pairs):
        b, root, x, record = direct(kind, number, bits)
        run = baseline_run(root, x, record)
        if kind is Plain:
            original, value, trace, base, size = root, x, record, run, b._next_occ
            if report:
                print("case N hits output nodes", len(trace), sum(trace), run["acc"], size)
        assert (root, x, record, run, b._next_occ) == (original, value, trace, base, size)
        core = b.common.total()
        extra = 0 if kind is Plain else b.extra.total()
        totals[kind] = core + extra + run["W_run"]
        if kind is Pairs:
            # Sensitivity only. Discard ALL staging overhead, including control.
            totals["free_pairs"] = core + run["W_run"]
        if report:
            print(kind.__name__, "core", core, "extra", extra, "run", run["W_run"],
                  "total", totals[kind])
            if len(trace) == sum(trace) == 100:
                print(dict(b.common), dict(b.extra) if extra else {})
    b, t, root, x, record = generate(LinkedConsecutive, number, bits, True)
    if number is not None and bits is not None:
        record = bits  # same fixed-length record for every path in the second cohort
    mapping = {}
    align(root, original, mapping)
    assert (x, record, b._next_occ) == (value, trace, size)
    assert set(mapping) == set(range(size)) and not b.pending
    result = search(t, root, (len(trace), sum(trace)))
    work, rw, plan = evaluate(root, x, trace, result, base)
    parts = (b.common.total(), b.costs.total(), t.build.total(), t.meta.total(),
             result.search, rw, plan, work)
    actual = sum(parts)
    delta = {k: actual - v for k, v in totals.items()}
    split = delta["free_pairs"] + t.build["mate_field"] * (WORD - 1)
    if report:
        print("LinkedConsecutive build guard template metadata search rewrite plan run total",
              *parts, actual)
        print("sensitivity free_pairs", totals["free_pairs"], "delta", delta["free_pairs"],
              "separate_write_delta", split)
        if len(trace) == sum(trace) == 100:
            assert identity(result) == (frozenset([60, 61]), "loop", "entry")
            assert (mapping[60], mapping[61]) == (30, 61)
            assert parts == (514, 541, 178, 54, 60, 34, 2, 2700)
            assert base["acc"] == 3003600 and totals[Plain] == 4238
    return delta, split, result.costs["fallback"], result.chosen is not None


def controls():
    # An even-length prefix, followed by a dependent operation and a fresh leaf.
    # No absolute starting value or tree shape is used to choose the batches.
    for count in range(1, 9):
        for kind in (Reserve, Pairs):
            b = kind()
            node = b.var("x")
            for i in range(1, count):
                if i % 2:
                    left, node = node, b.const(i)
                else:
                    node = b.add(left, node)
            result = b.finish(node)
            assert result.occ == count - 1 and b._next_occ == count
            if count > 1 and count % 2:
                assert result.args[1].occ == count - 2
    print("position allocator prefixes 1..8 passed")


def cohort(start, bits):
    totals = Counter()
    for number in range(start, start + SAMPLES):
        try:
            delta, split, fallback, chosen = compare(number, bits)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        totals["fallback"] += fallback
        totals["chosen"] += chosen
        totals["sensitivity_split_paid"] += split < 0
        for label, key in (("plain", Plain), ("reserve", Reserve), ("pairs", Pairs),
                           ("free_pairs", "free_pairs")):
            totals[label + "_paid"] += delta[key] < 0
            totals[label + "_delta"] += delta[key]
    print("samples", SAMPLES, "first_seed", SEED + start, "trace",
          "generated" if bits is None else "100 all taken", dict(totals), flush=True)
    return totals


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    controls()
    for n in (0, 97, 98, 100):
        delta, split, fallback, chosen = compare(bits=[True] * n, report=True)
        if n == 0:
            assert fallback and not chosen
        if n == 100:
            assert delta == {Plain: -155, Reserve: -368, Pairs: -1304, "free_pairs": -23}
            assert split == 8
    compare(bits=[True, False] * 50, report=True)
    print("100 rounds hits delta_plain delta_reserve delta_pairs sensitivity_free_pairs")
    for hits in range(101):
        bits = [True] * hits + [False] * (100 - hits)
        result = compare(bits=bits)
        assert result == compare(bits=bits[::-1])
        delta = result[0]
        if hits >= 94:
            print("hits", hits, *delta.values())
        assert (delta["free_pairs"] < 0) == (hits == 100)
    totals = cohort(0, None)
    assert totals["plain_delta"] == 15850164
    cohort(SAMPLES, [True] * 100)


if __name__ == "__main__":
    main()
