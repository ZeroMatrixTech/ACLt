# SPDX-License-Identifier: Apache-2.0
"""Try the whole root at its last consumption. No edits to the E2 interpreter."""

import sys
from collections import Counter

from admission import plain
from batch import ALT, DEFAULT, decide, recipe
from binding import EXTRA_SETUP, Tagged
from check import SAMPLES, SEED, Source, materialize
from construction import baseline_run, groups
from consumption import signature
from discovery import E2, Expr, Slot, U, WORD, _build_index, _score, discover, replay
from opcodes import BATCHES
from parent import Observe, account
from producer import PAIR
from targets import by_minimum


# Bind the closing and execution entries once per batch. For each match pay
# for a binding, a full three-word replacement and both handles in transit.
BIND = 2 * U.local_op(2)
WRITE = WORD + U.local_op(3)
HANDOFF = 2 * U.local_op(2)


def entry(root, ref, x, bits):
    """Same root/entry arm as discovery.replay, given an already rewritten body."""
    value, work, _ = E2["eval_expr"](root, {"x": x}, {}, U)
    slots = Slot(t=value)
    work += WORD
    values = []
    for i, taken in enumerate(bits):
        work += 2
        if taken:
            value, cost, _ = E2["eval_expr"](ref, {"x": x, "i": i}, slots, U)
            work += cost + 1
        else:
            value = i + 1
            work += 2
        values.append(value)
    return values, work, WRITE, WORD, slots.reads


class Closing(Observe):
    """Only for this private, postorder, binary builder. Keep Observe and Pending."""

    def complete(self, root, summary, x, bits):
        # No plan, slot or replacement before consumption (including emptiness).
        root = self.finish(root)
        c = self.search = Counter(position=WORD, size=2)
        pos = root.occ
        ops = pos // 2
        if ops:
            c["inputs"] += WORD + 1
            if "i" not in self.inputs:
                c["hits"] += 2 * WORD
                hits = summary[1]
                # _score's singleton root/entry run delta. This implementation
                # pays for a different rewrite and includes the handoff in its test.
                c["score"] += 4 + 4
                delta = ops + WORD - hits * (ops - WORD)
                if delta + WRITE + HANDOFF + WORD < 0:
                    ref = Expr(pos, "ref_t", "t")
                    c["handoff"] += HANDOFF
                    self.ref = ref  # observer only
                    return entry(root, ref, x, bits)

        # No credit for the missed shortcut. Pay for the ordinary index, scorer
        # and a real second rewrite if another candidate is chosen.
        c["fallback"] += 1 + WORD + U.local_op(2)
        index = _build_index(root, c, grouped=True, position_check="cardinality",
                             construction=True)
        result = _score(*index, *summary, c, "cardinality", stop_on_first=True, reverse=True)
        c["decision"] += 1
        if result.chosen is None:
            base = baseline_run(root, x, bits)
            return None, base["W_run"], 0, 0, 0
        values, work, rw, plan, actions = replay(root, x, bits, result, result.chosen)
        return values, work, rw, plan, actions["reads"]


class Closed(Tagged):
    def start_here(self, source):
        x = self.inputs(source)
        b = Closing()
        root = materialize(source, b)
        return root, b, b.complete(root, self.summary, x, self.bits)


def audit(c, baseline, control, selected, fee, x, bits):
    """No test oracle contributes to the search, rewrite or fee."""
    original, base, total, free = baseline
    c["plain"] += total
    c["fee"] += fee
    c["delta"] += fee
    if isinstance(control[1], dict):
        assert selected == baseline
        c["reject"] += fee
        return
    root, b, (values, work, rw, plan, reads) = selected
    other, search, prep, _ = control
    assert signature(root) == signature(other) == signature(original)
    assert b.common.total() == total - base["W_run"]
    assert prep - search.search == b.common.total() + b.costs.total() + b.meta.total()
    n = b._next_occ
    assert not b.pending and root.occ == n - 1
    assert b.costs == Counter(set_init=WORD, insert=n * WORD, type_test=n,
                              lookup_test=n * (WORD + 1), erase=n * WORD, empty_test=WORD + 1)
    if values is None:
        assert baseline_run(root, x, bits) == base
    else:
        expected = [E2["eval_expr"](original, {"x": x, "i": i}, {}, U)[0] if hit else i + 1
                    for i, hit in enumerate(bits)]
        assert values == expected and sum(values) == base["acc"]
    if not b.search["fallback"]:
        p = search.chosen
        assert p and (p.region, p.timing, p.sid) == ("root", "entry", root.occ)
        g = search.groups[p.sid]
        assert g.positions == {root.occ: root.occ} and g.sigma == root.occ // 2
        assert g.inputs == b.inputs and "i" not in b.inputs
        ref, _ = E2["rewrite_replace_sid"](other, p.sid, g.positions, "t", U)
        assert b.ref == ref and (work - base["W_run"], plan, reads) == (p.run_delta, p.planning, p.reads)
        assert rw == WRITE and b.search.total() == 25
    c["starts"] += 1
    c["fallback"] += bool(b.search["fallback"])
    c["free"] += total - free
    c["build_extra"] += b.costs.total() + b.meta.total()
    c["guard"] += b.costs.total()
    c["binding"] += b.meta.total()
    c["search"] += b.search.total()
    c["rewrite"] += rw + plan
    c["reads"] += reads
    c["run"] += work - base["W_run"]
    delta = b.common.total() + b.costs.total() + b.meta.total() + b.search.total() + rw + plan + work - total
    c["delta"] += delta
    c["paid"] += delta + fee < 0


