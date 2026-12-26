# SPDX-License-Identifier: Apache-2.0
"""Causal, paid samples of completed E2 tasks. No test oracle in the controller."""

import random
import sys
from collections import Counter
from dataclasses import dataclass

from admission import plain
from batch import ALT, DEFAULT, THIRTY, Full, decide, recipe
from check import SAMPLES, SEED, Source
from construction import groups
from discovery import U, WORD, discover
from parent import Observe, Whole, account
from preflight import Dispatch, Receipt


class Sample(Dispatch):
    """Instrument the optional work only. Common allocation cancels against Plain."""

    def start(self, source, summary):
        b = Observe()
        b.costs, b.meta = Receipt(b.costs), Receipt(b.meta)
        search = Receipt(dict(read=2 * WORD, size=2))
        root, result, b = Whole.prepare_root(source, summary, b, search)
        self.extra = b.costs, b.meta, search
        prep = b.common.total() + b.costs.total() + b.meta.total() + result.search
        return root, result, prep, 0

    def begin(self):
        self.clean = True
        self.costs = Receipt(dict(init=WORD, dispatch=1))
        self.extra = None

    def finish(self, result):
        # Called after delivery. Charge every metered update and all fields read
        # to total it. Never read a counter from the independent Plain execution.
        work = WORD + WORD + 1  # clear extra, read and test
        ledgers = (self.costs,)
        delta = 0
        if self.extra is not None:
            ledgers += self.extra
            work += 2 * U.local_op(3) + WORD + 1
            if result.chosen is not None:
                # The E2 scorer already emits the adoption delta of this plan.
                delta = result.chosen.adopt
                work += WORD
        for ledger in ledgers:
            work += ledger.work + len(ledger) * (WORD + 2) + 1 + 1
            delta += ledger.total()
        return delta, work + 2 * WORD  # publish and read one signed value


@dataclass(frozen=True)
class Task:
    # Paired test fixture. Only the sampled signal enters the controller.
    plain: int
    delta: int
    pairs: int
    signal: int
    monitor: int
    form: int


def execute(number, shape, bits, gate, forced=None):
    raw, x, trace = recipe(number, shape, Source(), forced)
    baseline = plain(raw, x, bits)
    original, _, total, free = baseline
    gate.begin()
    source, arg, record = recipe(number, shape, gate, forced)
    assert (source, arg, record) == (raw, x, trace)
    selected = gate.route(source, arg, bits)
    reference = {}
    if gate.extra is not None:
        reference = groups(discover(original, *gate.summary, grouped=True, position_check="cardinality"))
    # account runs E2 and checks the actual per-round outputs and adoption bill.
    actual = account(Counter(), baseline, selected, gate.costs.total(), x, bits, reference)
    signal, monitor = gate.finish(selected[1])
    assert signal == actual
    return Task(total, actual, total - free if gate.extra is not None else 0,
                signal, monitor, raw[1])


def scale(n, c):
    """Largest power of two whose square fits. Integer operations only."""
    s = 1
    c["scale"] += WORD + 3
    while 4 * s * s <= n:
        s *= 2
        c["scale"] += 1 + 3
    return s


def spread(count, stride, width, c):
    """One observation per stride. Move its offset by successively larger steps."""
    left, advance, pos = count, 0, 0
    use = True
    c["init"] += 4 * WORD
    while left:
        balance = 0
        c["epoch"] += WORD + 1 + WORD
        for _ in range(width):
            c["step"] += 2 + WORD + 1
            if not left:
                break
            length = min(left, stride)
            skip = min(pos, length - 1)
            c["step"] += 2 + WORD + 1 + 2
            c["span"] += 1
            if skip:
                c["span"] += WORD + 1 + 2 * U.local_op(2)
                yield ("reuse" if use else "plain"), skip
            c["span"] += 2 * U.local_op(2)
            signal = yield "sample", 1
            balance += signal
            c["decide"] += 3 * WORD + 1
            tail = length - skip - 1
            c["span"] += 3
            if tail:
                c["span"] += WORD + 1 + 2 * U.local_op(2)
                yield ("reuse" if use else "plain"), tail
            advance += 1
            pos = (pos + advance) % stride
            left -= length
            c["step"] += 6 * WORD + 4
        use = balance < 0
        c["decide"] += 2 * WORD + 2
    c["epoch"] += WORD + 1


