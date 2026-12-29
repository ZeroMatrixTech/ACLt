# SPDX-License-Identifier: Apache-2.0
"""Same admission predicate, earlier exits in the source producer."""

import random
from collections import Counter

from admission import Inline, Scan, launch, plain
from check import SAMPLES, SEED, Source
from discovery import U, WORD
from representation import evaluate
from templates import align


class Early(Inline):
    """Use source operations while live. No lookahead at the repeat form or trace."""

    def __init__(self):
        # Delay the inherited watcher until T and its left child are operations.
        self.costs = Counter(dispatch=1)

    def inputs(self, rng, source, fixed):
        # As in Source.recipe. Keep a test receipt, never return an admission bit.
        x = rng.randint(-3, 3)
        trace = [bool(rng.getrandbits(1)) for _ in range(rng.randrange(13))]
        self.receipt = source, x, trace
        return x, trace if fixed is None else fixed

    def skip(self, rng, fixed, source):
        x, bits = self.inputs(rng, source, fixed)
        return plain(source, x, bits)

    def finish_plain(self, rng, fixed, t, outer_depth):
        # We still owe exactly the rest of the original source generation.
        form = rng.randrange(3)
        u = Source().tree(rng, outer_depth) if form == 2 else None
        return self.skip(rng, fixed, (t, form, u))

    def run(self, number, fixed, depth=3, outer_depth=2):
        rng = random.Random(SEED + number)
        c = self.costs
        # Open the two levels named in Gate.route. Charge each routing
        # decision, including tests at an existing producer branch.
        c["root_kind"] += 1
        if not depth or rng.randrange(4) == 0:
            return self.finish_plain(rng, fixed, Source.leaf(self, rng), outer_depth)
        op = rng.choice(("add", "mul"))
        c["left_kind"] += 1
        if depth == 1 or rng.randrange(4) == 0:
            a = Source.leaf(self, rng)
            b = Source().tree(rng, depth - 1)
            return self.finish_plain(rng, fixed, (op, a, b), outer_depth)

        self.clean = True
        c["init"] += WORD
        left = (rng.choice(("add", "mul")), self.tree(rng, depth - 2),
                self.tree(rng, depth - 2))
        c["right_kind"] += 1
        if rng.randrange(4) == 0:
            right = Source.leaf(self, rng)
            return self.finish_plain(rng, fixed, (op, left, right), outer_depth)
        right = (rng.choice(("add", "mul")), self.tree(rng, depth - 2),
                 self.tree(rng, depth - 2))
        t = op, left, right

        # The producer has just drawn form. No marker or tag is placed in the
        # output recipe for a later dispatcher to fetch.
        form = rng.randrange(3)
        c["form"] += 1
        if not form:
            return self.skip(rng, fixed, (t, form, None))
        c["form"] += 1
        u = Source().tree(rng, outer_depth) if form == 2 else None
        source = t, form, u
        c["read_test"] += WORD + 1
        if not self.clean:
            return self.skip(rng, fixed, source)
        c["tail_kind"] += 1
        if isinstance(u, tuple):
            c["tail_children"] += U.local_op(2) + 1
            if isinstance(u[1], tuple):
                return self.skip(rng, fixed, source)
            c["tail_children"] += 1
            if isinstance(u[2], tuple):
                return self.skip(rng, fixed, source)
        _, bits = self.inputs(rng, source, fixed)
        return launch(source, bits)


def check_one(number, fixed, counts):
    gate = Early()
    selected = gate.run(number, fixed)
    # Test-only controls. Inspect the selected receipt after the branch has run.
    source, x, trace = gate.receipt
    started = not isinstance(selected[1], dict)
    old = Inline()
    assert old.recipe(number) == gate.receipt
    assert Scan().decide(source) == started
    bits = trace if fixed is None else fixed
    previous = old.route(source, x, bits)
    assert (not isinstance(previous[1], dict)) == started
    if started:
        root, result, prep, fields = selected
        prior_root, prior_result, prior_prep, prior_fields = previous
        assert (prep, fields, result.costs, result.plans, result.chosen) == (
            prior_prep, prior_fields, prior_result.costs, prior_result.plans, prior_result.chosen)
        original, base, total, free = plain(source, x, bits)
        for body in (root, prior_root):
            mapping = {}
            align(body, original, mapping)
            assert set(mapping) == set(range(len(mapping)))
        work = evaluate(root, x, bits, result, base)
        assert work == evaluate(prior_root, x, bits, prior_result, base)
        delta = prep + sum(work) - total
        counts["fallback"] += result.costs["fallback"]
        counts["split"] += fields * (WORD - 1)
        counts["free"] += total - free
    else:
        # Both routes executed Plain. Its whole ledger is the baseline.
        assert previous == selected
        _, _, total, free = selected
        delta = 0

    counts["plain"] += total
    counts["starts"] += started
    counts["before_gate"] += delta
    for name, path in (("inline", old), ("early", gate)):
        fee = path.costs.total()
        counts[name + "_fee"] += fee
        counts[name + "_reject"] += 0 if started else fee
        counts[name + "_paid"] += delta + fee < 0
        counts[name + "_delta"] += delta + fee
    for k, v in gate.costs.items():
        counts["fee." + k] += v


