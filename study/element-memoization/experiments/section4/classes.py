# SPDX-License-Identifier: Apache-2.0
"""Class feedback at two actual decision sites of the finite E2 producer."""

import random
import sys
from collections import Counter
from dataclasses import dataclass

from admission import plain
from batch import ALT, DEFAULT, THIRTY, Full, decide, recipe
from check import SAMPLES, SEED, Source
from construction import baseline_run, groups
from discovery import U, WORD, discover, replay
from feedback import Sample, scale
from parent import Whole, account
from preflight import Dispatch, Receipt


@dataclass(frozen=True)
class FixedT:
    height: int


def original_recipe(number, shape, forced):
    if isinstance(forced, FixedT):
        t = 1
        for _ in range(forced.height):
            t = ("add", t, t)
        return (t, 0, None), 1, []
    return recipe(number, shape, Source(), forced)


def draw(number, shape, gate, forced, choose):
    """Stop at the form draw, before generating U. Do not reorder source draws."""
    if isinstance(forced, FixedT):
        t = gate.tree(Full(1), forced.height)
        return (t, 0, None), 1, [], choose is None or choose(0)
    depth, outer, single = shape
    rng = forced if forced is not None else random.Random(SEED + number)
    t = gate.tree(rng, depth)
    form = 2 if forced is not None else (0 if single else rng.randrange(3))
    proceed = choose is None or choose(form)
    generator = gate if proceed else Source()
    u = generator.tree(rng, outer) if form == 2 else None
    if forced is not None:
        return (t, form, u), 1, [], proceed
    x = rng.randint(-3, 3)
    trace = [bool(rng.getrandbits(1)) for _ in range(rng.randrange(13))]
    return (t, form, u), x, trace, proceed


class Probe(Sample):
    """Meter only work that the corresponding switch could still avoid."""

    def begin(self, site):
        self.site = site
        self.clean = True
        self.costs = Counter(init=WORD, dispatch=1)
        self.sunk = None
        self.label = None
        self.charge = Counter()

    def capture(self, label, words):
        self.label = label
        self.extra = None
        self.sunk = self.costs
        self.costs = Receipt({})
        self.charge["classify"] += 2 * U.local_op(words)  # retain and recover key
        self.charge["observe"] += WORD  # initialize the new accumulator

    def form(self, form):
        if self.site == "form":
            self.capture(form, 1)
        return True

    def lookup(self, form, left, right):
        action = super().lookup(form, left, right)
        if self.site == "table":
            self.charge["classify"] += 1
            if action:
                self.capture((form, left, right), 3)
        return action

    def start(self, source, summary):
        if self.site == "table":
            self.charge["classify"] += WORD + 1
            if self.label is None:  # leaf T uses a separate path without a table key
                return Whole.start(source, summary)
        return super().start(source, summary)

    def complete(self, result):
        if self.site == "table":
            self.charge["classify"] += WORD + WORD + 1  # clear/read/test key
        if self.label is None:
            return None
        value, work = self.finish(result)
        self.charge["observe"] += work
        return self.label, value


@dataclass(frozen=True)
class Event:
    plain: int
    delta: int
    pairs: int
    form: int
    samples: dict


def bind(gate, source):
    gate.actions = source.actions
    gate.summary = source.summary
    gate.possible = source.possible
    return gate


def event(number, shape, bits, probes, forced=None):
    raw, x, trace = original_recipe(number, shape, forced)
    baseline = plain(raw, x, bits)
    original, _, total, free = baseline
    samples = {}
    reference = None
    for site, gate in probes.items():
        gate.begin(site)
        source, arg, record, proceed = draw(number, shape, gate, forced, gate.form)
        assert proceed and (source, arg, record) == (raw, x, trace)
        selected = gate.route(source, arg, bits)
        fee = gate.costs.total()
        sunk = gate.sunk.total() if gate.sunk is not None else 0
        started = not isinstance(selected[1], dict)
        if started and reference is None:
            reference = groups(discover(original, *gate.summary, grouped=True, position_check="cardinality"))
        delta = account(Counter(), baseline, selected, fee + sunk, x, bits, reference)
        reading = gate.complete(selected[1])
        if reading is not None:
            assert reading[1] == delta - sunk
        samples[site] = reading, gate.charge
        if site == "form":
            expected = delta, started
        else:
            assert expected == (delta, started)
    return Event(total, delta, total - free if started else 0, raw[1], samples)


