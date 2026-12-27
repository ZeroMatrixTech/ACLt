# SPDX-License-Identifier: Apache-2.0
"""Decide before the first draw. Fixed literal chains, never a sample of the batch."""

import sys
from collections import Counter

from admission import plain
from batch import (ALT, DEFAULT, MIN_WATCH, TABLE_WORK, THIRTY, Route, after_scan,
                   decide, paired as shared_trial, recipe)
from binding import EXTRA_SETUP
from check import SAMPLES, SEED, Source
from closing import BIND, HANDOFF, WRITE, Closed
from discovery import U, WORD
from producer import PAIR
from stack import SINGLE, paired
from targets import by_minimum


# Direct costs of Closing.complete before handing off (position, size,
# input test, hits, arithmetic). Verify against actual starts in checks().
CLOSE = WORD + 2 + WORD + 1 + 2 * WORD + 8
INSTALL = EXTRA_SETUP["tagged"] + BIND


def chain(shape, suffix, c):
    """Describe a literal comb of the declared T depth, once or repeated.

    Price the existing Closed arm, conditional on getting through the prefix
    table. No truth claim about a random draw or the availability of that arm.
    """
    depth, outer, single = shape
    c["form"] += U.local_op(3) + WORD + 1
    # Dispatch/root, child hits, kinds, cut, inspect and admit on a mixed arm.
    fee = 2 * depth + (2 + 2 + WORD + 1 + 1 + 1)
    c["producer"] += 2
    if single:
        ops = depth
        fee += WORD + U.local_op(2) + 3  # read child and inspect grandchildren
        c["producer"] += 1
    else:
        ops = 2 * depth + 1
        c["form"] += 3
        if suffix:
            ops += outer + 1
            fee += 2 * outer + 1
            c["producer"] += 5
    return price(ops, fee, c)


def fork(shape, suffix, c):
    """Alternate T with a comb in both children. No optional U."""
    depth, _, single = shape
    c["form"] += U.local_op(3) + WORD + 1
    t = 2 * depth - 1
    # Dispatch/root, child hits, kinds, cut, admit. No mixed-arm inspection.
    fee = 2 * t + (2 + 2 + WORD + 1 + 1)
    c["producer"] += 4
    if not single:
        t = 2 * t + 1
        c["form"] += 2
    return price(t, fee, c)


def price(ops, fee, c):
    # Count the guards on the unfolded nodes, including the root. One
    # empty input set. All literal leaves, so there are no var updates.
    nodes = 2 * ops + 1
    guard = WORD + nodes * (WORD + 1 + WORD + 1 + WORD) + WORD + 1
    fixed = fee + guard + WORD + CLOSE + HANDOFF + WRITE + WORD + ops + WORD
    c["chain_bill"] += 2 + 4 + 8
    c["rate"] += 1
    return fixed, ops - WORD


def before(count, bits, shape, *, suffix=False, probe=chain, factory=Closed, install=INSTALL):
    """Only count, common record and declared grammar. No seed, task or log."""
    depth, outer, _ = shape
    assert depth >= 2 and outer >= 0
    c = Counter(route=1, lengths=2 * WORD, budget=1 + 3 + 1)
    budget = count * MIN_WATCH
    scan = WORD + len(bits) * (WORD + 2) + 1 + 2 * U.local_op(2)
    if budget < scan:
        return Route("plain-small", c, None)
    # This experiment targets table dispatch only. The old policy can still
    # select SharedWhole here, so also measure its forgone savings.
    c["table_test"] += WORD + 2
    if budget < scan + TABLE_WORK:
        return Route("no-table", c, None)
    fixed, rate = probe(shape, suffix, c)
    c["maximum"] += 2
    if len(bits) * rate <= fixed:
        return Route("no-headroom", c, None)
    c["record"] += scan
    summary = len(bits), sum(bits)
    # Preserve the two words across the scan and consume the hit count.
    c["chain_test"] += 2 * U.local_op(2) + WORD + 2
    if summary[1] * rate <= fixed:
        return Route("no-margin", c, None)
    # The existing route can still decline. Do not scan or install twice.
    c["resume"] += 1 + WORD + 1  # transfer, read and test returned route
    r = after_scan(shape, summary, budget, scan, c, base_only=False, builder=by_minimum)
    if r.path == "dispatch":
        c["install"] += install
        return Route("dispatch", c, factory(r.gate))
    return r


def decisions(count, shape, bits):
    return {name: before(count, bits, shape, suffix=flag)
            for name, flag in (("spine", False), ("tail", True))}


def key(g):
    return g.summary, g.possible, g.zero, g.one, g.two


NAMES = ("fixed", "minimum", "tagged", "closed", "pop", "reduce")


