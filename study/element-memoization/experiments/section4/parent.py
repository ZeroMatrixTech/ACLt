# SPDX-License-Identifier: Apache-2.0
"""Change the cached expression, then remove the need for a pair. Run without -O."""

import random
from collections import Counter

from adjacent import LinkedConsecutive
from admission import plain
from check import SAMPLES, SEED, Source, materialize
from construction import baseline_run, groups
from consumption import Pending
from discovery import E2, Group, U, WORD, _build_index, _score, discover, replay
from rejection import Early
from templates import LinkedBuilder, align


def singleton(root, n, node, sigma, inputs, summary, c):
    # A second occurrence would have to be disjoint. Never use a partial group.
    c["capacity"] += 4
    if n < 2 * (2 * sigma + 1):
        sid = node.occ
        c["positions"] += WORD + U.local_op(2) + WORD
        table = {sid: Group(node, {sid: sid}, sigma, inputs)}
        c["group"] += U.local_op(4) + U.local_op(2)
        trial = _score(None, table, n, *summary, c, "generated",
                       stop_on_first=True, reverse=True)
        c["decision"] += 1
        if trial.chosen is not None:
            return trial
    c["fallback"] += 1
    index = _build_index(root, c, grouped=True, position_check="cardinality", construction=True)
    return _score(*index, *summary, c, "cardinality", stop_on_first=True, reverse=True)


def linked(source, summary):
    # Same private source contract and construction as admission.launch.
    b = LinkedBuilder()
    t = LinkedConsecutive(b, True)
    root = b.finish(materialize(source, b, repeat=t.repeat))
    _, _, ops, inputs = t.hint
    c = Counter(hint=WORD + U.local_op(4), form=WORD + 1, size=WORD + 2)
    node = root
    if source[1] == 2:
        c["child"] += WORD
        node = root.args[0]
    result = singleton(root, b._next_occ, node, 2 * ops + 1, inputs, summary, c)
    prep = b.common.total() + b.costs.total() + t.build.total() + t.meta.total() + result.search
    return root, result, prep, t.build["mate_field"]


class Observe(Pending):
    """No links. The original source emits both copies with separate ordinary calls."""

    def __init__(self):
        super().__init__()
        self.inputs = set()
        self.meta = Counter(inputs=WORD)

    def var(self, name):
        self.meta["binding"] += 2 * WORD + 1
        self.inputs.add(name)
        return super().var(name)

    def parent(self, emit):
        # Called only by materialize at the first subtree of a fresh builder.
        self.meta["callback"] += 2 * U.local_op(2) + 2 * (WORD + 1 + WORD)
        node = self.add(emit(self), emit(self))
        self.meta["snapshot"] += WORD + U.local_op(len(self.inputs)) + WORD
        self.hint = node, self._next_occ, frozenset(self.inputs)
        self.meta["publish"] += WORD + U.local_op(3)
        return node


