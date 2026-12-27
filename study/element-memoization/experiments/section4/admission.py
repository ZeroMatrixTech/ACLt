# SPDX-License-Identifier: Apache-2.0
"""Decide on the source, before constructing either E2 tree. No fitted cutoffs."""

from collections import Counter

from adjacent import LinkedConsecutive
from check import SEED, SAMPLES, Source, materialize
from construction import Plain, baseline_run
from discovery import U, WORD
from representation import evaluate
from templates import LinkedBuilder, align, search


class Gate:
    """Only explicit T+T with two operation children, and at most one outer op in U."""

    def __init__(self):
        self.costs = Counter()

    def decide(self, source):
        self.costs["transfer"] += 2 * WORD
        return self.route(source, None, None)

    def reject(self, source, x, bits):
        return False

    def eligible(self, source, x, bits):
        return self.invariant(source[0])

    def route(self, source, x, bits):
        c = self.costs
        c["dispatch"] += 1
        t, form, tail = source
        c["form"] += WORD + 1
        if not form:
            return self.reject(source, x, bits)
        c["root"] += WORD + 1
        if not isinstance(t, tuple):
            return self.reject(source, x, bits)
        c["children"] += U.local_op(2) + 1
        if not isinstance(t[1], tuple):
            return self.reject(source, x, bits)
        c["children"] += 1
        if not isinstance(t[2], tuple):
            return self.reject(source, x, bits)
        c["form"] += 1
        if form == 2:
            c["tail"] += WORD + 1
            if isinstance(tail, tuple):
                c["tail"] += U.local_op(2) + 1
                if isinstance(tail[1], tuple):
                    return self.reject(source, x, bits)
                c["tail"] += 1
                if isinstance(tail[2], tuple):
                    return self.reject(source, x, bits)
        return self.eligible(source, x, bits)


class Watch(Gate, Source):
    """Observe T's leaves while the common source producer already has their values."""

    def __init__(self):
        super().__init__()
        self.clean = True
        self.costs["init"] += WORD

    def leaf(self, rng):
        value = super().leaf(rng)
        self.costs["test_leaf"] += 1
        if value == "i":
            self.clean = False
            self.costs["mark"] += WORD
        return value

    def invariant(self, t):
        self.costs["read_flag"] += WORD
        return self.clean


class Inline(Watch):
    """Enter the chosen builder here. No Boolean is returned to another dispatcher."""

    def reject(self, source, x, bits):
        return plain(source, x, bits)

    def eligible(self, source, x, bits):
        self.costs["read_flag"] += WORD
        if self.clean:
            return launch(source, bits)
        return plain(source, x, bits)


class Scan(Gate):
    """No producer support. Include every source visit and short-circuit return."""

    def invariant(self, t):
        c = self.costs
        # The outer Boolean transfer is already in dispatch.
        c["visit"] += 1 + 1
        if not isinstance(t, tuple):
            c["leaf"] += WORD + 1
            return t != "i"
        c["read"] += U.local_op(2)
        c["child_return"] += 2 * WORD + 1
        if not self.invariant(t[1]):
            return False
        c["child_return"] += 2 * WORD
        return self.invariant(t[2])


def plain(source, x, bits, *, builder=Plain):
    b = builder()
    root = materialize(source, b)
    run = baseline_run(root, x, bits)
    total = b.common.total() + run["W_run"]
    # Previous optimistic sensitivity: no overhead for pairing adjacent requests.
    pairs, tail = divmod(b._next_occ, 2)
    free = total - b.common["counter"] + pairs * (2 * WORD + 2) + tail * (2 * WORD + 1)
    return root, run, total, free


def launch(source, bits):
    b = LinkedBuilder()
    t = LinkedConsecutive(b, True)
    root = b.finish(materialize(source, b, repeat=t.repeat))
    result = search(t, root, (len(bits), sum(bits)))
    prep = b.common.total() + b.costs.total() + t.build.total() + t.meta.total() + result.search
    return root, result, prep, t.build["mate_field"]