def schedule(count, mode, c):
    """Yield disjoint spans before receiving feedback. Only probes return a sum."""
    c["init"] += 2 * U.local_op(4) + WORD + 1  # bind/read sampled entry and batch fields
    stride = scale(count, c)
    if mode == "pilot":
        c["span"] += 2 * U.local_op(2)
        balance = yield "sample", stride
        c["decide"] += 2 * WORD + 1 + 1
        c["span"] += 2 * U.local_op(2)
        yield ("reuse" if balance < 0 else "plain"), count - stride
        return

    width = scale(stride, c)
    c["init"] += 1
    if mode == "spread":
        yield from spread(count, stride, width, c)
        return
    epoch = stride * width
    c["init"] += 1 + 2 * WORD
    balance = 0
    left = count
    while left:
        c["epoch"] += WORD + 1 + 2 + 2
        length = min(left, epoch)
        probe = min(width, length)
        c["span"] += 2 * U.local_op(2)
        recent = yield "sample", probe
        # Signed sum of normal path deltas. Metering is sunk and will not
        # recur on the non-sampled tail of this epoch.
        c["decide"] += 2 * WORD + 1
        if mode == "history":
            balance += recent
            c["decide"] += WORD + 1
        else:
            balance = recent
        c["decide"] += WORD + 1 + 2
        if length > probe:
            c["span"] += 2 * U.local_op(2)
            yield ("reuse" if balance < 0 else "plain"), length - probe
        left -= length
        c["epoch"] += WORD + 1
    c["epoch"] += WORD + 1


def replay_policy(tasks, mode, setup):
    # The fixture has both outcomes for verification. The schedule receives
    # only count and (after a sampled span) the paid aggregate of that span.
    c, totals = Counter(), Counter()
    spans = schedule(len(tasks), mode, c)
    offset = 0
    flags = []
    feedback = None
    while True:
        try:
            path, length = spans.send(feedback)
        except StopIteration:
            break
        assert 0 < length <= len(tasks) - offset
        feedback = None
        if path == "sample":
            feedback = 0
            c["aggregate"] += WORD + 2 * WORD
        else:
            if mode != "spread" or not flags or flags[-1][0] != path:
                flags.append((path, offset))
            if path == "reuse":
                totals["reuse"] += length
        for idx in range(offset, offset + length):
            task = tasks[idx]
            if path == "sample":
                c["aggregate"] += 2 * WORD + 1
                c["observe"] += task.monitor
                feedback += task.signal
                totals["sample"] += 1
            if path == "plain":
                # Off-policy losses and opportunities are audit-only.
                totals["miss"] += max(0, -task.delta)
                totals["avoid"] += max(0, task.delta)
            else:
                totals["active"] += 1
                totals["run"] += task.delta
                totals["pairs"] += task.pairs
        offset += length
    assert offset == len(tasks)
    totals["control"] = c.total() - c["observe"]
    totals["observe"] = c["observe"]
    totals["net"] = setup + c.total() + totals["run"]
    flags = "".join(("+" if key == "reuse" else "-") + (str(pos) if mode == "spread" else "")
                    for key, pos in flags)
    return totals, flags


MODES = ("pilot", "recent", "history", "spread")


def report(tasks, setup, label):
    total = sum(t.plain for t in tasks)
    static = setup + sum(t.delta for t in tasks)
    print("order", label, "plain", total, "static", static,
          "free_pairs", static + sum(t.pairs for t in tasks))
    for mode in MODES:
        row, decisions = replay_policy(tasks, mode, setup)
        net = row["net"]
        assert net == static - row["avoid"] + row["miss"] + row["observe"] + row["control"]
        print(mode, decisions, *(f"{k}={row[k]}" for k in (
            "sample", "active", "observe", "control", "avoid", "miss", "net")),
            "total", total + net, "free_pairs", net + row["pairs"],
            "stress", net + row["pairs"] + row["active"] * 2 * U.local_op(2), flush=True)


def ready(count, shape, bits):
    route = decide(count, bits, shape, base_only=False)
    if route.path != "dispatch":
        raise ValueError("feedback experiment requires a batch admitted to Dispatch")
    gate = Sample()
    gate.actions = route.gate.actions
    gate.possible = route.gate.possible
    gate.summary = route.gate.summary
    # Binding the sampled entry and its three references once per run.
    return gate, route.costs.total()


def cohort(first, shape, bits):
    gate, setup = ready(SAMPLES, shape, bits)
    tasks = []
    for number in range(first, first + SAMPLES):
        try:
            tasks.append(execute(number, shape, bits, gate))
        except Exception as error:
            error.add_note(f"sample {number}, seed {SEED + number}")
            raise
    print("first_seed", SEED + first, "count", SAMPLES, "shape", shape,
          "record", len(bits), sum(bits), "setup", setup)
    report(tasks, setup, "forward")
    report(tasks[::-1], setup, "reverse")
    shuffled = tasks.copy()
    random.Random(SEED).shuffle(shuffled)
    report(shuffled, setup, "shuffle")
    if not shape[2]:
        by_form = sorted(tasks, key=lambda t: t.form)
        report(by_form, setup, "T-first")
        report(by_form[::-1], setup, "T-last")