class Switch:
    """One history per structural code, never shared across batches."""

    def __init__(self, source, site, cumulative, count):
        self.site = site
        self.cumulative = cumulative
        self.costs = c = Counter()
        self.route = bind(Dispatch(), source)
        self.probe = bind(Probe(), source)
        c["control"] += 4 * U.local_op(4) + 2 * WORD
        stride = scale(count, c)
        self.width = scale(stride, c)
        self.period = self.width * stride
        c["control"] += 1 + 2 * WORD
        self.history = {}
        c["state"] += WORD
        if site == "form":
            self.actions = [True] * 3
            c["state"] += U.local_op(3)
            self.words = 1
        else:
            # Keep the original table for probes. Ordinary tasks pay the
            # original lookup and use the updated action in that same lookup.
            self.route.actions = self.actions = dict(source.actions)
            c["state"] += WORD + len(self.actions) * (U.local_op(4) * 2 + 2) + 1
            self.words = 3

    def blocks(self, count):
        c = self.costs
        for offset in range(0, count, self.period):
            c["control"] += 2 + 1 + 2 + 2 + 2 * U.local_op(2)
            stop = min(offset + self.period, count)
            end = min(offset + self.width, stop)
            if not self.cumulative:
                # Fresh sparse ledger. Classes absent this period retain
                # their current switch, but no outstanding historical balance.
                c["state"] += WORD + len(self.history) + 1
                self.history = {}
            yield True, offset, end
            self.publish()
            c["control"] += 1
            if end < stop:
                c["control"] += 2 * U.local_op(2)
                yield False, end, stop
        c["control"] += 1

    def update(self, reading, charges):
        c = self.costs
        c.update(charges)
        if reading is not None:
            key, delta = reading
            self.history[key] = self.history.get(key, 0) + delta
            c["state"] += U.local_op(self.words) + 1 + U.local_op(self.words + 1)

    def publish(self):
        c = self.costs
        for key, balance in self.history.items():
            c["state"] += 2 + U.local_op(self.words + 1) + 1
            action = 0
            if balance < 0:
                if self.site == "form":
                    action = 1
                else:
                    c["state"] += U.local_op(3)
                    action = self.probe.actions[key]
            self.actions[key] = action
            c["state"] += U.local_op(self.words + 1)
        c["state"] += 1

    def allow(self, form):
        self.costs["classify"] += WORD + 1
        return self.actions[form]


SITES = ("form", "table")
POLICIES = [(site, cumulative) for site in SITES for cumulative in (False, True)]


def simulate(tasks, source, site, cumulative):
    switch = Switch(source, site, cumulative, len(tasks))
    row = Counter()
    for sampling, begin, end in switch.blocks(len(tasks)):
        for i in range(begin, end):
            item = tasks[i]
            reading, charges = item.samples[site]
            if sampling:
                switch.update(reading, charges)
                row["sample"] += 1
                row["updates"] += reading is not None
                on = True
            elif site == "form":
                on = switch.allow(item.form)
            else:
                # The fixture records only a reached positive lookup here.
                # Never reveal its price to the switch outside a paid sample.
                on = reading is None or switch.actions[reading[0]]
            delta = item.delta
            if on:
                row["pairs"] += item.pairs
            else:
                # Counterfactual audit only. Sunk costs survive a disabled key.
                saved = reading[1]
                row["disabled"] += 1
                row["avoid"] += max(0, saved)
                row["miss"] += max(0, -saved)
                delta -= saved
            row["path"] += delta
    row.update(switch.costs)
    row["overhead"] = switch.costs.total()
    row["net"] = row["path"] + row["overhead"]
    return row