def paired(numbers, shape, bits, *, observe=None, closed_gate=None):
    route = decide(len(numbers), bits, shape, base_only=False)
    minimum = decide(len(numbers), bits, shape, base_only=False, builder=by_minimum)
    assert route.path == minimum.path == "dispatch"
    fixed, base = route.gate, minimum.gate
    tagged = Tagged(base)
    closed = Closed(base) if closed_gate is None else closed_gate
    setup = minimum.costs.total() + EXTRA_SETUP["tagged"]
    bills = dict(fixed=route.costs.total(), minimum=minimum.costs.total(),
                 tagged=setup, closed=setup + BIND)
    rows = {name: Counter() for name in bills}
    for number in numbers:
        source, x, trace = recipe(number, shape, Source(), None)
        baseline = plain(source, x, bits)
        fixed.clean = True
        fixed.costs = Counter(init=WORD, dispatch=1)
        assert recipe(number, shape, fixed, None) == (source, x, trace)
        original = fixed.route(source, x, bits)
        accepted = not isinstance(original[1], dict)
        reference = None
        if accepted:
            reference = groups(discover(baseline[0], len(bits), sum(bits), grouped=True,
                                        position_check="cardinality"))
        account(rows["fixed"], baseline, original, fixed.costs.total(), x, bits, reference)
        for name, g in (("minimum", base), ("tagged", tagged)):
            selected = g.run(number, bits, shape)
            assert g.receipt == (source, x, trace)
            assert (not isinstance(selected[1], dict)) == accepted
            account(rows[name], baseline, selected, g.costs.total(), x, bits, reference)
        trial = closed.run(number, bits, shape)
        assert closed.receipt == tagged.receipt and closed.costs == tagged.costs
        assert (not isinstance(trial[1], dict)) == accepted
        audit(rows["closed"], baseline, selected, trial, closed.costs.total(), x, bits)
        if observe is not None:
            observe(number, closed, trial, baseline)
    for name, row in rows.items():
        fields = ("plain", "starts", "free", "build_extra")
        if name != "closed":
            fields += ("search", "rewrite", "run", "fallback", "reads")
        assert all(row[k] == rows["fixed"][k] for k in fields)
        assert row["delta"] == sum(row[k] for k in ("fee", "build_extra", "search", "rewrite", "run"))
    return bills, rows


CASES = dict(BATCHES, plus_a=(600_000, DEFAULT, ALT), plus_b=(620_000, DEFAULT, ALT))


def cohort(first, shape, bits, count=SAMPLES):
    bills, rows = paired(range(first, first + count), shape, bits)
    c = rows["closed"]
    print("first", first, "seed", SEED + first, "count", count, "shape", shape,
          "record", len(bits), sum(bits), "plain", c["plain"], "starts", c["starts"],
          "guard", c["guard"], "binding", c["binding"], "free", c["free"])
    for name, r in rows.items():
        net = r["delta"] + bills[name]
        free = net + r["free"]
        print(name, "setup", bills[name],
              *(f"{k}={r[k]}" for k in ("fee", "reject", "build_extra", "search", "fallback",
                                          "rewrite", "run", "reads", "paid")),
              "total", r["plain"] + net, "net", net, "free_pairs", free,
              "stress", free + PAIR * count, flush=True)


def short(first, count):
    bills, rows = paired(range(first, first + count), DEFAULT, ALT)
    c = rows["closed"]
    print("prefix", first, count, "plain", c["plain"], "starts", c["starts"], "free", c["free"],
          *(f"{k}={v['delta'] + bills[k]}" for k, v in rows.items()), flush=True)