def compare(numbers, shape, bits, *, extra=False, stack_audit=None):
    count = len(numbers)
    plans = decisions(count, shape, bits)
    if extra:
        plans["fork"] = before(count, bits, shape, probe=fork)
    control = decide(count, bits, shape, base_only=False, builder=by_minimum)
    # Identical approved plans use one actual Closed execution. Skips use
    # the actual Plain control. Setup is charged separately to every choice.
    gate = None
    for p in plans.values():
        if p.gate is not None:
            assert p.path == control.path == "dispatch"
            assert type(p.gate) is Closed and key(p.gate) == key(control.gate)
            gate = p.gate
    if control.path == "dispatch":
        bills, rows, _ = paired(numbers, shape, bits, closed_gate=gate, stack_audit=stack_audit)
        base = rows["closed"]
        net = {k: bills[k] + rows[k]["delta"] for k in NAMES}
    else:
        assert gate is None
        # The old policies have identical non-table arms.
        fixed = decide(count, bits, shape, base_only=False)
        assert fixed.path == control.path and fixed.costs == control.costs
        base = Counter()
        if control.gate is None:
            for number in numbers:
                source, x, _ = recipe(number, shape, Source(), None)
                base["plain"] += plain(source, x, bits)[2]
        else:
            assert control.path == "whole"
            rows = dict(whole=base, plain=Counter())
            for number in numbers:
                shared_trial(number, bits, shape, None, {"whole": control.gate}, rows)
            assert base["plain"] == rows["plain"]["plain"]
        net = dict.fromkeys(NAMES, control.costs.total() + base["delta"])
    for name, p in plans.items():
        enabled = p.gate is not None
        net[name] = p.costs.total() + (base["delta"] if enabled else 0)
        if enabled:
            assert p.costs.total() - bills["closed"] == sum(
                p.costs[k] for k in ("table_test", "form", "producer", "chain_bill", "rate",
                                      "maximum", "chain_test", "resume"))
    return plans, control.path, base, net


def cohort(first, shape, bits, count=SAMPLES, *, extra=False):
    plans, path, base, net = compare(range(first, first + count), shape, bits, extra=extra)
    print("first", first, "seed", SEED + first, "count", count, "shape", *shape,
          "hits", sum(bits), "plain", base["plain"], "path", path,
          "starts", base["starts"], "free", base["free"],
          *(f"{k}={v}" for k, v in net.items()))
    for name, p in plans.items():
        enabled = p.gate is not None
        free = net[name] + (base["free"] if enabled else 0)
        print(name, p.path, "setup", p.costs.total(), "total", base["plain"] + net[name],
              "free_pairs", free, "stress", free + (PAIR * count if enabled else 0),
              "vs_closed", net[name] - net["closed"],
              "missed", 0 if enabled else max(0, -net["closed"]), flush=True)


DEEP = (4, 3, False)
TALL = (4, 2, True)
FULL = [True] * 100
FRESH = dict(mix=(820_000, DEFAULT, ALT), single=(840_000, SINGLE, ALT),
             deep=(860_000, DEEP, ALT), tall=(880_000, TALL, ALT),
             sparse=(900_000, DEFAULT, THIRTY), single_full=(920_000, SINGLE, FULL),
             full=(940_000, DEFAULT, FULL))


def grid():
    # Keep the draws fixed within each shape. Vary only the shared record.
    for j, shape in enumerate((DEFAULT, SINGLE, DEEP, TALL, (2, 1, False), (5, 4, False))):
        for hits in (0, 20, 25, 30, 35, 40, 45, 50, 60, 75, 100):
            bits = ALT if hits == 50 else [True] * hits + [False] * (100 - hits)
            cohort(960_000 + j * 1000, shape, bits, 512)


def short():
    for j, shape in enumerate((DEFAULT, SINGLE, DEEP, TALL)):
        for count in (1, 32, 64, 100, 113, 114, 128, 256, 512):
            cohort(970_000 + j * 1000, shape, ALT, count)
    for j in range(20):
        first = 980_000 + j * (128 + 256)
        cohort(first, DEFAULT, ALT, 128)
        cohort(first + 128, DEFAULT, ALT, 256)


def challenge():
    # Exploratory after finding a missed all-hit batch. Test all shapes and
    # records without selecting between rules based on the observed bills.
    for j, shape in enumerate((DEFAULT, SINGLE, DEEP, TALL)):
        for hits in (30, 50, 75, 100):
            bits = ALT if hits == 50 else [True] * hits + [False] * (100 - hits)
            cohort(1_000_000 + j * 2_000, shape, bits, 1024, extra=True)


def archive():
    """Sensitivity on prior outputs only. Freeze all actions before reading logs."""
    from pathlib import Path
    from stack import BATCHES
    planned = {label: decisions(SAMPLES, shape, bits)
               for label, (_, shape, bits) in BATCHES.items()}
    for label, (first, shape, bits) in BATCHES.items():
        route = decide(SAMPLES, bits, shape, base_only=False, builder=by_minimum)
        assert route.path == "dispatch"
        for p in planned[label].values():
            assert p.gate is None or key(p.gate) == key(route.gate)
    seen = set()
    for part in ("", "-prior", "-more", "-reserve", "-new", "-single", "-shifts"):
        lines = Path(__file__).with_name("stack" + part + ".log").read_text().splitlines()
        for i in range(0, len(lines), 10):
            label = lines[i].split()[1]
            first, shape, bits = BATCHES[label]
            assert label not in seen and lines[i + 1].startswith(
                f"first {first} seed {SEED+first} count {SAMPLES} shape {shape} "
                f"record {len(bits)} {sum(bits)} ")
            seen.add(label)
            closed = lines[i + 5].split()
            assert closed[0] == "closed"
            original = int(closed[closed.index("net") + 1])
            variable = original - int(closed[2])
            print(label, first, "closed", original,
                  *(f"{name}={plan.costs.total() + (variable if plan.gate else 0)}"
                    for name, plan in planned[label].items()))
    assert seen == set(planned)