def cohort(start, fixed, label):
    c = Counter()
    for number in range(start, start + SAMPLES):
        try:
            check_one(number, fixed, c)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
    print("first_seed", SEED + start, "count", SAMPLES, "record", label)
    print("plain", c["plain"], "starts", c["starts"], "fallback", c["fallback"],
          "before_gate", c["before_gate"])
    for name in ("inline", "early"):
        delta = c[name + "_delta"]
        assert delta == c["before_gate"] + c[name + "_fee"]
        print(name, "fee", c[name + "_fee"], "rejected", c[name + "_reject"],
              "paid", c[name + "_paid"], "total", c["plain"] + delta, "delta", delta)
    print("early breakdown", {k: c[k] for k in sorted(c) if k.startswith("fee.")})
    delta = c["early_delta"]
    registration = 2 * U.local_op(2) * SAMPLES
    print("sensitivity delta free_pairs", delta + c["free"],
          "separate_write", delta + c["split"], "both", delta + c["split"] + c["free"],
          "per_task_observer", delta + registration,
          "all_three", delta + c["split"] + c["free"] + registration, flush=True)
    return c


def controls():
    # Cross-check other source depths, including a leaf-only main expression,
    # against the untouched recursive source and the independent scan.
    for depth in range(6):
        for outer in range(4):
            for number in range(100):
                rng = random.Random(SEED + number)
                t = Source().tree(rng, depth)
                form = rng.randrange(3)
                tail = Source().tree(rng, outer) if form == 2 else None
                arg = rng.randint(-3, 3)
                trace = [bool(rng.getrandbits(1)) for _ in range(rng.randrange(13))]
                source = t, form, tail
                gate = Early()
                result = gate.run(number, [], depth, outer)
                assert gate.receipt == (source, arg, trace)
                assert Scan().decide(source) == (not isinstance(result[1], dict))
    print("source and decisions matched 2400 depth controls", flush=True)


def reasons():
    """Classify the first rejection after dispatch, outside the measured path."""
    groups = {}
    for number in range(3 * SAMPLES, 4 * SAMPLES):
        gate, old = Early(), Inline()
        # The predicate is independent of the record. Use zero rounds for this
        # fee-only audit, then cross-check the sums against the 100-round log.
        chosen = gate.run(number, [])
        source, x, _ = old.recipe(number)
        prior = old.route(source, x, [])
        assert type(chosen[1]) is type(prior[1])
        if not isinstance(chosen[1], dict):
            continue
        t, form, _ = source
        if not isinstance(t, tuple):
            reason = "root"
        elif not isinstance(t[1], tuple):
            reason = "left"
        elif not isinstance(t[2], tuple):
            reason = "right"
        elif not form:
            reason = "single"
        else:
            reason = "tail" if gate.clean else "binding"
        a, b = old.costs.total(), gate.costs.total()
        c = groups.setdefault(reason, Counter())
        c["rejected"] += 1
        c["inline"] += a
        c["early"] += b
        c["cheaper"] += b < a
        c["costlier"] += b > a
        c["equal"] += b == a
    for reason in sorted(groups):
        print(reason, dict(groups[reason]))
    print("total", dict(sum(groups.values(), Counter())))


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    controls()
    for group, expected in ((1, -67726), (2, -64548), (3, None)):
        c = cohort(group * SAMPLES, [True] * 100, "all")
        if expected is not None:
            assert c["inline_delta"] == expected
    for bits, label in (([True] * 99 + [False], "one_miss"), ([True, False] * 50, "alternate")):
        other = cohort(3 * SAMPLES, bits, label)
        for key in ("starts", "early_fee", "early_reject", "inline_fee", "inline_reject"):
            assert other[key] == c[key]
    short = cohort(0, None, "generated")
    assert short["inline_delta"] == 1366783


if __name__ == "__main__":
    main()
