# SPDX-License-Identifier: Apache-2.0
"""Decide once, before seeing the first program. Run with assertions enabled."""

import random
import sys
from collections import Counter
from dataclasses import dataclass

from admission import plain
from check import SAMPLES, SEED, Source
from construction import groups
from discovery import U, WORD, _score, discover
from parent import Whole, account
from preflight import Dispatch, Receipt, actions_for, compile_table, prepare


@dataclass
class Size:
    """Only _score reads this stub. Never give it to the rewriter."""
    sigma: int
    positions = (0,)
    inputs = frozenset()


def quote(ops, summary, c):
    """Quote a literal whole-root entry. None if entry isn't selected."""
    n = 2 * ops + 1
    # Same single-position entry as parent.singleton. Bill scoring and the
    # counters that supply the quote, not an imaginary execution or rewrite.
    c["describe"] += 2 * U.local_op(3) + 2 + U.local_op(3) + U.local_op(2)
    result = score_literal({0: Size(ops)}, n, summary, Receipt({}), c)
    return bill_literal(n, result, c)


def score_literal(groups, n, summary, meter, c):
    result = _score(None, groups, n, *summary, meter, "generated",
                    stop_on_first=True, reverse=True)
    c["score"] += result.search + meter.work + (WORD + 2) * len(meter) + 1
    return result


def bill_literal(n, result, c):
    c["test"] += WORD + 1 + 2 * WORD
    if result.chosen is None:
        return None
    # Pending: set creation, insert/type/lookup/remove per node, final empty test.
    # Observe: empty input set, no var calls. Common node allocation cancels.
    guard = WORD + n * (WORD + 1 + WORD + 1 + WORD) + WORD + 1
    # Fixed receipt fields from Whole.prepare_root and singleton outside _score.
    prefix = singleton_prefix()
    c["bill"] += 4 + 2 * WORD + 4
    return guard + WORD + prefix + result.search + result.chosen.adopt


def singleton_prefix():
    return 2 * WORD + 2 + 4 + WORD + U.local_op(2) + WORD + U.local_op(4) + U.local_op(2) + 1


def full_fee(leaves):
    # Full T with both children binary. No marks, no third-level inspection.
    return WORD + 1 + leaves + WORD + 1 + 1 + U.local_op(2) + 2 + U.local_op(3) + 1 + 1


# Mechanical charges of the existing two fixed-size table builders, checked below.
TABLE_WORK = 140 + 249
# Even a single generated leaf pays init, dispatch, leaf test and read/test.
MIN_WATCH = WORD + 1 + 1 + WORD + 1


class SharedWhole(Whole):
    def __init__(self, summary):
        super().__init__()
        self.summary = summary

    def record_summary(self, bits):
        return self.summary


@dataclass
class Route:
    path: str
    costs: Counter
    gate: Whole | None


def build_dispatch(floor, sub, tail, summary, costs):
    table, first = compile_table(floor, sub, tail)
    gate = Dispatch()
    gate.actions, gate.possible, second = actions_for(table)
    gate.summary = summary
    assert first + second == TABLE_WORK
    costs["tables"] += first + second
    return Route("dispatch", costs, gate)


def previous(bits, shape):
    floor, sub, tail, costs, summary = prepare(bits, *shape[:2])
    return build_dispatch(floor, sub, tail, summary, costs)


def decide(count, bits, shape, *, base_only, builder=build_dispatch, pricer=None, _record=None):
    """Two fixed policies. No samples, seed, observed win rate or search results."""
    depth, outer, single = shape
    assert depth >= 2 and outer >= 0
    # Implementation policy, not a bound on achievable savings. Compare just
    # the fixed shared expenses with the unavoidable per-task observation work.
    c = Counter(route=1, lengths=2 * WORD, budget=1 + 3 + 1)
    budget = count * MIN_WATCH
    scan = WORD + len(bits) * (WORD + 2) + 1 + 2 * U.local_op(2)
    if budget < scan:
        return Route("plain-small", c, None)
    if _record is None:
        c["record"] += scan
        summary = len(bits), sum(bits)
    else:
        # Keep the old scan allowance in both policy checks, irrespective of
        # how this batch obtained its summary. Only charge work actually done.
        summary = _record._summary(bits, c, scan)
    return after_scan(shape, summary, budget, scan, c, base_only=base_only, builder=builder,
                      pricer=pricer)


