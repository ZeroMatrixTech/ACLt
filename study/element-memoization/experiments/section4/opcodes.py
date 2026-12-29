# SPDX-License-Identifier: Apache-2.0
"""Carry the first i on the existing source opcode. Keep exact built-in triples."""

import sys

from admission import plain
from batch import ALT, DEFAULT, decide
from binding import ADAPTER, CASES, EXTRA_SETUP, Returning, Tagged, shared_compare
from check import SAMPLES, SEED, materialize
from construction import Plain
from discovery import U, WORD
from producer import PAIR, compare
from targets import by_minimum


class AliasBuilder(Plain):
    # The existing materializer selects a method by opcode for every operation.
    ADD = Plain.add
    MUL = Plain.mul


class Codes(Returning):
    """Private, closed source alphabet: add/mul and ADD/MUL on the return path."""

    def leaf(self, rng):
        return self.raw.leaf(rng)

    def hit(self, value):
        c = self.costs
        c["kind"] += 1
        if type(value) is not tuple:
            c["leaf"] += 1
            return value == "i"
        c["op_read"] += WORD
        c["op_test"] += 1
        # The two uppercase codes precede 'a', the two ordinary codes do not.
        return value[0] < "a"

    def propagate(self, op, a, b):
        self.costs["encode"] += 1
        return ("ADD" if op == "add" else "MUL"), a, b


class Alias(Codes):
    """Permit marked names only in the rejected source, never in the E2 tree."""

    def payload(self, value):
        return value

    def skip(self, source):
        return plain(source, self.inputs(source), self.bits, builder=AliasBuilder)


class Restore(Codes):
    """Strip the temporary opcode when the enclosing arm consumes the triple."""

    def payload(self, value):
        self.costs["payload"] += 1
        if type(value) is not tuple:
            return value
        # The first word was tested in hit. Read the triple, choose the
        # ordinary name, then write a new immutable triple.
        self.costs["restore"] += U.local_op(3) + 1 + U.local_op(3)
        op, a, b = value
        return ("add" if op == "ADD" else "mul"), a, b


# Per batch: copy the minimum adapter, bind two additional codes for both
# versions. Restore also binds the reverse mapping. Alias binds two methods
# and selects the receiver class once.
CODES = ADAPTER + 2 * U.local_op(2)
SETUP = dict(minimum=0, tagged=EXTRA_SETUP["tagged"],
             alias=CODES + 2 * (U.local_op(2) + WORD) + WORD,
             restore=CODES + 2 * U.local_op(2))


# Test-only observer. Normalisation and independent tree checks cannot feed
# the selector. In particular the real builder still receives the marked names.
class Count(AliasBuilder):
    visits = 0

    def ADD(self, a, b):
        self.visits += 1
        return super().ADD(a, b)

    def MUL(self, a, b):
        self.visits += 1
        return super().MUL(a, b)


class AuditAlias(Alias):
    def __init__(self, base):
        super().__init__(base)
        self.visits = self.marked = 0

    def inputs(self, source):
        x = super().inputs(source)
        t, form, tail = source
        marked = 0

        def canonical(v):
            nonlocal marked
            if type(v) is not tuple:
                assert v is None or type(v) in (str, int)
                return v
            op, a, b = v
            assert op in ("add", "mul", "ADD", "MUL")
            if op in ("ADD", "MUL"):
                marked += 1
            return op.lower(), canonical(a), canonical(b)

        expected = canonical(t), form, canonical(tail)
        assert marked == self.costs["encode"]
        self.marked += marked
        if marked:
            # Even in shared replay, exercise the actual materialization.
            # Count visits, including the second copy of T when present.
            probe, ordinary = Count(), Plain()
            assert materialize(source, probe) == materialize(expected, ordinary)
            assert probe.common == ordinary.common
            assert probe.visits in (marked, 2 * marked)
            self.visits += probe.visits
        self.receipt = expected, x, self.receipt[2]
        return x


BATCHES = dict(CASES, next_a=(560_000, DEFAULT, ALT), next_b=(580_000, DEFAULT, ALT))
LIVE = {"anchor", "next_a", "next_b", "deep", "single", "full", "middle"}


def paired(numbers, shape, bits, *, shared=False):
    route = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
    assert route.path == "dispatch"
    base = route.gate
    alias = AuditAlias(base)
    variants = dict(minimum=lambda _: base, tagged=lambda _: Tagged(base),
                    alias=lambda _: alias, restore=lambda _: Restore(base))
    test = shared_compare if shared else compare
    setup, rows, fees = test(numbers, shape, bits, variants=variants)
    bills = dict(fixed=setup, **{k: route.costs.total() + v for k, v in SETUP.items()})
    for name in ("alias", "restore"):
        c = fees[name]
        assert c["kind"] == fees["tagged"]["check"] == c["op_test"] + c["leaf"] - fees["tagged"]["leaf"]
        assert c["op_read"] == WORD * c["op_test"]
        assert c["switch"] == fees["tagged"]["switch"]
        assert c["encode"] == fees["tagged"]["tag"] == alias.marked
    assert fees["restore"]["payload"] == fees["tagged"]["decode"]
    assert fees["restore"]["restore"] == alias.marked * (2 * U.local_op(3) + 1)
    return bills, rows, fees, alias.visits


