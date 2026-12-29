# SPDX-License-Identifier: Apache-2.0
"""Full paired E2 ledger. Recompute the previous arms on every new batch."""

from collections import Counter
import sys

import count_compare as old
import count_inputs
from handoff_checks import WatchDirect, WatchFused, verify
from handoff_inputs import OFFSET, samples, sources
import joint_compare as previous
from quote_compare import bill, measured, traced
import quote_inputs

SHOW = (*previous.SHOW, "direct", "fused", "cold_fused", "exposed_fused",
        "half_fused", "stored_fused", "spill_fused", "wide_fused", "unit_fused")


def touch(bits):
    pass


def paired(jobs, inputs, rows, edit):
    states = {"direct": WatchDirect(), "fused": WatchFused(),
              "exposed_fused": WatchFused(), "half_fused": WatchFused()}
    for i, (job, b, row) in enumerate(zip(jobs, inputs, rows, strict=True)):
        info, net, prior = row
        last = i+1 == len(jobs)
        ref = traced(b)
        charges = {}
        for arm, state in (*states.items(), ("cold_fused", WatchFused())):
            expose = None
            if edit:
                expose = lambda bits: bits.__setitem__(-1, b.bits[-1])
            elif arm == "exposed_fused" or (arm == "half_fused" and i % 2):
                expose = touch
            c = verify(state, job, b, ref, expose)
            if last or arm == "cold_fused":
                c.update(state.close())
                assert state.parts is None
            if arm != "cold_fused":
                # All quote computations, failures, observer and bridge costs
                # match Walk. Its initialization lives in the new stream now.
                q = prior["walk"].copy()
                del q["q_init"], q["q_pass"]
                assert bill(c) == q
            if arm in ("direct", "fused"):
                charges[arm] = c
            net[arm] = info["body"] + c.total()
        f = charges["fused"]
        assert bill(f) == bill(charges["direct"])
        net["stored_fused"] = net["fused"] + net["stored"] - net["walk"]
        for m in ("wide", "unit"):
            net[m+"_fused"] = net["fused"] + net[m+"_walk"] - net["walk"]
        net["spill_fused"] = net["stored_fused"] + net["spill"] - net["count"]
        info["direct_fee"] = charges["direct"].total()
        info["fused_fee"] = f.total()
        yield info, net, charges


def series(j, name, bank, blocks):
    yield from previous.series(j, name, bank, blocks)
    for label, jobs, archive in old.short(j, bank, blocks, offset=OFFSET):
        yield "trial_new_" + label, jobs, archive
    for label, jobs in samples(j):
        yield label, jobs, None


def compare(j):
    name = "single" if j == 1 else "tall"
    blocks = {}
    for stem, groups in (("quotes", quote_inputs.sources), ("counts", count_inputs.sources),
                         ("joint", previous.sources), ("handoff", sources)):
        data = old.read_blocks(old.HERE / f"{stem}-work-{name}.log", groups(j))
        assert blocks.keys().isdisjoint(data)
        blocks.update(data)
    reference = {p[1]: (int(p[2]), dict(t.split("=") for t in p[3:])) for p in
                 (line.split() for line in (old.HERE / f"joint-compare-{name}.log").read_text().splitlines())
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
        controls = old.paired(jobs, inputs, previous.include_fees(before), edit)
        runs = previous.paired(jobs, inputs, controls, edit)
        rows = list(paired(jobs, inputs, runs, edit))
        assert archive is None or next(archive, None) is None
        count += len(rows)
        items += sum(b.count for b in inputs)
        totals = {k: sum(v[k] for v, _, _ in rows)
                  for k in ("n", "plain", "starts", "body", "record", "calls", "inline_fee",
                            "scalar", "record_fee", "walk_fee", "direct_fee", "fused_fee")}
        for m in SHOW:
            totals[m] = f"{sum(r[m]<0 for _, r, _ in rows)}/{sum(r[m] for _, r, _ in rows)}"
        if not label.startswith("trial_"):
            batches, prior = reference.pop(label)
            assert len(rows) == batches and all(str(totals[k]) == v for k, v in prior.items())
        print("net", label, len(rows), *(f"{k}={v}" for k, v in totals.items()), flush=True)
        for arm in ("direct", "fused"):
            fees = Counter()
            for _, _, account in rows:
                fees.update(account[arm])
            print("fee", label, arm, fees.total(), *(f"{k}={v}" for k, v in sorted(fees.items())))
        if label.startswith(("trial_new_forward", "trial_new_draws", "trial_new_tiny",
                             "trial_next0_")) or label == "budget":
            for info, net, _ in rows:
                print("batch", label, *(f"{k}={info[k]}" for k in (
                    "first", "n", "hits", "floor", "calls", "body", "walk_fee", "fused_fee")),
                    *(f"{k}={net[k]}" for k in ("fresh", "count", "walk", "direct", "fused",
                                                "stored_fused", "cold_walk", "cold_fused")))
    assert not reference
    print(name, "batches", count, "items", items)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B handoff_compare.py single|tall")
    compare(1 if sys.argv[1] == "single" else 3)