def trial(number, fixed, totals):
    watch, scan = Watch(), Scan()
    source, x, bits = watch.recipe(number)
    start = watch.decide(source)
    raw, value, trace = Source().recipe(number)
    other = scan.decide(raw)
    assert (source, x, bits, start) == (raw, value, trace, other)
    if fixed is not None:
        bits = fixed

    # Inline chooses and runs one path without access to the other two decisions.
    # Run the opposite control only afterwards, solely for the paired comparison.
    inline = Inline()
    task, arg, record = inline.recipe(number)
    assert (task, arg, record) == (raw, value, trace)
    selected = inline.route(task, arg, bits)
    assert inline.costs + Counter(transfer=2 * WORD) == watch.costs
    if start:
        launched = selected
        baseline = plain(raw, x, bits)
    else:
        baseline = selected
        launched = launch(raw, bits)
    original, base, total, free = baseline
    root, result, prep, fields = launched
    mapping = {}
    align(root, original, mapping)
    assert set(mapping) == set(range(len(mapping)))
    work, rw, plan = evaluate(root, x, bits, result, base)
    delta = prep + work + rw + plan - total
    if start and fixed is not None:
        assert not result.costs["fallback"] and result.chosen.region == "root"
    totals["plain"] += total
    totals["free_pairs"] += free
    totals["always_delta"] += delta
    totals["always_paid"] += delta < 0
    totals["started"] += start
    totals["started_delta"] += delta if start else 0
    totals["started_paid_before_gate"] += start and delta < 0
    totals["started_fallback"] += start and result.costs["fallback"]
    totals["skipped_paid"] += not start and delta < 0
    totals["skipped_saving"] += -delta if not start and delta < 0 else 0
    for name, gate in (("inline", inline), ("watch", watch), ("scan", scan)):
        fee = gate.costs.total()
        net = fee + (delta if start else 0)
        totals[name + "_fee"] += fee
        totals[name + "_reject_fee"] += 0 if start else fee
        totals[name + "_delta"] += net
        totals[name + "_paid"] += net < 0
        totals[name + "_combined"] += net + (total - free + fields * (WORD - 1) if start else 0)
        # Same gate on both sides of the launch/skip decision. On a skip
        # the optimistic direct path is available to the policy as well.
        totals[name + "_vs_free"] += net + (total - free if start else 0)
        totals[name + "_split"] += net + (fields * (WORD - 1) if start else 0)
        for key, n in gate.costs.items():
            totals[name + "." + key] += n


def cohort(start, fixed):
    totals = Counter()
    for number in range(start, start + SAMPLES):
        try:
            trial(number, fixed, totals)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
    print("first_seed", SEED + start, "count", SAMPLES,
          "trace", "generated" if fixed is None else "100 all taken")
    # Alternative deployment: per-task setup and read of (observer, receiver).
    registration = 2 * U.local_op(2) * SAMPLES
    print("per-task observer sensitivity", registration, "inline_delta", totals["inline_delta"] + registration,
          "watch_delta", totals["watch_delta"] + registration)
    for name in ("inline", "watch", "scan"):
        assert totals[name + "_delta"] == totals["started_delta"] + totals[name + "_fee"]
        print(name, {k: v for k, v in sorted(totals.items()) if k.startswith(name)})
    print("shared", {k: v for k, v in sorted(totals.items()) if not k.startswith(("inline", "watch", "scan"))},
          flush=True)
    return totals


def controls():
    t = ("add", ("add", "x", 1), ("mul", "x", 2))
    variable = ("mul", t, ("add", 1, "i"))
    for source, expected in (
        ((t, 0, None), False), ((1, 1, None), False),
        ((("add", t, 1), 1, None), False), ((variable, 1, None), False),
        ((t, 1, None), True), ((t, 2, "i"), True),
        ((t, 2, ("add", "i", 1)), True), ((t, 2, t), False),
    ):
        assert Scan().decide(source) == expected
    # Short trees may be admitted even when full costs exceed savings.
    source = t, 1, None
    bits = [True] * 100
    _, base, total, _ = plain(source, 3, bits)
    root, result, prep, _ = launch(source, bits)
    delta = prep + sum(evaluate(root, 3, bits, result, base)) - total
    assert delta > 0
    print("admitted small invariant, delta before gate", delta)


def branch_records():
    """Independent check of the selected path on the same held-out sources."""
    for label, bits in (("all", [True] * 100), ("one miss", [True] * 99 + [False]),
                        ("alternate", [True, False] * 50)):
        fees = launched = net = paid = 0
        for number in range(2 * SAMPLES, 3 * SAMPLES):
            gate = Inline()
            task, x, _ = gate.recipe(number)
            selected = gate.route(task, x, bits)
            fee = gate.costs.total()
            fees += fee
            # Inspect the test receipts only after dispatch. The rejected path
            # ran Plain, so its work cancels without a second execution.
            if isinstance(selected[1], dict):
                net += fee
                continue
            launched += 1
            root, result, prep, _ = selected
            _, baseline, original, _ = plain(task, x, bits)
            delta = prep + sum(evaluate(root, x, bits, result, baseline)) - original + fee
            net += delta
            paid += delta < 0
        print(label, "starts", launched, "fees", fees, "paid", paid, "delta", net, flush=True)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to enable checks")
    controls()
    previous = cohort(SAMPLES, [True] * 100)
    assert previous["always_delta"] == 8643384 and previous["always_paid"] == 2354
    cohort(2 * SAMPLES, [True] * 100)
    short = cohort(0, None)
    assert short["always_delta"] == 15850164


if __name__ == "__main__":
    main()