def report(label, tasks, source, setup):
    total = sum(t.plain for t in tasks)
    static = sum(t.delta for t in tasks) + setup
    print("order", label, "plain", total, "static", static,
          "free_pairs", static + sum(t.pairs for t in tasks))
    for site, cumulative in POLICIES:
        row = simulate(tasks, source, site, cumulative)
        net = row["net"] + setup
        assert net == static - row["avoid"] + row["miss"] + row["overhead"]
        assert row["overhead"] == sum(row[k] for k in ("scale", "control", "observe", "classify", "state"))
        print(site, "history" if cumulative else "recent",
              *(f"{k}={row[k]}" for k in ("sample", "updates", "disabled", "classify", "state",
                "observe", "scale", "control", "overhead", "avoid", "miss")),
              "total", total + net, "net", net, "free_pairs", net + row["pairs"],
              "stress", net + row["pairs"] + len(tasks) * 2 * U.local_op(2), flush=True)


def ready(count, shape, bits):
    route = decide(count, bits, shape, base_only=False)
    if route.path != "dispatch":
        raise ValueError("the experiment requires a Dispatch batch")
    probes = {site: bind(Probe(), route.gate) for site in SITES}
    return route.gate, route.costs.total(), probes


def cohort(first, shape, bits):
    source, setup, probes = ready(SAMPLES, shape, bits)
    tasks = []
    for number in range(first, first + SAMPLES):
        try:
            tasks.append(event(number, shape, bits, probes))
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
    print("first_seed", SEED + first, "count", SAMPLES, "shape", shape,
          "record", len(bits), sum(bits), "setup", setup)
    report("forward", tasks, source, setup)
    report("reverse", tasks[::-1], source, setup)
    shuffled = tasks.copy()
    random.Random(SEED).shuffle(shuffled)
    report("shuffle", shuffled, source, setup)
    if not shape[2]:
        ordered = sorted(tasks, key=lambda t: t.form)
        report("T-first", ordered, source, setup)
        report("T-last", ordered[::-1], source, setup)


