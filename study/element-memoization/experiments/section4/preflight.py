# SPDX-License-Identifier: Apache-2.0
"""Batch setup and pre-build rejection for parent.Whole, with the same E2 execution."""

import sys
from collections import Counter

from admission import plain
from check import SAMPLES, SEED, Source
from construction import groups
from discovery import U, WORD, discover
from parent import Observe, Whole, account, mentions_i


class Receipt(Counter):
    """Unlike test instrumentation, a dry-run counter feeds a real decision."""

    def __init__(self, initial):
        super().__init__(initial)
        self.work = len(self) * WORD

    def __setitem__(self, key, value):
        self.work += 2 * WORD + 1
        super().__setitem__(key, value)


def prepare(bits, depth, outer_depth):
    """One common record and declared source depths. No observations of batch tasks."""
    # Also charge a pass over the shared record, even though E2 supplies this summary.
    costs = Counter(record=WORD + len(bits) * (WORD + 2) + 1, limits=2 * WORD + 10)
    summary = len(bits), sum(bits)
    sub = (1 << (depth - 1)) - 1
    tail = (1 << outer_depth) - 1
    largest = 2 * (1 + 2 * sub) + 2 + tail
    tree = 1
    costs["record"] += 2 * U.local_op(2)
    costs["chain"] += WORD
    # Probe the unchanged path on literal-only chains. Build the ordinary fields too.
    # No execution/rewrite of probes: use the existing scorer's adoption receipt.
    for ops in range(1, largest + 1):
        tree = ("add", tree, 1)
        costs["chain"] += 2 + WORD + U.local_op(3) + WORD
        costs["tiny"] += 1
        if ops <= WORD:
            continue
        b = Observe()
        b.costs, b.meta = Receipt(b.costs), Receipt(b.meta)
        search = Receipt(dict(read=2 * WORD, size=2))
        _, result, b = Whole.prepare_root((tree, 0, None), summary, b, search)
        costs["meter"] += b.costs.work + b.meta.work + search.work
        prep = b.common.total() + b.costs.total() + b.meta.total() + result.search
        costs["probe"] += prep + 2 * U.local_op(3) + 2 * U.local_op(4)
        costs["choice"] += WORD + 1
        if result.chosen is None:
            continue
        # Identical node fields and counter in Plain. Use the actual guard bill.
        costs["totals"] += (len(b.costs) + len(b.meta) + len(search)) * (WORD + 2) + 3
        costs["compare"] += 4 * WORD + 4
        if b.costs.total() + b.meta.total() + result.search + result.chosen.adopt < 0:
            floor = ops
            break
    else:
        costs["end"] += 2
        floor = largest + 1
    costs["publish"] += WORD + 2 * U.local_op(2)
    return floor, sub, tail, costs, summary


def compile_table(floor, sub, tail):
    # Index by form and prefix (leaf, or one plus number of binary children).
    table = {}
    costs = Counter(init=WORD, arguments=2 * U.local_op(3))
    for k in range(4):
        top = 0 if not k else 1 + (k - 1) * sub
        costs["prefix"] += 2 + 1 + (3 if k else 0)
        costs["sizes"] += 4
        twice = 2 * top
        for form, maximum in enumerate((top, twice + 1, twice + 2 + tail)):
            table[form, k] = maximum >= floor
            costs["entry"] += 2 + 1 + U.local_op(3)
    costs["finish"] += 5 + 2 * WORD
    return table, costs.total()


class Exact(Whole):
    """Inspect all source operations after the binding check, sharing T's count."""

    def count(self, tree):
        c = self.costs
        c["visit"] += 1 + 1 + 2 * WORD  # visit, kind, write and read result
        if not isinstance(tree, tuple):
            return 0
        c["combine"] += U.local_op(2) + 2
        return 1 + self.count(tree[1]) + self.count(tree[2])

    def route(self, source, x, bits):
        t, form, tail = source
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return plain(source, x, bits)
        ops = self.count(t)
        c["form"] += 1
        if form:
            c["repeat"] += 3
            ops = 2 * ops + 1
            if form == 2:
                c["tail"] += 2
                ops += 1 + self.count(tail)
        c["cut"] += WORD + 1
        if ops < self.floor:
            return plain(source, x, bits)
        return self.start(source, self.summary)


