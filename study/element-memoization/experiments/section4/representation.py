# SPDX-License-Identifier: Apache-2.0
"""Cold E2 comparison of returned summaries, class references and direct tree matching."""

from collections import Counter
from dataclasses import dataclass

from check import SAMPLES, SEED, mixed_body, sample
from construction import Plain, baseline_run, build, groups, identity
from discovery import E2, Group, U, WORD, _build_index, _score, replay


@dataclass(eq=False)
class Symbol:
    # Parent keys use the interned object by identity, never a recursive tuple.
    inputs: frozenset
    sigma: int


@dataclass(eq=False)
class Operation(Symbol):
    expr: object
    positions: dict
    sid: int


class References(Plain):
    """Fixed tree generator only. Return (original node, interned class reference)."""

    def __init__(self):
        super().__init__()
        self.keys, self.table, self.costs = {}, {}, Counter()

    def _new(self, op, val=None, args=()):
        c = self.costs
        c["dispatch"] += 1
        if args:
            c["return_read"] += 2 * U.local_op(2)
            (left, a), (right, b) = args
            key = op, a, b
            args = left, right
        else:
            key = op, val
        node = super()._new(op, val, args)
        c["key"] += U.local_op(len(key))
        entry = self.keys.get(key)
        c["key_test"] += 1
        if entry is None:
            c["entry_kind"] += 1
            if args:
                c["child_metadata"] += 2 * U.local_op(2)
                inputs = a.inputs | b.inputs
                sigma = 1 + a.sigma + b.sigma
                c["metadata"] += 1 + len(inputs) + 2
                # The first occurrence is already unique in this builder.
                entry = Operation(inputs, sigma, node, {}, node.occ)
                c["class_write"] += U.local_op(5)
                self.table[node.occ] = entry
                c["order_write"] += U.local_op(2)
            else:
                inputs = frozenset([val]) if op == "var" else frozenset()
                entry = Symbol(inputs, 0)
                c["metadata"] += 1
                c["class_write"] += U.local_op(2)
            self.keys[key] = entry
            c["insert"] += U.local_op(len(key) + 1)
        c["position_kind"] += 1
        if args:
            c["position_refs"] += U.local_op(2)  # positions handle and class ID
            entry.positions[node.occ] = entry.sid
            c["positions"] += U.local_op(2)
        c["return_write"] += U.local_op(2)
        return node, entry

    def finish(self, root, summary):
        self.costs["return_read"] += U.local_op(2)
        self.costs["node_count"] += WORD
        result = _score(None, self.table, self._next_occ, *summary, self.costs, "generated",
                        stop_on_first=True, reverse=True)
        return root[0], result


class Siblings:
    """Try the first identical non-leaf sibling pair, then fall back if necessary.

    Read the original tree directly. Each failed comparison and its partial
    metadata work stay on the ledger. The fixed generators supply true trees.
    """

    def __init__(self):
        self.costs = Counter()
        self.trial = None

    def same(self, a, b, collect):
        c = self.costs
        c["pair_visit"] += 2
        c["pair_read"] += U.local_op(3 if a.args else 2) + U.local_op(3 if b.args else 2)
        c["answer"] += 2 * WORD  # return one Boolean and consume it
        c["compare"] += 1
        if a.op != b.op:
            return False
        c["compare"] += 1
        if not a.args:
            c["compare"] += 1
            if a.val != b.val:
                return False
            c["compare"] += 1  # collect flag
            if collect:
                c["compare"] += 1  # binding or literal
                if a.op == "var":
                    c["input_update"] += 2 * WORD + 1
                    self.inputs.add(a.val)
            return True
        c["compare"] += 1
        if collect:
            c["count_update"] += 2 * WORD + 1
            self.sigma += 1
        c["compare"] += 1  # short circuit
        return (self.same(a.args[0], b.args[0], collect)
                and self.same(a.args[1], b.args[1], collect))

    def pair(self, node):
        c = self.costs
        c["walk"] += 1 + U.local_op(3 if node.args else 2) + 1
        c["pair_return"] += 2 * WORD
        if not node.args:
            return None
        a, b = node.args
        c["pair_filter"] += WORD + 1
        if a.args:
            c["pair_filter"] += WORD + 1
            if b.args:
                self.sigma, self.inputs = 0, set()
                c["init"] += 2 * WORD
                c["decision"] += 1
                if self.same(a, b, True):
                    sid = a.occ
                    self.positions = {sid: sid, b.occ: sid}
                    c["positions"] += 2 * (WORD + U.local_op(2)) + WORD
                    return a
        # The chosen subtree's ancestors are larger. On each return, search
        # the opposite branch for ALL further matches, even a previously
        # visited branch that contained no adjacent equal pair.
        target = self.pair(a)
        c["decision"] += 1
        if target is not None:
            self.complete(b, target)
            return target
        target = self.pair(b)
        c["decision"] += 1
        if target is not None:
            self.complete(a, target)
        return target

    def complete(self, node, target):
        c = self.costs
        c["coverage"] += 1 + U.local_op(3 if node.args else 2) + 1
        if not node.args:
            return
        c["decision"] += 1
        if self.same(node, target, False):
            self.positions[node.occ] = target.occ
            c["positions"] += 3 * WORD + U.local_op(2)
            return
        self.complete(node.args[0], target)
        self.complete(node.args[1], target)

    def search(self, root, builder, summary):
        c = self.costs
        target = self.pair(root)
        c["decision"] += 1
        if target is not None:
            c["group_read"] += WORD + 3 * WORD  # ID, positions, count, inputs
            c["group"] += U.local_op(3) + U.local_op(2)
            table = {target.occ: Group(target, self.positions, self.sigma, self.inputs)}
            c["node_count"] += WORD
            trial = _score(None, table, builder._next_occ, *summary, c, "generated",
                           stop_on_first=True, reverse=True)
            c["decision"] += 1
            self.trial = trial
            if trial.chosen is not None:
                return trial
        # The trial cannot establish absence. Rebuild and bill the entire fallback.
        c["fallback"] += 1
        index = _build_index(root, c, grouped=True, position_check="cardinality",
                             construction=True)
        return _score(*index, *summary, c, "cardinality", stop_on_first=True, reverse=True)


