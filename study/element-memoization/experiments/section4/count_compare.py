# SPDX-License-Identifier: Apache-2.0
"""Pair actual production with the previous full ledger and the same selections."""

from collections import Counter
from pathlib import Path
import sys

import _tail_source
from action_bound import Inline
from action_compare import HERE, build, read_blocks, run
from count_checks import Observed
from count_inputs import Job, SHAPES, plain, samples, sources, start
from count_record import Producer
from discovery import WORD
from prep_compare import Audit, execute, fresh
from prep_report import records
from prep_streams import streams
from quote_compare import bill, measured
import quote_inputs
from quote_structure import Scalar

MODES = ("count", "once", "half", "exposed")
OLD = ("fresh", "index", "held", "inline", "bank_scalar", "inline_scalar")
NEW = ("count", "once", "half", "exposed", "spill", "wide", "unit", "cold_scan", "cold_count")


def record_fee(c):
    return Counter({k: v for k, v in c.items() if k == "record" or k.startswith("r_")})


class Stream:
    def __init__(self, mode):
        self.mode = mode
        self.producer = Producer(reread=mode == "once")
        self.state = Observed()
        self.q = Scalar()

    def step(self, job, b, i, final, edit):
        owner = self.producer.make(job)
        if edit:
            owner.expose()[-1] = bool(i % 2)
        elif self.mode == "exposed" or (self.mode == "half" and i % 2):
            owner.expose()
        _, c, calls = self.state.verify(owner, self.q, b)
        if final:
            c.update(self.state.close())
            c.update(self.q.close())
            c.update(self.producer.close())
        return c, calls


def cold_scan(b):
    state, q = Inline(), Scalar()
    path, g, c = state.begin(b, pricer=q)
    q.account(c)
    if path == "dispatch":
        g.run(b.first, b.bits, b.shape)
        state.finish(c)
    c.update(state.close())
    c.update(q.close())
    return c


def paired(jobs, inputs, rows, edit):
    states = {m: Stream(m) for m in MODES}
    for i, (job, b, row) in enumerate(zip(jobs, inputs, rows, strict=True)):
        info, net, charges = row
        receipts = {}
        for mode, state in states.items():
            c, calls = state.step(job, b, i, i+1 == len(jobs), edit)
            receipt = receipts[mode] = record_fee(c)
            assert calls == info["calls"] and bill(c) == charges["scalar"]
            assert c.total() - receipt.total() == info["inline_fee"] - info["record"]
            net[mode] = info["body"] + c.total()
        # If the accumulator must be read and written in storage on each bit.
        r = receipts["count"]
        net["spill"] = net["count"] + 2 * WORD * r["r_add"]
        change = r.total() - info["record"]
        for m in ("wide", "unit"):
            net[m] = net["scalar_" + m] + change
        # Independent single-batch restarts. Eliminate all cross-batch state.
        cold, _ = Stream("count").step(job, b, i, True, edit)
        net["cold_count"] = info["body"] + cold.total()
        scan = cold_scan(b)
        net["cold_scan"] = info["body"] + scan.total()
        assert cold - record_fee(cold) == scan - Counter(record=info["record"])
        yield info, net, receipts


def short(j, bank, blocks, *, offset=0):
    audit = Audit(Path(_tail_source.__file__).parent)
    for k, n in enumerate((1, 58, 59, 100, 113, 114)):
        jobs = [Job(start(j)+offset+33_000+128*(8*k+i), n, SHAPES[j]) for i in range(8)]
        for b in plain(jobs):
            ref = fresh(n, b.bits, b.shape)
            work = execute(bank, audit, b, ref, fresh(n, b.bits, b.shape))
            assert b.first not in blocks
            blocks[b.first] = b.shape, b.bits, ref.path, work
        yield f"tiny{n}", jobs, None


def suites(j, name, bank, blocks):
    for label, inputs in streams(j):
        if label not in ("budget", "shape", "last_bit"):
            continue
        def select(kind, label=label):
            return (r for r in records(kind+"-"+name) if r["stream"] == label)
        jobs = [Job(*b[:3]) for b in inputs]
        yield label, jobs, zip(select("work"), select("held"), strict=True)
    for label, inputs in quote_inputs.samples(j):
        if label.startswith("block"):
            jobs = [Job(*b[:3]) for b in inputs]
            assert list(plain(jobs)) == inputs
            yield "prior_" + label, jobs, None
    yield from short(j, bank, blocks)
    for label, jobs in samples(j):
        yield label, jobs, None


def compare(j):
    name = "single" if j == 1 else "tall"
    blocks = read_blocks(HERE / f"counts-work-{name}.log", sources(j))
    prior = read_blocks(HERE / f"quotes-work-{name}.log", quote_inputs.sources(j))
    assert blocks.keys().isdisjoint(prior)
    blocks.update(prior)
    reference = {p[1]: dict(t.split("=") for t in p[3:]) for p in
                 (line.split() for line in (HERE / f"quotes-compare-{name}.log").read_text().splitlines())
                 if p[0] == "net"}
    count = items = 0
    bank = build()
    for label, jobs, archive in suites(j, name, bank, blocks):
        inputs = list(plain(jobs))
        edit = label == "last_bit"
        if edit:
            for i, b in enumerate(inputs):
                b.bits[-1] = bool(i % 2)
        if archive is not None:
            assert inputs == dict(streams(j))[label]
        previous = measured(inputs, run(label, inputs, bank, blocks, archive))
        rows = list(paired(jobs, inputs, previous, edit))
        assert archive is None or next(archive, None) is None
        count += len(rows)
        items += sum(b.count for b in inputs)
        totals = {k: sum(v[k] for v, _, _ in rows)
                  for k in ("n", "plain", "starts", "body", "record", "calls", "inline_fee")}
        for m in (*OLD, *NEW):
            totals[m] = f"{sum(r[m]<0 for _, r, _ in rows)}/{sum(r[m] for _, r, _ in rows)}"
        if archive is not None or label.startswith("prior_"):
            old = reference[label.removeprefix("prior_")]
            assert all(str(totals[k]) == old[k] for k in totals if k in old)
        print("net", label, len(rows), *(f"{k}={v}" for k, v in totals.items()), flush=True)
        for m in MODES:
            fees = Counter()
            for _, _, account in rows:
                fees.update(account[m])
            print("fee", label, m, fees.total(), *(f"{k}={v}" for k, v in sorted(fees.items())))
        if label.startswith(("forward", "draws", "tiny", "block0_")) or label == "budget":
            for info, net, charges in rows:
                print("batch", label, *(f"{k}={info[k]}" for k in (
                    "first", "n", "hits", "floor", "calls", "record", "body", "inline_fee")),
                    "charge=" + str(charges["count"].total()),
                    *(f"{k}={net[k]}" for k in ("fresh", "inline_scalar", *NEW)))
    print(name, "batches", count, "items", items)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B count_compare.py single|tall")
    compare(1 if sys.argv[1] == "single" else 3)