class Prefix(Whole):
    """Use only the first two levels of T for the upper bound. Keep the old tiny test."""

    def route(self, source, x, bits):
        t, form, tail = source
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return plain(source, x, bits)
        c["kind"] += 1
        if not isinstance(t, tuple):
            c["lookup"] += U.local_op(2) + 1
            if not self.table[form, 0]:
                return plain(source, x, bits)
            # Only (leaf + leaf) * nonleaf can pass the previous minimum.
            c["tail"] += 1
            if not isinstance(tail, tuple):
                return plain(source, x, bits)
        else:
            c["children"] += U.local_op(2) + 2
            left, right = isinstance(t[1], tuple), isinstance(t[2], tuple)
            c["lookup"] += 2 + U.local_op(2) + 1
            if not self.table[form, 1 + left + right]:
                return plain(source, x, bits)
            c["form"] += 1
            if not form:
                c["both"] += 2
                if not (left and right):
                    # Neither child an operation was already excluded by the table.
                    c["one"] += 1
                    child = t[1] if left else t[2]
                    c["grandchildren"] += U.local_op(2) + 3
                    if not (isinstance(child[1], tuple) or isinstance(child[2], tuple)):
                        return plain(source, x, bits)
        return self.start(source, self.summary)


def actions_for(table):
    # Compile the same predicate, including the original tiny-tree exclusion.
    actions = {}
    costs = Counter(init=WORD, argument=2 * WORD, leaf=U.local_op(2) + WORD)
    for form in range(3):
        for left in (False, True):
            for right in (False, True):
                keep = table[form, 1 + left + right]
                inspect = form == 0 and left != right
                actions[form, left, right] = 0 if not keep else (2 if inspect else 1)
                costs["entry"] += 2 + U.local_op(2) + 3 + 2 + U.local_op(4)
    costs["loops"] += 2 * (3 + 6 + 12) + 1 + 3 + 6
    costs["publish"] += 2 * U.local_op(2)
    return actions, table[2, 0], costs.total()


class Dispatch(Whole):
    def lookup(self, form, left, right):
        return self.actions[form, left, right]

    def route(self, source, x, bits):
        t, form, tail = source
        c = self.costs
        c["flag"] += WORD + 1
        if not self.clean:
            return plain(source, x, bits)
        c["kind"] += 1
        if not isinstance(t, tuple):
            c["outer"] += 1
            if form != 2:
                return plain(source, x, bits)
            c["tail"] += 1
            if not isinstance(tail, tuple):
                return plain(source, x, bits)
            c["possible"] += WORD + 1
            if not self.possible:
                return plain(source, x, bits)
        else:
            c["children"] += U.local_op(2) + 2
            left, right = isinstance(t[1], tuple), isinstance(t[2], tuple)
            c["lookup"] += U.local_op(3) + 1
            action = self.lookup(form, left, right)
            c = self.costs
            if not action:
                return plain(source, x, bits)
            c["inspect"] += 1
            if action == 2:
                c["one"] += 1
                child = t[1] if left else t[2]
                c["grandchildren"] += U.local_op(2) + 3
                if not (isinstance(child[1], tuple) or isinstance(child[2], tuple)):
                    return plain(source, x, bits)
        return self.start(source, self.summary)


def trial(number, bits, shape, gates, rows):
    depth, outer, single = shape
    old, exact, prefix, dispatch = gates.values()
    floor, summary = exact.floor, exact.summary
    # Retain batch constants. Each task pays again for initialization and dispatch.
    for gate in gates.values():
        gate.clean = True
        gate.costs = Counter(init=WORD, dispatch=1)
    choices = [gate.run(number, bits, depth, outer, single=single) for gate in gates.values()]
    assert old.receipt == exact.receipt == prefix.receipt == dispatch.receipt
    source, x, _ = old.receipt
    if shape == (3, 2, False):
        assert old.receipt == Source().recipe(number)
    starts = [not isinstance(choice[1], dict) for choice in choices]
    baseline = plain(source, x, bits) if starts[0] else choices[0]
    root = baseline[0]
    invariant = not mentions_i(root)
    assert starts[0] == (invariant and root.op_count() > WORD)
    assert starts[1] == (invariant and root.op_count() >= floor)
    assert starts[1] <= starts[2] <= starts[0] and starts[2] == starts[3]
    reference = {}
    if starts[0]:
        reference = groups(discover(root, *summary, grouped=True, position_check="cardinality"))
    for (name, gate), choice, started in zip(gates.items(), choices, starts):
        row = rows[name]
        fee = gate.costs.total()
        delta = account(row, baseline, choice, fee, x, bits, reference)
        if name == "old":
            launch_delta = delta - fee
        if started:
            assert delta - fee == launch_delta
            row["losing_starts"] += launch_delta >= 0
        elif starts[0]:
            row["excluded"] += 1
            row["missed"] += launch_delta < 0
            row["avoided"] += launch_delta
        for key, value in gate.costs.items():
            rows[name + "_fees"][key] += value