def checks():
    from unittest.mock import patch
    from construction import Plain
    from consumption import Handle

    # No index or generic rewriter on the fast path, even with repeated T.
    pair = (("add", "x", 1), 1, None)
    b = Closing()
    tree = materialize(pair, b)
    left, right = tree.args
    assert left is not right and left.occ != right.occ
    assert signature(tree) == signature(materialize(pair, Plain()))
    with patch(__name__ + "._build_index", side_effect=AssertionError), \
            patch.dict(E2, rewrite_replace_sid=None):
        values, work, rw, plan, reads = b.complete(tree, (100, 50), 3, ALT)
    assert b.ref == Expr(6, "ref_t", "t") and not b.pending
    assert values == [8 if v else i + 1 for i, v in enumerate(ALT)]
    assert (work, rw, plan, reads) == (455, 6, 2, 50)
    print("independent copies", left.occ, right.occ, "root", tree.occ,
          "guard", b.costs.total(), "search", sorted(b.search.items()), "rewrite", rw, "plan", plan)

    for label in ("duplicate", "foreign", "forged", "orphan", "reused"):
        b = Closing()
        a = b.const(1)
        try:
            if label == "duplicate":
                b.add(a, a)
            elif label == "foreign":
                b.mul(a, Closing().const(2))
            elif label == "forged":
                b.add(a, Handle(a.occ, a.op, a.val, a.args))
            else:
                root = materialize(pair, b)
                if label == "reused":
                    b.add(root, a)  # consumes both, leaves root unavailable
                b.complete(root, (100, 50), 3, ALT)
        except ValueError as exc:
            assert not hasattr(b, "search") and not hasattr(b, "ref")
            print("rejected", label, str(exc))
        else:
            raise AssertionError(label)

    variant = (("mul", ("add", "i", 1), ("mul", "i", "i")), 1, None)
    larger = (("add", variant[0], variant[0]), 1, None)
    for label, src, bits in (("leaf", ("x", 0, None), ALT),
                             ("miss", pair, [False] * 100),
                             ("tie", pair, [True] * 19),
                             ("small_variant", variant, [True] * 100),
                             ("variant", larger, [True] * 100)):
        b = Closing()
        root = materialize(src, b)
        values, work, rw, plan, reads = b.complete(root, (len(bits), sum(bits)), 3, bits)
        assert not hasattr(b, "ref") and b.search["fallback"] and b.search["visit"] == b._next_occ
        original = baseline_run(root, 3, bits)
        if label in ("miss", "leaf", "small_variant"):
            assert values is None and work == original["W_run"] and not (rw or plan or reads)
        else:
            expected = [E2["eval_expr"](root, {"x": 3, "i": i}, {}, U)[0] for i in range(len(bits))]
            assert values == expected and sum(values) == original["acc"]
            assert reads == len(bits) * (2 if label == "variant" else 1)
        print("fallback", label, "visits", b.search["visit"], "search", b.search.total(),
              "rewrite", rw, "plan", plan, "reads", reads, "work", work)

    for label in ("plus_a", "single", "deep", "middle", "full"):
        first, shape, bits = CASES[label]
        numbers = range(first, first + 128)
        assert paired(numbers, shape, bits) == paired(numbers[::-1], shape, bits)
        print("reverse matched", label, len(numbers))

    # Same hits in one block or at alternate iterations. Include a batch
    # without any accepted task to expose the extra binding cost.
    numbers = range(600_000, 600_128)
    same = paired(numbers, DEFAULT, ALT)
    for bits in (ALT[::-1], sorted(ALT), sorted(ALT, reverse=True)):
        assert paired(numbers, DEFAULT, bits) == same
    print("same totals for reversed and clustered hits", len(numbers))

    class AllI:
        def __init__(self, seed):
            pass

        def randrange(self, n):
            return 0 if n == 13 else 2

        def choice(self, choices):
            return choices[1]  # mul or the generator's own i representation

        def randint(self, a, b):
            return 1

    with patch("random.Random", AllI):
        bills, rows = paired(numbers, DEFAULT, ALT)
        assert not rows["closed"]["starts"] and rows["closed"]["delta"] == rows["tagged"]["delta"]
        print("all i", len(numbers), *(f"{k}={v['delta'] + bills[k]}" for k, v in rows.items()))

    for count in (1, 32, 64, 100, 113):
        old = decide(count, ALT, DEFAULT, base_only=False)
        new = decide(count, ALT, DEFAULT, base_only=False, builder=by_minimum)
        assert old.path != "dispatch" and old.path == new.path
        assert old.costs == new.costs and type(old.gate) is type(new.gate)
        print("unchanged", count, old.path, old.costs.total())
    for count in (114, 512):
        short(600_000, count)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or CASES:
        print("batch", label)
        if label == "checks":
            checks()
        elif label == "holdout":
            # Distinct from every full cohort. No repeated indices across lengths.
            for j in range(20):
                first = 640_000 + j * (128 + 256)
                short(first, 128)
                short(first + 128, 256)
        elif label == "prefixes":
            for count in (128, 256):
                for first, shape, bits in CASES.values():
                    if shape == DEFAULT and bits == ALT:
                        short(first, count)
        else:
            cohort(*CASES[label])