def checks():
    from unittest.mock import patch

    class Record:
        def __init__(self, bits):
            self.bits, self.scans = bits, 0

        def __len__(self):
            return len(self.bits)

        def __iter__(self):
            self.scans += 1
            assert self.scans == 1
            return iter(self.bits)

    # No calls to the task generator before dispatch. Include the old
    # table / Whole cutoff and the no-scan arm.
    with patch("random.Random", side_effect=AssertionError):
        for count, shape, bits, path in (
            (32, DEFAULT, ALT, "plain-small"), (113, DEFAULT, ALT, "no-table"),
            (114, DEFAULT, ALT, "dispatch"), (SAMPLES, SINGLE, FULL, "no-headroom"),
            (SAMPLES, DEFAULT, THIRTY, "no-margin"), (SAMPLES, TALL, ALT, "no-margin"),
        ):
            record = Record(bits)
            p = before(count, record, shape)
            assert p.path == path and record.scans == int(bool(p.costs["record"]))
            print(path, count, shape, sum(bits), "reads", record.scans, "setup", p.costs.total(),
                  sorted(p.costs.items()))

    # Force exact draws for the probes. Sum the actual operations, including
    # failed forecasts, with no pricing information passed to the generator.
    class Forced:
        def __init__(self, seed):
            self.draws = iter(draws)

        def randrange(self, n):
            if n == 4:
                return next(self.draws)
            assert n in (3, 13)
            return form if n == 3 else 0

        def choice(self, choices):
            return "add" if choices == ("add", "mul") else choices[leaf]

        def randint(self, a, b):
            return 1

    def comb(d):
        if not d:
            return []
        return [1] + comb(d - 1) + ([0] if d > 1 else [])

    counts = Counter()
    leaf = 4  # literal 1
    with patch("random.Random", Forced):
        for shape in (DEFAULT, SINGLE, DEEP, TALL, (2, 0, False), (5, 4, False)):
            d, u, single = shape
            for probe, suffix in ((chain, False), (chain, True), (fork, False)):
                fixed, rate = probe(shape, suffix, Counter())
                draws = [1] + 2 * comb(d - 1) if probe is fork else comb(d)
                form = 0 if single else 2 if suffix else 1
                if form == 2:
                    draws += comb(u)
                for hits in range(101):
                    bits = [True] * hits + [False] * (100 - hits)
                    plan = before(SAMPLES, bits, shape, suffix=suffix, probe=probe)
                    old = decide(SAMPLES, bits, shape, base_only=False, builder=by_minimum)
                    assert bool(plan.gate) == (hits * rate > fixed and old.path == "dispatch")
                    if old.gate is None:
                        continue
                    g = Closed(old.gate)
                    root, b, *out = g.run(0, bits, shape)
                    if isinstance(b, dict):
                        counts["rejected"] += 1
                        continue
                    assert not b.search["fallback"]
                    src, x, _ = g.receipt
                    values, work, rw, planning, _ = out[0]
                    _, base, total, _ = plain(src, x, bits)
                    assert sum(values) == base["acc"]
                    actual = (g.costs.total() + b.common.total() + b.costs.total() + b.meta.total()
                              + b.search.total() + work + rw + planning - total)
                    assert actual == fixed - hits * rate, (shape, form, hits, actual, fixed, rate)
                    counts["priced"] += 1
                    counts["tie"] += actual == 0
        print("probe checks", sorted(counts.items()))
        # Same shape, count and record, opposite outcomes for the very same rule.
        form, draws = 2, [1] * 10
        for leaf in (4, 1):
            plans, _, base, net = compare(range(128), DEFAULT, ALT, extra=True)
            assert all(p.gate for p in plans.values())
            assert (net["spine"] < 0) == (leaf == 4)
            print("full trees", Source().leaf(Forced(0)), "starts", base["starts"], "net", net)
    for shape in (DEFAULT, SINGLE, DEEP, TALL):
        numbers = range(1_050_000, 1_050_128)
        _, path, base, net = compare(numbers, shape, ALT, extra=True)
        for changes, bits in ((numbers[::-1], ALT), (numbers, sorted(ALT))):
            assert compare(changes, shape, bits, extra=True)[1:] == (path, base, net)
        print("reverse and clustered matched", shape)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    for label in sys.argv[1:] or FRESH:
        print("batch", label)
        if label == "checks":
            checks()
        elif label == "archive":
            archive()
        elif label == "challenge":
            challenge()
        elif label == "contrast":
            for bits in (ALT, FULL):
                cohort(1_020_000, SINGLE, bits, extra=True)
        elif label == "grid":
            grid()
        elif label == "short":
            short()
        else:
            cohort(*FRESH[label])
