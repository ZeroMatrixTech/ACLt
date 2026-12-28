# SPDX-License-Identifier: Apache-2.0
"""Paired execution and receipts relative to Plain, including disjoint short streams."""

from collections import Counter
from pathlib import Path
import sys

import _tail_source

import count_compare as old
import count_inputs as inputs
from discovery import WORD
from entry_checks import Emit, Span, WatchEarly, verify
from entry_inputs import OFFSET, samples, short_jobs, sources
import handoff_compare as prior
import joint_compare as joint
from prep_compare import Audit, execute, fresh
from prep_streams import binding
from quote_compare import bill, measured, traced
import quote_inputs

ARMS = {"early": WatchEarly, "span": Span, "emit": Emit}
SHOW = (*prior.SHOW, *ARMS, "cold_span", "cold_emit", "exposed_span", "half_span",
        "stored_span", "spill_span", "wide_span", "unit_span")


def paired(jobs, batches, rows, edit):
    states = {name: cls() for name, cls in ARMS.items()}
    states.update(exposed_span=Span(), half_span=Span())
    for i, (job, b, row) in enumerate(zip(jobs, batches, rows, strict=True)):
        info, net, previous = row
        last = i+1 == len(jobs)
        ref = traced(b)
        charges = {}
        q = bill(previous["fused"])
        for arm, state in (*states.items(), ("cold_span", Span()), ("cold_emit", Emit())):
            expose = None
            if edit:
                expose = lambda bits: bits.__setitem__(-1, b.bits[-1])
            elif arm == "exposed_span" or (arm == "half_span" and i % 2):
                expose = prior.touch
            c = verify(state, job, b, ref, expose)
            if last or arm.startswith("cold_"):
                c.update(state.close())
                assert state.parts is None
            if arm == "early":
                assert bill(c) == q
            elif not arm.startswith("cold_"):
                expected = q.copy()
                del expected["q_bridge"], expected["q_mode"], expected["q_fall_test"]
                if expected["q_load"]:
                    expected["q_load"] -= WORD
                assert bill(c) == expected
            if arm in ARMS:
                charges[arm] = c
                info[arm+"_fee"] = c.total()
            net[arm] = info["body"] + c.total()
        for m in ("wide", "unit", "stored"):
            net[m+"_span"] = net["span"] + net[m+"_fused"] - net["fused"]
        net["spill_span"] = net["stored_span"] + 2 * WORD * charges["span"]["r_add"]
        yield info, net, charges


def short_sources(j, bank, blocks, *, source=short_jobs):
    audit = Audit(Path(_tail_source.__file__).parent)
    for label, jobs in source(j):
        for b in inputs.plain(jobs):
            ref = fresh(b.count, b.bits, b.shape)
            work = execute(bank, audit, b, ref, fresh(b.count, b.bits, b.shape))
            assert b.first not in blocks
            blocks[b.first] = binding(b, ref), work
        yield label, jobs, None


def series(j, name, bank, blocks):
    yield from prior.series(j, name, bank, blocks)
    for label, jobs, archive in old.short(j, bank, blocks, offset=OFFSET):
        yield "gate_new_" + label, jobs, archive
    for label, jobs in samples(j):
        yield label, jobs, None
    yield from short_sources(j, bank, blocks)


def streams(j, name, *, extra=(), more=series, further=None):
    """Replay the same controls before any optional additional comparisons."""
    blocks = {}
    for stem, groups in (("quotes", quote_inputs.sources), ("counts", inputs.sources),
                         ("joint", joint.sources), ("handoff", prior.sources), ("entry", sources),
                         *extra):
        data = old.read_blocks(old.HERE / f"{stem}-work-{name}.log", groups(j))
        assert blocks.keys().isdisjoint(data)
        blocks.update(data)
    bank = old.build()
    for label, jobs, archive in more(j, name, bank, blocks):
        batches = list(inputs.plain(jobs))
        edit = label == "last_bit"
        if edit:
            for i, b in enumerate(batches):
                b.bits[-1] = bool(i % 2)
        if archive is not None:
            assert batches == dict(old.streams(j))[label]
        before = measured(batches, old.run(label, batches, bank, blocks, archive))
        controls = old.paired(jobs, batches, joint.include_fees(before), edit)
        runs = joint.paired(jobs, batches, controls, edit)
        base = prior.paired(jobs, batches, runs, edit)
        rows = paired(jobs, batches, base, edit)
        if further is not None:
            rows = further(jobs, batches, rows, edit)
        yield label, list(rows)
        assert archive is None or next(archive, None) is None


def report(name, rows_by_label, reference_stem, prefix, arms, show, *,
           extra_columns=(), detail_suffix=()):
    details = tuple(prefix + part for part in (
        "new_forward", "new_draws", "new_tiny", "short_", "next0_"))
    reference = {}
    if reference_stem is not None:
        path = old.HERE / f"{reference_stem}-compare-{name}.log"
        reference = {p[1]: (int(p[2]), dict(t.split("=") for t in p[3:]))
                     for p in (line.split() for line in path.read_text().splitlines()) if p[0] == "net"}
    count = items = 0
    for label, rows in rows_by_label:
        count += len(rows)
        items += sum(v["n"] for v, _, _ in rows)
        totals = {k: sum(v[k] for v, _, _ in rows)
                  for k in ("n", "plain", "starts", "body", "record", "calls", "inline_fee",
                            "scalar", "record_fee", "walk_fee", "direct_fee", "fused_fee",
                            *(arm+"_fee" for arm in arms))}
        for m in show:
            totals[m] = f"{sum(r[m]<0 for _, r, _ in rows)}/{sum(r[m] for _, r, _ in rows)}"
        if not label.startswith(prefix):
            length, previous = reference.pop(label)
            assert len(rows) == length and all(str(totals[k]) == v for k, v in previous.items())
        print("net", label, len(rows), *(f"{k}={v}" for k, v in totals.items()), flush=True)
        for arm in arms:
            fees = Counter()
            for _, _, account in rows:
                fees.update(account[arm])
            print("fee", label, arm, fees.total(), *(f"{k}={v}" for k, v in sorted(fees.items())))
        if label.startswith(details) or label == "budget" or label.endswith(detail_suffix):
            for info, net, _ in rows:
                print("batch", label, *(f"{k}={info[k]}" for k in (
                    "first", "n", "hits", "floor", "calls", "body", "fused_fee",
                    *(arm+"_fee" for arm in arms))),
                    *(f"{k}={net[k]}" for k in ("fresh", "walk", "fused", *arms,
                                                "stored_span", "cold_span", "cold_emit", *extra_columns)))
    assert not reference
    print(name, "batches", count, "items", items)


def compare(j):
    name = "single" if j == 1 else "tall"
    report(name, streams(j, name), "handoff", "gate_", ARMS, SHOW)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B entry_compare.py single|tall")
    compare(1 if sys.argv[1] == "single" else 3)