class Guarded(Plain):
    """Same private ownership discipline as checked construction, without indexing."""

    def __init__(self):
        super().__init__()
        self.costs = Counter(live_init=WORD)
        self.live = 0

    def take(self, record):
        self.costs["guard_read"] += U.local_op(2) + 1
        node, owner = record
        if owner is not self:
            raise ValueError("foreign or already consumed subtree")
        self.costs["guard_clear"] += WORD
        record[1] = None
        return node

    def _new(self, op, val=None, args=()):
        self.costs["guard_dispatch"] += 1
        if args:
            args = (self.take(args[0]), self.take(args[1]))
        node = super()._new(op, val, args)
        self.live += -1 if args else 1
        self.costs["live_update"] += 2 * WORD + 2
        self.costs["guard_write"] += U.local_op(2)
        return [node, self]

    def finish(self, record):
        root = self.take(record)
        self.costs["live_check"] += WORD + 1
        if self.live != 1:
            raise ValueError("unconsumed subtree")
        return root


def evaluate(root, x, trace, result, baseline):
    p = result.chosen
    if p is None:
        actual = baseline_run(root, x, trace)
        assert actual == baseline
        return actual["W_run"], 0, 0
    values, work, rw, plan, _ = replay(root, x, trace, result, p)
    assert sum(values) == baseline["acc"]
    assert (work - baseline["W_run"], rw, plan) == (p.run_delta, p.rewrite, p.planning)
    return work, rw, plan


def check_trial(trial, reference):
    # Compare against every original occurrence, not just the sibling pair.
    (item,) = trial.groups.values()
    positions = frozenset(item.positions)
    assert groups(reference)[positions] == (item.inputs, item.sigma)
    for p in trial.plans:
        assert (p.region == "loop" or "i" not in item.inputs) and len(positions) >= 2


