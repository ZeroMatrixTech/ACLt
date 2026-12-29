# SPDX-License-Identifier: Apache-2.0
"""Pair Hybrid with the original generator and the previous charged strategies."""

import sys

import count_compare as old
import entry_compare as entry
from entry_checks import verify
from handoff_compare import touch
from hybrid import Hybrid
from hybrid_inputs import OFFSET, change_sources, changing, samples, short_jobs, sources
from quote_compare import traced

SHOW = (*entry.SHOW, "hybrid", "cold_hybrid", "exposed_hybrid", "half_hybrid",
        "stored_hybrid", "spill_hybrid", "wide_hybrid", "unit_hybrid")
BUILD = {"compute", "bounds", "emit", "deliver_actions"}


def series(j, name, bank, blocks):
    yield from entry.series(j, name, bank, blocks)
    for label, jobs, archive in old.short(j, bank, blocks, offset=OFFSET):
        yield "mix_new_" + label, jobs, archive
    for label, jobs in samples(j):
        yield label, jobs, None
    yield from entry.short_sources(j, bank, blocks, source=short_jobs)


def paired(jobs, batches, rows, edit):
    states = {name: Hybrid() for name in ("hybrid", "exposed_hybrid", "half_hybrid")}
    for i, (job, b, row) in enumerate(zip(jobs, batches, rows, strict=True)):
        info, net, fees = row
        ref = traced(b)
        for arm, state in (*states.items(), ("cold_hybrid", Hybrid())):
            expose = None
            if edit:
                expose = lambda bits: bits.__setitem__(-1, b.bits[-1])
            elif arm == "exposed_hybrid" or (arm == "half_hybrid" and i % 2):
                expose = touch
            c = verify(state, job, b, ref, expose)
            if i+1 == len(jobs) or arm == "cold_hybrid":
                c.update(state.close())
                assert state.parts is None and state.slot is None
            if arm == "hybrid":
                # All costs outside the builder must match, even on a miss.
                span = fees["span"]
                assert all(c[k] == span[k] for k in (span.keys() | c.keys()) - BUILD)
                assert bool(c["deliver_actions"]) == bool(span["compute"])
                fees[arm] = c
                info["hybrid_fee"] = c.total()
            net[arm] = info["body"] + c.total()
        for m in ("wide", "unit", "stored", "spill"):
            net[m+"_hybrid"] = net["hybrid"] + net[m+"_span"] - net["span"]
        yield info, net, fees


def changed(j, name, bank, blocks):
    for order in ("forward", "reverse", "shuffle"):
        yield "mix_new_" + order + "512", changing(j, order), None


def compare(j, changes):
    name = "single" if j == 1 else "tall"
    if changes:
        extra, more, previous = ("hybrid-changes", change_sources), changed, None
    else:
        extra, more, previous = ("hybrid", sources), series, "entry"
    rows = entry.streams(j, name, extra=(extra,), more=more, further=paired)
    entry.report(name, rows, previous, "mix_", (*entry.ARMS, "hybrid"), SHOW,
                 extra_columns=("stored_hybrid", "cold_hybrid"), detail_suffix="512")


if __name__ == "__main__":
    if (not __debug__ or sys.argv[1:2] not in (["single"], ["tall"])
            or sys.argv[2:] not in ([], ["--changes"])):
        sys.exit("python3 -B hybrid_compare.py single|tall [--changes]")
    compare(1 if sys.argv[1] == "single" else 3, bool(sys.argv[2:]))
