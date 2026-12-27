#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Run the bounded exhaustive suite and a separately seeded generated suite."""

import argparse
import random
from collections import Counter
from itertools import product

import oracle
from admission import enumerate_plans, find


SEED = 20261226
SAMPLES = 2000


def exhaustive():
    # All ordered one-operation trees over these leaves plus a guarded division.
    terms = list(product(("+", "-", "*"), ("x", "i", "k"), ("x", "i", "k")))
    terms.extend(("//", 100, d) for d in ("x", "i", "k"))
    for term, repeated, x in product(terms, (False, True), (0, 1)):
        tree = ("+", term, term) if repeated else term
        for bits in product((False, True), repeat=4):
            rows = bits[:2], bits[2:]
            if term[0] == "//":
                # Exclude original records that already fail to deliver.
                if any(hit and {"x": x, "i": i, "k": k}[term[2]] == 0
                       for i, row in enumerate(rows) for k, hit in enumerate(row)):
                    continue
            yield tree, x, rows


def generate(seed, number):
    rng = random.Random(seed + number)
    divisor = rng.choice(("x", "i", "k"))

    def expr(depth):
        if not depth or rng.randrange(4) == 0:
            return rng.choice(("x", "i", "k", 0, 1, -1))
        if rng.randrange(6) == 0:
            return "//", expr(depth - 1), divisor
        return rng.choice(("+", "-", "*")), expr(depth - 1), expr(depth - 1)

    t = expr(3)
    tree = rng.choice((t, ("+", t, t), ("-", ("+", t, t), expr(2))))
    x = rng.randint(-2, 2)
    rows = tuple(tuple(bool(rng.getrandbits(1)) and {"x": x, "i": i, "k": k}[divisor] != 0
                       for k in range(rng.randrange(6))) for i in range(rng.randrange(5)))
    return tree, x, rows


def verify(case, counts, verbose=False):
    tree, x, rows = case
    listing = list(enumerate_plans(tree, x, rows))
    actual = dict(listing)
    assert len(listing) == len(actual)
    choices = oracle.compare(tree, x, rows, actual, counts)
    status, witness, checked = find(enumerate_plans(tree, x, rows))
    if choices:
        assert status == "found" and witness in choices
        assert witness == listing[checked-1][0]
        assert not any(key in choices for key, _ in listing[:checked-1])
    else:
        assert witness is None and checked == len(listing)
        assert status == ("unknown" if any(p.decision == "unknown" for _, p in listing) else "absent")
    counts["samples"] += 1
    counts["empty_domain"] += int(not listing)
    counts["empty_outer"] += int(not rows)
    counts["empty_inner"] += int(any(not row for row in rows))
    counts["all_skipped"] += int(not any(map(any, rows)))
    counts["mixed"] += int(len({key[0] for key in actual}) > 1)
    counts[status] += 1
    if verbose:
        print("input", case)
        for key, p in listing:
            print(key, p, p.decision)
        print(status, witness, checked)


def run(name, cases, number, seed):
    counts = Counter()
    failures = 0
    for i, case in enumerate(cases):
        if number is not None and number != i:
            continue
        try:
            verify(case, counts, number is not None)
        except Exception:
            failures += 1
            print(f"FAILED --suite {name} --seed {seed} --case {i}", repr(case))
            raise
        if number is not None:
            break
    if not counts["samples"]:
        raise ValueError("case index out of range")
    print(name, "seed", seed if name == "random" else "none", "differences", failures)
    for k in sorted(counts):
        print(k, counts[k])


def fixed():
    # Same structurally complete domain, different information or stopping points.
    partial = ("//", 100, "x")
    missing = list(enumerate_plans(partial, None, ((False,),)))
    assert missing[0][1].legality == "unknown"
    assert missing[1][1].legality == "covered"  # first use never requested
    assert find(missing)[0] == "absent"  # even free entry cannot save steps here
    assert find(missing, len(missing))[0] == "absent"
    # No uses. Entry still pays for two operations, a write and setup.
    zero = ("*", ("-", "x", 1), 2)
    root = dict(enumerate_plans(zero, 3, ((),)))[((),), 0, "entry"]
    assert root.fills == 1 and root.reads == 0 and root.lower == root.upper == 11
    rows = ((True,) * 50,)
    assert find(enumerate_plans(partial, 1, rows))[0] == "unknown"
    large = partial
    for _ in range(7):
        large = "+", large, 1
    plans = list(enumerate_plans(large, 1, rows))
    assert find(plans, 1)[0] == "unknown"
    state, key, n = find(plans)
    assert state == "found" and n > 1
    p = dict(plans)[key]
    assert p.lower == float("-inf") and p.upper < 0
    assert find(enumerate_plans(large, None, rows))[0] == "unknown"
    assert find(enumerate_plans(large, 0, ((False,),)))[0] == "absent"
    # An empty inner loop still activates an outer entry, never an inner one.
    pair = "+", ("//", 100, "i"), ("//", 100, "i")
    test = dict(enumerate_plans(pair, 1, ((),)))
    paths = ((0,), (1,))
    assert test[paths, 1, "entry"].legality == "invalid"
    assert test[paths, 2, "entry"].fills == 0
    assert test[paths, 1, "first"].legality == "covered"
    counts = Counter()
    for case in [(zero, 3, ((),)), (large, 1, rows), (pair, 1, ((),)), (large, 0, ((False,),))]:
        verify(case, counts)
    for case in [(partial, 0, ((True,),)), (("**", "x", 1), 1, ()), (large, 1, ((1,),))]:
        try:
            list(enumerate_plans(*case))
        except ValueError:
            continue
        raise AssertionError(case)
    print("fixed: root entry on skipped two-op fragment reads=0 fills=1 adoption=+11")
    print("fixed: early=unknown, unknown cost=unknown, later witness=found",
          "lower", p.lower, "upper", p.upper, "checked", n)
    print("fixed: missing input=unknown legality, reachable zero=invalid, empty inner fills=0")


def main():
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["all", "exhaustive", "random"], default="all")
    parser.add_argument("--case", type=int)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--samples", type=int, default=SAMPLES)
    args = parser.parse_args()
    if args.case is not None and args.suite == "all":
        parser.error("select the suite to replay a case")
    if args.suite == "all":
        fixed()
    if args.suite != "random":
        run("exhaustive", exhaustive(), args.case, args.seed)
    if args.suite != "exhaustive":
        generated = (generate(args.seed, i) for i in range(args.samples))
        run("random", generated, args.case, args.seed)


if __name__ == "__main__":
    main()