def shifts():
    source, setup, probes = ready(SAMPLES, DEFAULT, ALT)
    win = event(0, DEFAULT, ALT, probes, Full(1))
    loss = event(0, DEFAULT, ALT, probes, Full("i"))
    assert win.delta < 0 < loss.delta
    print("forced", SAMPLES, "record", len(ALT), sum(ALT), "setup", setup)
    for name, run in (("half", SAMPLES // 2), ("stripe", 8), ("interleave", 1)):
        for a, b, suffix in ((win, loss, "literal"), (loss, win, "variant")):
            tasks = [a if i // run % 2 == 0 else b for i in range(SAMPLES)]
            assert tasks.count(win) == tasks.count(loss)
            report(name + "-" + suffix, tasks, source, setup)


def deliver(selected, x):
    root, result, prep, _ = selected
    if isinstance(result, dict):
        return result["acc"], prep
    if result.chosen is None:
        base = baseline_run(root, x, ALT)
        return base["acc"], prep + base["W_run"]
    values, work, rewrite, plan, _ = replay(root, x, ALT, result, result.chosen)
    return sum(values), prep + work + rewrite + plan


def live(count, site, cumulative, make):
    # No paired data. Decide at the actual producer or action-table branch.
    source, setup, _ = ready(count, DEFAULT, ALT)
    switch = Switch(source, site, cumulative, count)
    outputs = []
    paid = setup
    for sampling, begin, end in switch.blocks(count):
        for i in range(begin, end):
            forced = make(i)
            if sampling:
                g = switch.probe
                g.begin(site)
                allow = g.form
            else:
                g = switch.route
                g.clean = True
                g.costs = Counter(init=WORD, dispatch=1)
                allow = switch.allow if site == "form" else None
            raw, x, _, on = draw(340_000 + i, DEFAULT, g, forced, allow)
            selected = g.route(raw, x, ALT) if on else plain(raw, x, ALT)
            value, total = deliver(selected, x)
            outputs.append(value)
            paid += total + g.costs.total()
            if sampling:
                if g.sunk is not None:
                    paid += g.sunk.total()
                switch.update(g.complete(selected[1]), g.charge)
    return outputs, paid + switch.costs.total()


def checks():
    # Keep both the form and the table key fixed while actual profitability flips.
    source, setup, probes = ready(SAMPLES, DEFAULT, ALT)
    small, large = (event(0, DEFAULT, ALT, probes, FixedT(d)) for d in (2, 3))
    assert small.form == large.form == 0
    for site in SITES:
        a, b = small.samples[site][0], large.samples[site][0]
        assert a[0] == b[0] and a[1] > 0 > b[1]
    print("batch same-key")
    print("forced", SAMPLES, "record", len(ALT), sum(ALT), "setup", setup,
          "small", small.delta, "large", large.delta)
    for name, run in (("half", SAMPLES // 2), ("stripe", 8), ("interleave", 1)):
        for a, b, suffix in ((small, large, "small"), (large, small, "large")):
            tasks = [a if i // run % 2 == 0 else b for i in range(SAMPLES)]
            report(name + "-" + suffix, tasks, source, setup)

    count = 512
    print("single path checks", count)
    for name, make in (
            ("random", lambda i: None),
            ("same-key", lambda i: FixedT(2 + (i // 128) % 2)),
            ("binding", lambda i: Full(1 if (i // 128) % 2 else "i"))):
        # Finish every online run before generating the independent test ledger.
        results = {policy: live(count, *policy, make) for policy in POLICIES}
        source, setup, probes = ready(count, DEFAULT, ALT)
        tasks, expected = [], []
        for i in range(count):
            number, forced = 340_000 + i, make(i)
            tasks.append(event(number, DEFAULT, ALT, probes, forced))
            raw, x, _ = original_recipe(number, DEFAULT, forced)
            expected.append(plain(raw, x, ALT)[1]["acc"])
        total = sum(t.plain for t in tasks)
        for policy, (outputs, paid) in results.items():
            row = simulate(tasks, source, *policy)
            assert outputs == expected and paid == total + setup + row["net"]
            print(name, policy[0], "history" if policy[1] else "recent",
                  "disabled", row["disabled"], "paid", paid, "delta", paid - total, "matched")


def breakdown(first):
    """Retrospective audit only. No selection, fitting or input to the controller."""
    source, setup, probes = ready(SAMPLES, DEFAULT, ALT)
    totals, counts = Counter(), Counter()
    base = fixed = 0
    for i in range(first, first + SAMPLES):
        task = event(i, DEFAULT, ALT, probes)
        base += task.plain
        fixed += task.delta
        for site in SITES:
            reading, _ = task.samples[site]
            if reading is not None:
                key, difference = reading
                counts[site, key] += 1
                totals[site, key] += difference
    print("first", first, "count", SAMPLES, "plain", base, "static", fixed + setup)
    for site in SITES:
        for label in sorted(k for s, k in totals if s == site):
            print(site, label, "reached", counts[site, label], "remaining", totals[site, label])
        print(site, "sunk", fixed - sum(totals[s, k] for s, k in totals if s == site), flush=True)


if __name__ == "__main__":
    batches = {
        "anchor": (120_000, DEFAULT, ALT),
        "repeat": (220_000, DEFAULT, ALT),
        "fresh": (240_000, DEFAULT, ALT),
        "prior": (260_000, DEFAULT, ALT),
        "holdout": (300_000, DEFAULT, ALT),
        "new": (320_000, DEFAULT, ALT),
        "single": (160_000, (3, 2, True), ALT),
        "deep": (140_000, (4, 3, False), ALT),
        "middle": (220_000, DEFAULT, THIRTY),
        "shifts": None,
    }
    for label in sys.argv[1:] or batches:
        print("batch", label)
        if label == "breakdown":
            for first in (300_000, 320_000):
                breakdown(first)
        elif label == "live":
            checks()
        elif batches[label] is None:
            shifts()
        else:
            cohort(*batches[label])