class BatchSearch:
    """Optional strategy that owns the full quote and ordered candidate loop."""

    def search(self, ops, leaves, depth, outer, summary, budget, scan, builder, c):
        raise NotImplementedError


def after_scan(shape, summary, budget, scan, c, *, base_only, builder, pricer=None):
    """Resume with the common record already scanned and charged once."""
    depth, outer, single = shape
    c["shape"] += 2 * WORD + 2 + 2
    leaves = 1 << depth
    ops = leaves - 1
    if not (single or base_only):
        c["outer"] += WORD + 1 + 1 + 4
        suffix = 1 << outer
        leaves += suffix
        ops = 2 * ops + 2 + suffix - 1
    if isinstance(pricer, BatchSearch):
        return pricer.search(ops, leaves, depth, outer, summary, budget, scan, builder, c)
    price_of = quote if pricer is None else pricer
    price = price_of(ops, summary, c)
    c["compare"] += 1
    if price is None:
        return Route("plain-entry", c, None)
    c["compare"] += 3
    if price + full_fee(leaves) >= 0:
        return Route("plain-price", c, None)
    c["fixed"] += WORD + 2
    if budget < scan + TABLE_WORK:
        return Route("whole", c, SharedWhole(summary))
    # Find the same first qualifying literal size as the chain probe without
    # generating chains. Reuse the already paid witness when reaching its size.
    c["limits"] += 2 * WORD + 5
    sub = (1 << (depth - 1)) - 1
    tail = (1 << outer) - 1
    for size in range(WORD + 1, ops + 1):
        c["next"] += 2 + 1
        candidate = price if size == ops else price_of(size, summary, c)
        c["select"] += 2
        if candidate is not None and candidate < 0:
            c["publish"] += WORD + 2 * U.local_op(2)
            return builder(size, sub, tail, summary, c)
    raise AssertionError("paid witness missing from scan")


class Full:
    """Supply the producer's draws for a full tree with a fixed leaf value."""

    def __init__(self, value):
        self.value = value

    def randrange(self, n):
        assert n == 4
        return 2

    def choice(self, values):
        return "add" if values == ("add", "mul") else self.value


def recipe(number, shape, generator, forced):
    depth, outer, single = shape
    if forced is not None:
        return (generator.tree(forced, depth), 2, generator.tree(forced, outer)), 1, []
    rng = random.Random(SEED + number)
    t = generator.tree(rng, depth)
    form = 0 if single else rng.randrange(3)
    tail = generator.tree(rng, outer) if form == 2 else None
    x = rng.randint(-3, 3)
    trace = [bool(rng.getrandbits(1)) for _ in range(rng.randrange(13))]
    return (t, form, tail), x, trace


def paired(number, bits, shape, forced, gates, rows):
    source, x, trace = recipe(number, shape, Source(), forced)
    if shape == DEFAULT and forced is None:
        assert (source, x, trace) == Source().recipe(number)
    baseline = plain(source, x, bits)
    original, _, total, _ = baseline
    rows["plain"]["plain"] += total
    reference = None
    for name, gate in gates.items():
        gate.clean = True
        gate.costs = Counter(init=WORD, dispatch=1)
        drawn, arg, record = recipe(number, shape, gate, forced)
        assert (drawn, arg, record) == (source, x, trace)
        selected = gate.route(drawn, arg, bits)
        fee = gate.costs.total()
        started = not isinstance(selected[1], dict)
        if started and reference is None:
            reference = groups(discover(original, len(bits), sum(bits), grouped=True,
                                        position_check="cardinality"))
        row = rows[name]
        diff = account(row, baseline, selected, fee, x, bits, reference)
        if started and diff < fee:
            row["win_after_gate"] += 1
        if diff < 0:
            row["win_with_gate"] += 1
            row["gross"] -= diff


