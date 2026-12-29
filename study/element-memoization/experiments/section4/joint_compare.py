# SPDX-License-Identifier: Apache-2.0
"""Paired report. Require the exact quote trace and the same downstream ledger."""

from collections import Counter
import sys

import count_compare as old
import count_inputs
from count_record import Producer
from discovery import WORD
from joint_checks import Observed, check_trace
from joint_inputs import OFFSET, samples, sources
from joint_pricing import Joint, Walk
from quote_compare import bill, measured, traced
import quote_inputs

SHOW = (*old.OLD, "count", "joint", "walk", "scan_walk", "exposed_walk", "half_walk",
        "cold_count", "cold_walk", "stored", "wide_walk", "unit_walk", "no_quote")


class Trial:
    def __init__(self, cls, mode):
        self.p = None if mode == "scan" else Producer()
        self.mode = mode
        self.q = cls()
        self.state = Observed()

    def step(self, job, b, ref, edit, last):
        owner = None if self.p is None else self.p.make(job)
        if owner is not None:
            if edit:
                owner.expose()[-1] = b.bits[-1]
            elif self.mode == "exposed":
                owner.expose()
        c = check_trace(self.state, self.q, owner, b, ref)
        if last:
            if self.p is not None:
                c.update(self.p.close())
            c.update(self.state.close())
            c.update(self.q.close())
            assert self.q.parts is None
        return c


def include_fees(rows):
    for info, net, fees in rows:
        info["scalar"] = fees["scalar"].total()
        yield info, net, fees


def paired(jobs, inputs, rows, edit):
    trials = {"joint": Trial(Joint, "count"), "walk": Trial(Walk, "count"),
              "scan_walk": Trial(Walk, "scan"), "exposed_walk": Trial(Walk, "exposed")}
    for i, (job, b, row) in enumerate(zip(jobs, inputs, rows, strict=True)):
        info, net, records = row
        last = i+1 == len(jobs)
        ref = traced(b)
        assert info["calls"] == len(ref[1]) and (ref[2] or [0]) == [info["floor"]]
        info["record_fee"] = records["count"].total()
        fees = {}
        # Remove only the previous quote charge. All other setup, emission,
        # record ownership, route, installation and close charges still apply.
        net["no_quote"] = net["count"] - info["scalar"]
        rest = None
        for arm, trial in trials.items():
            c = trial.step(job, b, ref, edit, last)
            prices = bill(c)
            paid = old.record_fee(c)
            expected = (Counter(record=info["record"]) if trial.p is None
                        else records[trial.mode])
            assert paid == expected
            if rest is None:
                rest = c - prices - paid
            assert c - prices - paid == rest
            if arm in ("joint", "walk"):
                fees[arm] = prices
            else:
                assert prices == fees["walk"]
            net[arm] = info["body"] + c.total()
            assert net[arm] == net["no_quote"] + prices.total() + paid.total() - info["record_fee"]
        change = fees["walk"].total() - info["scalar"]
        for m in ("wide", "unit", "half"):
            net[m+"_walk"] = net[m] + change
        assert net["scan_walk"] == net["inline_scalar"] + change
        assert net["exposed_walk"] == net["exposed"] + change
        # Sensitivity only. Two rolling values initialized and released, plus
        # a read and a write of both on each actual smaller-size advance.
        w = fees["walk"]
        net["stored"] = net["walk"] + 4*WORD*(bool(w["q_start"]) + w["q_advance"]//3)
        cold = Trial(Walk, "count").step(job, b, ref, edit, True)
        net["cold_walk"] = info["body"] + cold.total()
        info["walk_fee"] = net["walk"] - info["body"]
        yield info, net, fees


def series(j, name, bank, blocks):
    yield from old.suites(j, name, bank, blocks)
    for label, jobs, archive in old.short(j, bank, blocks, offset=OFFSET):
        yield "new_" + label, jobs, archive
    for label, jobs in samples(j):
        yield label, jobs, None


def compare(j):
    name = "single" if j == 1 else "tall"
    blocks = {}
    for stem, groups in (("quotes", quote_inputs.sources), ("counts", count_inputs.sources),
                         ("joint", sources)):
        data = old.read_blocks(old.HERE / f"{stem}-work-{name}.log", groups(j))
        assert blocks.keys().isdisjoint(data)
        blocks.update(data)
    reference = {p[1]: dict(t.split("=") for t in p[3:]) for p in
                 (line.split() for line in (old.HERE / f"counts-compare-{name}.log").read_text().splitlines())
                 if p[0] == "net"}
    count = items = 0
    bank = old.build()
    for label, jobs, archive in series(j, name, bank, blocks):
        inputs = list(count_inputs.plain(jobs))
        edit = label == "last_bit"
        if edit:
            for i, b in enumerate(inputs):
                b.bits[-1] = bool(i % 2)
        if archive is not None:
            assert inputs == dict(old.streams(j))[label]
        before = measured(inputs, old.run(label, inputs, bank, blocks, archive))
        controls = old.paired(jobs, inputs, include_fees(before), edit)
        rows = list(paired(jobs, inputs, controls, edit))
        assert archive is None or next(archive, None) is None
        count += len(rows)
        items += sum(b.count for b in inputs)
        totals = {k: sum(v[k] for v, _, _ in rows)
                  for k in ("n", "plain", "starts", "body", "record", "calls", "inline_fee",
                            "scalar", "record_fee", "walk_fee")}
        for m in SHOW:
            totals[m] = f"{sum(r[m]<0 for _, r, _ in rows)}/{sum(r[m] for _, r, _ in rows)}"
        if not label.startswith(("next", "new_")):
            previous = reference.pop(label)
            assert all(str(totals[k]) == previous[k] for k in totals if k in previous)
        print("net", label, len(rows), *(f"{k}={v}" for k, v in totals.items()), flush=True)
        for arm in ("joint", "walk"):
            fees = Counter()
            for _, _, account in rows:
                fees.update(account[arm])
            print("fee", label, arm, fees.total(), *(f"{k}={v}" for k, v in sorted(fees.items())))
        if label.startswith(("new_forward", "new_draws", "new_tiny", "next0_")) or label == "budget":
            for info, net, charges in rows:
                print("batch", label, *(f"{k}={info[k]}" for k in (
                    "first", "n", "hits", "floor", "calls", "body", "scalar", "record_fee")),
                    *(f"q_{m}={x.total()}" for m, x in charges.items()),
                    *(f"{k}={net[k]}" for k in ("fresh", "count", "joint", "walk",
                                                "stored", "cold_count", "cold_walk")))
    assert not reference
    print(name, "batches", count, "items", items)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B joint_compare.py single|tall")
    compare(1 if sys.argv[1] == "single" else 3)