def direct(source, summary):
    b = Observe()
    root = b.finish(materialize(source, b, repeat=b.parent))
    node, size, inputs = b.hint
    c = Counter(read=WORD + U.local_op(3), size=WORD + 2)
    result = singleton(root, b._next_occ, node, (size - 1) // 2, inputs, summary, c)
    return root, result, b.common.total() + b.costs.total() + b.meta.total() + result.search, 0


class Whole(Source):
    """Observe every generated leaf, including U. No repeat requirement."""

    def __init__(self):
        self.clean = True
        self.costs = Counter(init=WORD, dispatch=1)

    def leaf(self, rng):
        value = super().leaf(rng)
        self.costs["leaf"] += 1
        if value == "i":
            self.clean = False
            self.costs["mark"] += WORD
        return value

    def worthwhile(self, t, form, tail):
        # Raw source adapter, including the cost of making virtual outer nodes.
        # With E2's two-step read, at least three binary ops are necessary.
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return False
        c["form"] += 1
        if form:
            c["wrapper"] += U.local_op(3)
            t = ("add", t, t)
            c["form"] += 1
            if form == 2:
                c["wrapper"] += U.local_op(3)
                t = ("mul", t, tail)
        c["kind"] += 1
        if not isinstance(t, tuple):
            return False
        c["children"] += U.local_op(2) + 2
        left, right = isinstance(t[1], tuple), isinstance(t[2], tuple)
        c["both"] += 2
        if left and right:
            return True
        c["one"] += 2
        child = t[1] if left else t[2]
        if not isinstance(child, tuple):
            return False
        c["grandchildren"] += U.local_op(2) + 3
        return isinstance(child[1], tuple) or isinstance(child[2], tuple)

    def run(self, number, fixed, depth=3, outer_depth=2, *, single=False):
        rng = random.Random(SEED + number)
        t = self.tree(rng, depth)
        form = 0 if single else rng.randrange(3)
        tail = self.tree(rng, outer_depth) if form == 2 else None
        source = t, form, tail
        x = rng.randint(-3, 3)
        trace = [bool(rng.getrandbits(1)) for _ in range(rng.randrange(13))]
        self.receipt = source, x, trace
        bits = trace if fixed is None else fixed
        return self.route(source, x, bits)

    def route(self, source, x, bits):
        # Branch in the producer while the three source fields are still live.
        t, form, tail = source
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return plain(source, x, bits)
        c["form"] += 1
        if form:
            # T+T already contributes an add. If T is a leaf the outer
            # multiply needs a non-leaf U to reach three operations.
            c["kind"] += 1
            if not isinstance(t, tuple):
                c["outer"] += 1
                if form != 2:
                    return plain(source, x, bits)
                c["tail"] += 1
                if not isinstance(tail, tuple):
                    return plain(source, x, bits)
        else:
            c["kind"] += 1
            if not isinstance(t, tuple):
                return plain(source, x, bits)
            c["children"] += U.local_op(2) + 2
            left, right = isinstance(t[1], tuple), isinstance(t[2], tuple)
            c["both"] += 2
            if not (left and right):
                c["one"] += 2
                child = t[1] if left else t[2]
                if not isinstance(child, tuple):
                    return plain(source, x, bits)
                c["grandchildren"] += U.local_op(2) + 3
                if not (isinstance(child[1], tuple) or isinstance(child[2], tuple)):
                    return plain(source, x, bits)
        return self.start(source, self.record_summary(bits))

    def record_summary(self, bits):
        return len(bits), sum(bits)

    @staticmethod
    def prepare_root(source, summary, b, c):
        root = b.finish(materialize(source, b))
        n = b._next_occ
        result = singleton(root, n, root, (n - 1) // 2, b.inputs, summary, c)
        return root, result, b

    @staticmethod
    def start(source, summary):
        root, result, b = Whole.prepare_root(source, summary, Observe(), Counter(read=2 * WORD, size=2))
        return root, result, b.common.total() + b.costs.total() + b.meta.total() + result.search, 0


def account(c, baseline, selected, fee, x, bits, reference):
    original, base, total, free = baseline
    c["plain"] += total
    c["fee"] += fee
    c["delta"] += fee
    if isinstance(selected[1], dict):
        assert selected == baseline
        c["reject"] += fee
        return fee
    root, result, prep, fields = selected
    mapping = {}
    align(root, original, mapping)
    assert set(mapping) == set(range(len(mapping)))
    for g in result.groups.values():
        assert reference[frozenset(mapping[k] for k in g.positions)] == (g.inputs, g.sigma)
    c["starts"] += 1
    c["fallback"] += result.costs["fallback"]
    c["split"] += fields * (WORD - 1)
    c["free"] += total - free
    c["build_extra"] += prep - result.search - (total - base["W_run"])
    c["search"] += result.search
    p = result.chosen
    if p is None:
        assert baseline_run(root, x, bits) == base
        delta = prep + base["W_run"] - total
    else:
        expected = [E2["eval_expr"](original, {"x": x, "i": i}, {}, U)[0] if hit else i + 1
                    for i, hit in enumerate(bits)]
        values, steps, rewrite, plan, actions = replay(root, x, bits, result, p)
        assert values == expected and sum(values) == base["acc"]
        assert (steps - base["W_run"], rewrite, plan) == (p.run_delta, p.rewrite, p.planning)
        c["reads"] += actions["reads"]
        c["run"] += steps - base["W_run"]
        c["rewrite"] += rewrite + plan
        delta = prep + steps + rewrite + plan - total
    c["delta"] += delta
    c["paid"] += delta + fee < 0
    return delta + fee


def mentions_i(node):
    return node.val == "i" or any(map(mentions_i, node.args))


def trial(number, fixed, rows):
    early, whole = Early(), Whole()
    old = early.run(number, fixed)
    new = whole.run(number, fixed)
    assert early.receipt == whole.receipt == Source().recipe(number)
    source, x, trace = early.receipt
    bits = trace if fixed is None else fixed
    baseline = old if isinstance(old[1], dict) else plain(source, x, bits)
    original = baseline[0]
    assert (not isinstance(new[1], dict)) == (
        original.op_count() > WORD and not mentions_i(original))
    # Isolate gate changes. Repeat the old decision, charging its Boolean return.
    control = Whole()
    control.clean = whole.clean
    control.costs = Counter({k: whole.costs[k] for k in ("init", "dispatch", "leaf", "mark")})
    control.costs["return"] += 2 * WORD + 1
    assert control.worthwhile(*source) == (not isinstance(new[1], dict))
    summary = len(bits), sum(bits)
    started = not isinstance(old[1], dict)
    reference = {}
    if started or not isinstance(new[1], dict):
        reference = groups(discover(original, *summary, grouped=True, position_check="cardinality"))
    # Reuse the measured rejection path verbatim. Start fresh for each accepted tree.
    a = linked(source, summary) if started else old
    b = direct(source, summary) if started else old
    for name, selected in (("T", old), ("linked_parent", a), ("direct_parent", b)):
        fee = early.costs.total()
        account(rows[name], baseline, selected, fee, x, bits, reference)
    if started:
        assert a[1].chosen == b[1].chosen
    for k, v in whole.costs.items():
        rows["fees"][k] += v
    band = rows["forms"][source[1]]
    band["count"] += 1
    band["plain"] += baseline[2]
    band["starts"] += not isinstance(new[1], dict)
    band["delta"] += account(rows["inline"], baseline, new, whole.costs.total(), x, bits, reference)
    account(rows["whole"], baseline, new, control.costs.total(), x, bits, reference)


def cohort(start, fixed, label, count=SAMPLES):
    names = ("T", "linked_parent", "direct_parent", "whole", "inline")
    rows = {k: Counter() for k in (*names, "fees")}
    rows["forms"] = [Counter() for _ in range(3)]
    for number in range(start, start + count):
        try:
            trial(number, fixed, rows)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
    print("first_seed", SEED + start, "count", count, "record", label, "plain", rows["T"]["plain"])
    for name in names:
        c = rows[name]
        assert c["delta"] == sum(c[k] for k in ("fee", "build_extra", "search", "rewrite", "run"))
        print(name, *(f"{k}={c[k]}" for k in (
            "starts", "fallback", "fee", "reject", "build_extra", "search", "rewrite",
            "run", "reads", "paid", "delta")), "total", c["plain"] + c["delta"],
            "free_pairs", c["delta"] + c["free"], "stress",
            c["delta"] + c["free"] + c["split"] + count * 2 * U.local_op(2))
    print("inline fee", dict(sorted(rows["fees"].items())))
    assert sum(c["delta"] for c in rows["forms"]) == rows["inline"]["delta"]
    for form, c in enumerate(rows["forms"]):
        print("inline form", form, dict(c), flush=True)
    return rows


def controls():
    # The outer product is variant, even though its left child is invariant.
    t = ("add", ("mul", "x", 2), ("add", 1, 0))
    source = t, 2, "i"
    bits = [True, False] * 50
    baseline = plain(source, 3, bits)
    ref = groups(discover(baseline[0], 100, 50, grouped=True, position_check="cardinality"))
    for build in (linked, direct):
        selected = build(source, (100, 50))
        root, result, _, _ = selected
        assert result.chosen.region == "root" and result.chosen.sid == root.args[0].occ
        account(Counter(), baseline, selected, 0, 3, bits, ref)
        assert build(source, (100, 0))[1].costs["fallback"] == 1
    # Deliberately exceed the gate's tail limit with another copy of T+T.
    repeated = t, 2, ("add", t, t)
    for build in (linked, direct):
        root, result, _, _ = build(repeated, (100, 100))
        assert result.costs["fallback"] == 1
        assert groups(result) == groups(discover(root, 100, 100))
    b = Observe()
    child = b.const(1)
    try:
        b.add(child, child)
    except ValueError:
        pass
    else:
        raise AssertionError("double consumption accepted")
    print("controls passed: variant tail, zero hits, repeated parent, double consumption")


def batch(start):
    if start == 0:
        cohort(0, None, "generated")
    else:
        cohort(start, [True, False] * 50, "alternate")
        cohort(start, [True] * 100, "all")


if __name__ == "__main__":
    import sys

    controls()
    if sys.argv[1:]:
        batch(int(sys.argv[1]))
    else:
        for first in (3 * SAMPLES, 4 * SAMPLES, 5 * SAMPLES, 0):
            batch(first)