def cohort(first, count, bits, shape, forced=None):
    # All choices precede the first draw. Share a replay only for identical paths.
    routes = {
        "previous": previous(bits, shape),
        "largest": decide(count, bits, shape, base_only=False),
        "base": decide(count, bits, shape, base_only=True),
    }
    gates = {}
    for route in routes.values():
        if route.gate is None:
            continue
        if route.path in gates:
            ref = gates[route.path]
            assert type(ref) is type(route.gate)
            if isinstance(ref, Dispatch):
                assert route.gate.actions == ref.actions and route.gate.possible == ref.possible
            assert route.gate.summary == ref.summary
        else:
            gates[route.path] = route.gate
    rows = {name: Counter() for name in ("plain", *gates)}
    for number in range(first, first + count):
        try:
            paired(number, bits, shape, forced, gates, rows)
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
    total = rows["plain"]["plain"]
    print("first_seed", SEED + first if forced is None else "forced", "count", count,
          "shape", shape, "record", len(bits), sum(bits), "plain", total)
    for name, c in rows.items():
        assert c["plain"] == total
        assert c["delta"] == sum(c[k] for k in ("fee", "build_extra", "search", "rewrite", "run"))
        if name != "plain":
            print(name, *(f"{k}={c[k]}" for k in ("starts", "fee", "build_extra", "search",
                  "rewrite", "run", "fallback", "win_after_gate", "win_with_gate", "gross")))
    for name, route in routes.items():
        c = rows["plain" if route.gate is None else route.path]
        setup = route.costs.total()
        delta = setup + c["delta"]
        print(name, route.path, "setup", setup, "total", total + delta, "delta", delta,
              "free_pairs", delta + c["free"], "stress",
              delta + c["free"] + (count * 2 * U.local_op(2) if route.gate else 0))
        if name != "previous":
            print("bill", dict(sorted(route.costs.items())))
    print("done", flush=True)


def controls():
    checked = 0
    for hits in range(101):
        bits = [True] * hits + [False] * (100 - hits)
        floor, _, _, _, summary = prepare(bits, 3, 2)
        source = 1
        found = None
        for ops in range(1, 20):
            source = "add", source, 1
            if ops <= WORD:
                continue
            root, result, prep, _ = Whole.start((source, 0, None), summary)
            predicted = quote(ops, summary, Counter())
            if result.costs["fallback"]:
                assert predicted is None
            else:
                _, base, total, _ = plain((source, 0, None), 1, [])
                assert predicted == prep - (total - base["W_run"]) + result.chosen.adopt
                if found is None and predicted < 0:
                    found = ops
            checked += 1
        assert (found or 20) == floor
    for depth, outer, single in (DEFAULT, (4, 3, False), (3, 2, True)):
        gate = previous([True, False] * 50, (depth, outer, single)).gate
        t = gate.tree(Full(1), depth)
        tail = None if single else gate.tree(Full(1), outer)
        gate.route((t, 0 if single else 2, tail), 1, [True, False] * 50)
        assert gate.costs.total() == full_fee((1 << depth) + (0 if single else 1 << outer))
    print("price checks", checked, "and 3 full producer bills matched", flush=True)


DEFAULT = (3, 2, False)
ALT = [True, False] * 50
QUARTER = [True, False, False, False] * 25
THIRTY = ([True] * 3 + [False] * 7) * 10

if __name__ == "__main__":
    batches = {
        "anchor": (120_000, SAMPLES, ALT, DEFAULT),
        "small": (120_000, 100, ALT, DEFAULT),
        "tiny": (120_000, 1, ALT, DEFAULT),
        "sparse": (120_000, SAMPLES, QUARTER, DEFAULT),
        "single": (160_000, SAMPLES, ALT, (3, 2, True)),
        "deeper": (140_000, SAMPLES, ALT, (4, 3, False)),
        "holdout": (220_000, SAMPLES, ALT, DEFAULT),
        "low": (220_000, SAMPLES, QUARTER, DEFAULT),
        "middle": (220_000, SAMPLES, THIRTY, DEFAULT),
        "full": (220_000, SAMPLES, [True] * 100, DEFAULT),
        "small-new": (220_000, 100, ALT, DEFAULT),
        "literal": (0, 1000, THIRTY, DEFAULT, Full(1)),
        "variant": (0, 1000, THIRTY, DEFAULT, Full("i")),
    }
    controls()
    for label in sys.argv[1:] or batches:
        print("batch", label)
        cohort(*batches[label])
