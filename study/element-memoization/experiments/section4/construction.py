# SPDX-License-Identifier: Apache-2.0
"""Cold, paired E2 construction. No solver gets a prebuilt tree or free index."""

from collections import Counter

from check import SEED, SAMPLES, mixed_body, sample
from discovery import E2, U, WORD, _build_index, _register, _score, replay


class Plain(E2["ASTBuilder"]):
    """Same E2 allocation, position counter and expression fields on all paths."""

    def __init__(self):
        super().__init__()
        self.common = Counter(counter_init=WORD)

    def _new(self, op, val=None, args=()):
        self.common["counter"] += WORD + 1 + WORD
        self.common["nodes"] += U.local_op(2 + (len(args) or 1))
        return super()._new(op, val, args)


class Inline(Plain):
    """Private generator interface. Each completed subtree returns a record.

    With checks enabled, consuming a record invalidates its ownership field.
    No allocation of a second AST, global position map, or final tree scan.
    """

    def __init__(self, checked):
        super().__init__()
        self.checked = checked
        self.costs = Counter()
        self.keys, self.groups = {}, {}

    def take(self, record):
        self.costs["return_read"] += U.local_op(5 if self.checked else 4)
        if self.checked:
            self.costs["owner_test"] += 1
            if record[2] is not self:
                raise ValueError("foreign or already consumed subtree")
            self.costs["owner_clear"] += WORD
            record[2] = None
        return record

    def _new(self, op, val=None, args=()):
        self.costs["dispatch"] += 1
        children = ()
        if args:
            left, right = self.take(args[0]), self.take(args[1])
            args = (left[0], right[0])
            children = (left[1], right[1])
        node = super()._new(op, val, args)
        info = _register(node, children, self.keys, self.groups, None, self.costs, construction=True)
        record = [node, info, self] if self.checked else [node, info]
        self.costs["return_write"] += U.local_op(5 if self.checked else 4)
        return record

    def finish(self, root):
        record = self.take(root)
        self.costs["node_count"] += WORD
        count = self._next_occ
        if self.checked:
            self.costs["coverage"] += 3  # multiply, add, compare
            if 2 * record[1][2] + 1 != count:
                raise ValueError("unconsumed subtree")
        return record[0], (None, self.groups, count)


def identity(result):
    p = result.chosen
    if not p:
        return None
    return (frozenset(result.groups[p.sid].positions), p.region, p.timing)


def groups(result):
    # Class numbers can differ between creation order and postorder.
    return {frozenset(g.positions): (g.inputs, g.sigma) for g in result.groups.values()}


def build(mode, number, trace, summary=None):
    builder = Plain() if mode in ("plain", "post") else Inline(mode == "checked")
    if number is None:
        root, _, _ = mixed_body(builder)
        x = 3
    else:
        root, x, trace = sample(number, builder)
    if mode == "plain":
        return root, x, trace, builder.common, None
    if mode == "post":
        costs = Counter()
        index = _build_index(root, costs, grouped=True, position_check="cardinality",
                             construction=True)
    else:
        root, index = builder.finish(root)
        costs = builder.costs
    accounting = "cardinality" if mode == "post" else "generated"
    result = _score(*index, *summary, costs, accounting, stop_on_first=True, reverse=True)
    return root, x, trace, builder.common, result


def baseline_run(body, x, trace):
    return E2["run_loop_task"](body, x, len(trace), trace.__getitem__, "baseline", U,
                               dict(selected_sid=None, selected_expr=None, occ_sid={}))


def compare(number=None, trace=None):
    original, x, trace, common, _ = build("plain", number, trace)
    # The experiment supplies the same prior record summary as positions.py.
    summary = len(trace), sum(trace)
    base = baseline_run(original, x, trace)
    baseline = common.total() + base["W_run"]
    if number is None:
        print("N", len(trace), "hits", sum(trace), "x", x, "acc", base["acc"],
              "plain", common.total(), base["W_run"], baseline)
        if len(trace) == sum(trace) == 100:
            print("common", dict(common))
    runs = {}
    for mode in ("post", "inline", "checked"):
        body, value, bits, construction, result = build(mode, number, trace, summary)
        assert (body, value, bits, construction) == (original, x, trace, common)
        if mode == "post":
            reference = result
        else:
            assert groups(result) == groups(reference)
            assert identity(result) == identity(reference)
        p = result.chosen
        if p:
            values, work, rw, planning, _ = replay(body, x, trace, result, p)
            assert sum(values) == base["acc"]
            assert (work - base["W_run"], rw, planning) == (p.run_delta, p.rewrite, p.planning)
        else:
            unmodified = baseline_run(body, value, bits)
            assert unmodified["acc"] == base["acc"]
            work, rw, planning = unmodified["W_run"], 0, 0
        total = construction.total() + result.search + rw + planning + work
        delta = total - baseline
        assert delta == result.search + (p.adopt if p else 0)
        runs[mode] = (result.search, delta, p is not None)
        if number is None:
            print(mode, construction.total(), result.search, rw, planning, work, total, delta)
            if len(trace) == sum(trace) == 100:
                assert identity(result) == (frozenset([30, 61]), "loop", "entry")
                print("index and search", dict(result.costs))
    return runs


def invalid():
    for name in ("reuse", "foreign", "discard"):
        b = Inline(True)
        child = b.var("i")
        try:
            if name == "reuse":
                b.add(child, child)
            elif name == "foreign":
                b.mul(child, Inline(True).const(1))
            else:
                b.finish(b.const(1))
        except ValueError as exc:
            print("rejected", name, str(exc))
        else:
            raise AssertionError(name)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    invalid()
    print("mode common index_and_search rewrite plan run total delta")
    for n in (0, 100, 199, 200, 207, 208, 236, 237):
        runs = compare(trace=[True] * n)
        if n == 0:
            assert all(not selected and delta == extra for extra, delta, selected in runs.values())
        if n == 100:
            assert [runs[m][1] for m in ("post", "inline", "checked")] == [964, 894, 1232]
        for mode, threshold in (("post", 208), ("inline", 200), ("checked", 237)):
            assert (runs[mode][1] < 0) == (n >= threshold)
    compare(trace=[True, False] * 50)
    totals = Counter()
    for number in range(SAMPLES):
        try:
            runs = compare(number)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
        for mode, (extra, delta, chosen) in runs.items():
            totals[mode + "_index_search"] += extra
            totals[mode + "_delta"] += delta
            totals[mode + "_chosen"] += int(chosen)
            totals[mode + "_paid"] += int(delta < 0)
    print("paired samples", SAMPLES, "seed", SEED)
    for name in sorted(totals):
        print(name, totals[name])


if __name__ == "__main__":
    main()