def shifts():
    # The input source switches, not the controller. Same bodies and multiplicities.
    gate, setup = ready(SAMPLES, DEFAULT, ALT)
    win = execute(0, DEFAULT, ALT, gate, Full(1))
    loss = execute(0, DEFAULT, ALT, gate, Full("i"))
    assert win.delta < 0 < loss.delta
    print("forced", SAMPLES, "setup", setup, "literal", win, "variant", loss)
    for name, run in (("half", SAMPLES // 2), ("stripe", 8), ("interleave", 1)):
        for a, b, suffix in ((win, loss, "literal"), (loss, win, "variant")):
            tasks = [a if i // run % 2 == 0 else b for i in range(SAMPLES)]
            assert tasks.count(win) == tasks.count(loss)
            report(tasks, setup, name + "-" + suffix)


def live(mode, count, make):
    """Single-path check. No fixture, oracle bill or preview of the next task."""
    from discovery import replay
    from construction import baseline_run

    route = decide(count, ALT, DEFAULT, base_only=False)
    direct = route.gate
    sampled = Sample()
    sampled.actions, sampled.possible, sampled.summary = direct.actions, direct.possible, direct.summary
    c = Counter()
    spans = schedule(count, mode, c)
    paid = route.costs.total()
    feedback = None
    outputs = []
    paths = Counter()
    while True:
        try:
            path, length = spans.send(feedback)
        except StopIteration:
            break
        feedback = None
        if path == "sample":
            feedback = 0
            c["aggregate"] += WORD + 2 * WORD
        for _ in range(length):
            paths[path] += 1
            if path == "plain":
                source, x, _ = make(len(outputs), Source())
                _, base, total, _ = plain(source, x, ALT)
                outputs.append(base["acc"])
                paid += total
                continue
            if path == "sample":
                sampled.begin()
                gate = sampled
            else:
                direct.clean = True
                direct.costs = Counter(init=WORD, dispatch=1)
                gate = direct
            source, x, _ = make(len(outputs), gate)
            root, result, prep, _ = gate.route(source, x, ALT)
            paid += gate.costs.total() + prep
            if isinstance(result, dict):
                outputs.append(result["acc"])
            elif result.chosen is None:
                base = baseline_run(root, x, ALT)
                outputs.append(base["acc"])
                paid += base["W_run"]
            else:
                values, work, rewrite, plan, _ = replay(root, x, ALT, result, result.chosen)
                outputs.append(sum(values))
                paid += work + rewrite + plan
            if path == "sample":
                signal, extra = sampled.finish(result)
                feedback += signal
                c["observe"] += extra
                c["aggregate"] += 2 * WORD + 1
    return outputs, paid + c.total(), paths


def verify_live():
    # A shift in both directions and a non-repeating random sequence. Run all
    # online choices before constructing any paired evidence for verification.
    count = 512
    for label in ("switch", "random"):
        def force(i):
            return Full("i" if i // 128 % 2 == 0 else 1) if label == "switch" else None

        def make(i, generator):
            return recipe(280_000 + i, DEFAULT, generator, force(i))

        results = {mode: live(mode, count, make) for mode in MODES}
        gate, setup = ready(count, DEFAULT, ALT)
        tasks = [execute(280_000 + i, DEFAULT, ALT, gate, force(i)) for i in range(count)]
        expected = []
        for i in range(count):
            source, x, _ = make(i, Source())
            expected.append(plain(source, x, ALT)[1]["acc"])
        total = sum(task.plain for task in tasks)
        for mode, (outputs, paid, paths) in results.items():
            row, _ = replay_policy(tasks, mode, setup)
            assert outputs == expected and paid == total + row["net"]
            assert paths["sample"] == row["sample"] and paths["plain"] == count - row["active"]
            print(label, mode, "count", count, "paths", dict(paths), "plain", total,
                  "paid", paid, "delta", paid - total, "matched")


def controls():
    # All receipts must arrive after their spans. Vary unobserved audit fields
    # while keeping the paid signal fixed: controller decisions must not change.
    for n in (128, 129, 1024, 1025, SAMPLES):
        for mode in MODES:
            plus = [Task(500, 60, 0, -10, 5, 0)] * n
            minus = [Task(500, -30, 0, -10, 5, 1)] * n
            for tasks in (plus, minus):
                row, flags = replay_policy(tasks, mode, 0)
                assert row["active"] == n and "-" not in flags
            zero = [Task(500, 0, 0, 0, 5, 0)] * n
            row, flags = replay_policy(zero, mode, 0)
            if mode == "spread":
                window = scale(n, Counter())
                assert row["active"] <= window * scale(window, Counter()) + row["sample"]
            else:
                assert row["active"] == row["sample"] and set(flags) == {"-"}
    print("span coverage, hidden audit fields and ties checked", flush=True)


if __name__ == "__main__":
    batches = {
        "anchor": (120_000, DEFAULT, ALT),
        "repeat": (220_000, DEFAULT, ALT),
        "fresh": (240_000, DEFAULT, ALT),
        "holdout": (260_000, DEFAULT, ALT),
        "single": (160_000, (3, 2, True), ALT),
        "deep": (140_000, (4, 3, False), ALT),
        "middle": (220_000, DEFAULT, THIRTY),
        "shifts": None,
    }
    controls()
    for label in sys.argv[1:] or batches:
        print("batch", label)
        if label == "live":
            verify_live()
        elif batches[label] is None:
            shifts()
        else:
            cohort(*batches[label])