def compare(number=None, trace=None):
    original, x, trace, common, _ = build("plain", number, trace)
    summary = len(trace), sum(trace)
    baseline = baseline_run(original, x, trace)
    total = common.total() + baseline["W_run"]
    if number is None:
        print("mixed N hits output common run total", *summary, baseline["acc"], common.total(),
              baseline["W_run"], total)
    runs = {}
    for mode in ("inline", "checked", "references", "direct", "guarded"):
        if mode in ("inline", "checked"):
            root, value, bits, construction, result = build(mode, number, trace, summary)
            if mode == "inline":
                reference = result
            else:
                assert groups(result) == groups(reference) and identity(result) == identity(reference)
        else:
            b = {"references": References, "direct": Plain, "guarded": Guarded}[mode]()
            if number is None:
                root, _, _ = mixed_body(b)
                value, bits = x, trace
            else:
                root, value, bits = sample(number, b)
            construction = b.common
            if mode == "references":
                root, result = b.finish(root, summary)
                assert groups(result) == groups(reference)
                assert identity(result) == identity(reference)
                assert len(result.plans) == len(reference.plans)
                for a, b_plan in zip(result.plans, reference.plans):
                    assert result.groups[a.sid].positions.keys() == reference.groups[b_plan.sid].positions.keys()
                    assert (a.region, a.timing, a.adopt) == (b_plan.region, b_plan.timing, b_plan.adopt)
            else:
                matcher = Siblings()
                if mode == "guarded":
                    root = b.finish(root)
                    matcher.costs.update(b.costs)
                result = matcher.search(root, b, summary)
                if matcher.trial is not None:
                    check_trial(matcher.trial, reference)
                if result.costs["fallback"]:
                    assert groups(result) == groups(reference)
                assert bool(result.chosen) == bool(reference.chosen)
        assert (root, value, bits, construction) == (original, x, trace, common)
        work, rw, plan = evaluate(root, x, trace, result, baseline)
        actual = construction.total() + result.search + work + rw + plan
        delta = actual - total
        assert delta == result.search + (result.chosen.adopt if result.chosen else 0)
        runs[mode] = (result.search, delta, identity(result), result.costs["fallback"])
        if number is None:
            print(mode, result.search, rw, plan, work, actual, delta, result.costs["fallback"])
            if summary == (100, 100):
                assert baseline["acc"] == 3003600 and total == 4238
                assert identity(result) == (frozenset([30, 61]), "loop", "entry")
                print(dict(result.costs))
    assert runs["direct"][2:] == runs["guarded"][2:]
    return runs


def controls():
    for name in ("reuse", "foreign", "discard"):
        b = Guarded()
        child = b.var("i")
        try:
            if name == "reuse":
                b.add(child, child)
            elif name == "foreign":
                b.mul(child, Guarded().const(1))
            else:
                b.finish(b.const(1))
        except ValueError as exc:
            print("rejected", name, str(exc))
        else:
            raise AssertionError(name)

    for side in ("left", "right"):
        b = Plain()
        g = E2["build_g_15op_all_variant"]
        pair = b.add(g(b), g(b))
        extra = g(b)
        body = b.add(pair, extra) if side == "left" else b.add(extra, pair)
        result = Siblings().search(body, b, (100, 100))
        expected = frozenset([extra.occ, *(item.occ for item in pair.args)])
        assert identity(result) == (expected, "loop", "entry") and not result.costs["fallback"]
        trace = [True] * 100
        evaluate(body, 3, trace, result, baseline_run(body, 3, trace))
        print("outside pair", side, "positions", sorted(expected), "reads", result.chosen.reads)

    # Commuting the arguments, or changing the binding, cannot create a pair.
    for name in ("order", "binding"):
        b = Plain()
        left = b.add(b.var("i"), b.const(1))
        right = b.add(b.const(1), b.var("i")) if name == "order" else b.add(b.var("x"), b.const(1))
        body = b.mul(left, right)
        matcher = Siblings()
        result = matcher.search(body, b, (1, 1))
        assert matcher.trial is None and result.costs["fallback"]
        print("no false pair", name)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    controls()
    print("mode index_and_search rewrite plan run total delta fallback")
    for n in (0, 1, 97, 98, 100, 189, 190, 200):
        runs = compare(trace=[True] * n)
        if n == 0:
            assert runs["direct"][3] and runs["direct"][1] == runs["direct"][0]
            # Both the unsuccessful trial and the whole post-build fallback are charged.
            assert runs["direct"][0] > build("post", None, [], (0, 0))[-1].search
        if n == 100:
            assert runs["references"][:2] == (1673, 809)
            assert runs["direct"][:2] == (841, -23)
            assert runs["guarded"][:2] == (1918, 1054)
        assert (runs["direct"][1] < 0) == (n >= 98)
        assert (runs["references"][1] < 0) == (n >= 190)
    compare(trace=[True, False] * 50)
    totals = Counter()
    for number in range(SAMPLES):
        try:
            runs = compare(number)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        for mode, (extra, delta, chosen, fallback) in runs.items():
            totals[mode + "_search"] += extra
            totals[mode + "_delta"] += delta
            totals[mode + "_paid"] += int(delta < 0)
            totals[mode + "_chosen"] += int(chosen is not None)
            totals[mode + "_fallback"] += fallback
            totals[mode + "_different_choice"] += int(chosen != runs["inline"][2])
            totals[mode + "_cheaper"] += int(delta < runs["inline"][1])
            totals[mode + "_costlier"] += int(delta > runs["inline"][1])
    print("paired samples", SAMPLES, "seed", SEED, "cheaper/costlier relative to inline")
    for name in sorted(totals):
        print(name, totals[name])


if __name__ == "__main__":
    main()