def cohort(first, bits, shape=(3, 2, False), count=SAMPLES):
    floor, sub, tail, setup, summary = prepare(bits, *shape[:2])
    table, compile_cost = compile_table(floor, sub, tail)
    exact, prefix, dispatch = Exact(), Prefix(), Dispatch()
    exact.floor, prefix.table = floor, table
    dispatch.actions, dispatch.possible, extra = actions_for(table)
    exact.summary = prefix.summary = dispatch.summary = summary
    gates = dict(old=Whole(), exact=exact, prefix=prefix, dispatch=dispatch)
    names = tuple(gates)
    rows = {name + suffix: Counter() for name in names for suffix in ("", "_fees")}
    for number in range(first, first + count):
        try:
            trial(number, bits, shape, gates, rows)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
    print("first_seed", SEED + first, "count", count, "shape", shape, "rounds/hits", summary,
          "plain", rows["old"]["plain"], "floor", floor)
    print("setup", dict(sorted(setup.items())), "table", compile_cost, "actions", extra)
    compiled = setup.total() + compile_cost
    for name, fixed in zip(names, (0, setup.total(), compiled, compiled + extra)):
        c = rows[name]
        assert c["delta"] == sum(c[k] for k in ("fee", "build_extra", "search", "rewrite", "run"))
        assert c["missed"] == 0 and c["fee"] == rows[name + "_fees"].total()
        assert c["delta"] == rows["old"]["delta"] + c["fee"] - rows["old"]["fee"] - c["avoided"]
        net = c["delta"] + fixed
        print(name, "setup", fixed, *(f"{k}={c[k]}" for k in (
            "fee", "reject", "starts", "excluded", "missed", "avoided", "losing_starts",
            "fallback", "build_extra", "search", "rewrite", "run")),
            "total", c["plain"] + net, "delta", net, "free_pairs", net + c["free"],
            "stress", net + c["free"] + count * 2 * U.local_op(2))
    for gate in ("prefix", "dispatch"):
        print(gate, "fees", dict(sorted(rows[gate + "_fees"].items())), flush=True)
    return rows


def controls():
    # Chains, leaves, maximum depth, variants on either side, all three forms.
    def chain(n, value):
        t = value
        for i in range(n):
            t = ("add", 1, t) if i % 2 else ("mul", t, 2)
        return t

    count = 0
    for hits in (0, 25, 50, 100):
        bits = [False] * (100 - hits) + [True] * hits
        floor, sub, tail, _, summary = prepare(bits, 3, 2)
        table, _ = compile_table(floor, sub, tail)
        for t in (0, "i", chain(1, "x"), chain(2, 1), chain(3, "x"), chain(3, "i"),
                  ("add", chain(2, 0), chain(2, 0))):
            for form, suffix in ((0, None), (1, None), (2, 1), (2, "i"), (2, chain(2, "x"))):
                source = t, form, suffix
                baseline = plain(source, 2, bits)
                root = baseline[0]
                exact, prefix, dispatch = Exact(), Prefix(), Dispatch()
                dispatch.actions, dispatch.possible, _ = actions_for(table)
                dispatch.summary = summary
                exact.floor, prefix.table = floor, table
                exact.summary = prefix.summary = summary
                for gate in (exact, prefix, dispatch):
                    gate.clean = not mentions_i(root)
                a, b = [gate.route(source, 2, bits) for gate in (exact, prefix)]
                assert isinstance(dispatch.route(source, 2, bits)[1], dict) == isinstance(b[1], dict)
                assert (not isinstance(a[1], dict)) == (exact.clean and root.op_count() >= floor)
                if not isinstance(a[1], dict):
                    assert not isinstance(b[1], dict)
                if not isinstance(b[1], dict):
                    assert prefix.clean and root.op_count() > WORD
                    ref = groups(discover(root, *summary, grouped=True, position_check="cardinality"))
                    account(Counter(), baseline, b, prefix.costs.total(), 2, bits, ref)
                count += 1
    print("controls", count, "passed", flush=True)


if __name__ == "__main__":
    batches = {
        "anchor": (60_000, [True, False] * 50),
        "fresh": (120_000, [True, False] * 50),
        "holdout": (200_000, [True, False] * 50),
        "deeper": (140_000, [True, False] * 50, (4, 3, False)),
        "single": (160_000, [True, False] * 50, (3, 2, True)),
        "sparse": (120_000, [True, False, False, False] * 25),
        "all": (120_000, [True] * 100),
        "small": (120_000, [True, False] * 50, (3, 2, False), 100),
    }
    controls()
    for label in sys.argv[1:] or batches:
        print("batch", label)
        cohort(*batches[label])