def cohort(first, shape, bits, *, shared):
    bills, rows, fees, visits = paired(range(first, first + SAMPLES), shape, bits, shared=shared)
    base = rows["fixed"]
    print("first", first, "first_seed", SEED + first, "count", SAMPLES, "shape", shape,
          "record", len(bits), sum(bits), "plain", base["plain"])
    common = ("starts", "fallback", "build_extra", "search", "rewrite", "run", "free")
    print("common", *(f"{k}={base[k]}" for k in common))
    print("shared", shared, "codes", fees["alias"]["encode"], "builder_visits", visits)
    for name, row in rows.items():
        assert all(row[k] == base[k] for k in common)
        net = row["delta"] + bills[name]
        free = net + row["free"]
        c = fees[name]
        print(name, "setup", bills[name], "fee", row["fee"], "reject", row["reject"],
              "total", row["plain"] + net, "net", net, "free_pairs", free,
              "decode", net + (visits if name == "alias" else 0),
              "live_op", net - c["op_read"], "stress", free + PAIR * SAMPLES)
        print("fees", *(f"{k}={v}" for k, v in sorted(c.items())), flush=True)


def short(first, count):
    bills, rows, _, visits = paired(range(first, first + count), DEFAULT, ALT)
    print("prefix", first, count, "plain", rows["fixed"]["plain"],
          "free", rows["fixed"]["free"], "visits", visits,
          *(f"{k}={bills[k] + v['delta']}" for k, v in rows.items()), flush=True)


def checks():
    from unittest.mock import patch
    from check import Source
    from consumption import signature

    assert AliasBuilder.ADD is Plain.add and AliasBuilder.MUL is Plain.mul
    base = decide(SAMPLES, ALT, DEFAULT, base_only=False, builder=by_minimum).gate
    gates = (Alias(base), Restore(base))

    def native(tree):
        if type(tree) is tuple:
            op, a, b = tree
            assert op in ("add", "mul")
            native(a)
            native(b)
        else:
            assert tree is None or type(tree) in (str, int)

    for number in (120000, 120001, 120072, 120074, 120086, 120256):
        expected, x, trace = Source().recipe(number)
        for g in gates:
            root, result, _, _ = g.run(number, ALT, DEFAULT)
            source, value, record = g.receipt
            assert (x, trace) == (value, record)
            if isinstance(g, Restore) or not g.costs["encode"]:
                assert expected == source
                native(source[0])
                native(source[2])
            else:
                assert isinstance(result, dict)
                try:
                    materialize(source, Plain())
                except AttributeError as exc:
                    assert exc.name in ("ADD", "MUL")
                else:
                    raise AssertionError("unadapted builder accepted marked name")
            wanted = materialize(expected, Plain())
            assert signature(root) == signature(wanted)
            if number == 120001:
                a, b = root.args
                assert not isinstance(result, dict) and a is not b and a.occ != b.occ
        print("task", number, "codes", gates[0].costs["encode"], "alias", gates[0].costs.total(),
              "restore", gates[1].costs.total(), "E2 positions matched")

    # Exact first-hit location. Alternate both operations to check code direction.
    class Draw:
        def __init__(self, number):
            self.leaves = self.ops = 0

        def randrange(self, n):
            assert n in (3, 4, 13)
            return 0 if n == 13 else 2

        def choice(self, choices):
            if choices == ("add", "mul"):
                self.ops += 1
                return choices[self.ops % 2]
            self.leaves += 1
            return choices[1 if pos == "all" or self.leaves == pos else 4]

        def randint(self, a, b):
            assert self.leaves == 12 and self.ops == 10
            return 1

    with patch("random.Random", Draw):
        for pos in ("none", *range(1, 13), "all"):
            bills, rows, fees, visits = paired(range(128), DEFAULT, ALT)
            assert fees["alias"]["encode"] == (0 if pos == "none" else 256)
            assert visits == (0 if pos == "none" else 512 if pos == "all" or pos <= 8 else 256)
            print("full", pos, "visits", visits, "plain", rows["fixed"]["plain"],
                  *(f"{k}={bills[k] + v['delta']}" for k, v in rows.items()))

    for label in ("earlier", "deep", "single", "middle", "full"):
        first, shape, bits = BATCHES[label]
        numbers = range(first, first + 128)
        original = paired(numbers, shape, bits)
        assert original == paired(numbers[::-1], shape, bits)
        bills, rows, fees, visits = original
        other, compact, charges, actual = paired(numbers, shape, bits, shared=True)
        assert (bills, fees, visits) == (other, charges, actual)
        for k, row in rows.items():
            for field in ("plain", "fee", "reject", "delta", "free", "starts", "fallback",
                          "build_extra", "search", "rewrite", "run"):
                assert row[field] == compact[k][field]
        print("reverse and shared matched", label, len(numbers))

    for n in (1, 32, 64, 100, 113):
        old = decide(n, ALT, DEFAULT, base_only=False)
        new = decide(n, ALT, DEFAULT, base_only=False, builder=by_minimum)
        assert old.path != "dispatch" and old.path == new.path
        assert old.costs == new.costs and type(old.gate) is type(new.gate)
        print("unchanged", n, old.path, old.costs.total())
    for first in (120_000, 560_000):
        for count in (114, 512):
            short(first, count)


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
        else:
            cohort(*BATCHES[label], shared=label not in LIVE)
