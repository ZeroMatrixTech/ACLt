# SPDX-License-Identifier: Apache-2.0
"""Requote every batch, check the installed objects, reconcile prior controls."""

from collections import Counter
import sys

from action_compare import HERE, build, downstream, read_blocks
from count_compare import short, streams
import count_inputs
from discovery import WORD
from entry import Emit, Span
from entry_checks import verify
from entry_compare import short_sources
import entry_inputs
import handoff_inputs
from hybrid import Hybrid
import hybrid_compare
import hybrid_inputs
import joint_inputs
from prep_compare import charges
from quote_compare import traced
import quote_inputs
from retain import Retain
from retain_checks import checked
import retain_inputs as inputs

CONTROLS = {"span": Span, "emit": Emit, "hybrid": Hybrid}
SHOW = ("fresh", *CONTROLS, "retain", "cold_retain", "stored_retain", "wide_retain",
        "runner_span", "runner_hybrid")
CHANGE = {"policy", "kind_check", "rewrite_actions", "replace_range",
          "invalidate", "deliver", "save", "install"}


def series(j, name, blocks):
    bank = build()
    yield from hybrid_compare.series(j, name, bank, blocks)
    yield from hybrid_compare.changed(j, name, bank, blocks)
    for label, jobs, archive in short(j, bank, blocks, offset=inputs.OFFSET):
        yield "keep_new_" + label, jobs, archive
    for label, jobs in inputs.samples(j):
        yield label, jobs, None
    yield from short_sources(j, bank, blocks, source=inputs.short_jobs)
    for order in ("forward", "reverse", "shuffle"):
        yield "keep_new_" + order + "512", inputs.changing(j, order), None


def paired(label, jobs, archive, blocks, j):
    batches = list(count_inputs.plain(jobs))
    if label == "last_bit":
        for i, b in enumerate(batches):
            b.bits[-1] = bool(i % 2)
    if archive is not None:
        assert batches == dict(streams(j))[label]
    state = Retain()
    controls = {m: cls() for m, cls in CONTROLS.items()}
    for i, (job, b) in enumerate(zip(jobs, batches, strict=True)):
        ref = traced(b)
        plan, calls, floors = ref
        old = None
        if archive is not None:
            old, _ = next(archive)
            assert old["stream"] == label and old["batch"] == i
        setup, fees = plan.costs.total(), charges(b.shape, plan)
        w = downstream(b, plan.path, blocks, old, setup, fees)
        body = w["other"] + w["control"] + w["after"]
        expose = None
        if label == "last_bit":
            expose = lambda bits: bits.__setitem__(-1, b.bits[-1])
        c, _, event = checked(state, job, b, ref, expose)
        costs = {m: verify(s, job, b, ref, expose) for m, s in controls.items()}
        if i+1 == len(jobs):
            c.update(state.close())
            for m, s in controls.items():
                costs[m].update(s.close())
        cold = Retain()
        restart = verify(cold, job, b, ref, expose)
        restart.update(cold.close())

        base = costs["hybrid"]
        assert all(c[k] == base[k] for k in (base.keys() | c.keys()) - CHANGE)
        assert base["invalidate"] == costs["span"]["invalidate"] == 42*(event in ("keep", "rebind"))
        if event == "keep":
            assert base["install"] in (62, 66)
            assert base.total()-c.total() == base["install"] + 55
        else:
            assert c.total()-base.total() == 7*(event == "rebind")
        # Give the historical standalone controls their original costs. Also
        # report both with the additional policy load and branch in this runner.
        net = {m: body+cost.total() for m, cost in costs.items()}
        net.update(fresh=body+setup+fees[2], retain=body+c.total(), cold_retain=body+restart.total())
        net["wide_retain"] = net["retain"] + w["wide"]
        net["stored_retain"] = net["retain"] + 4*WORD*(bool(c["q_start"]) + c["q_advance"]//3)
        for m in ("span", "hybrid"):
            net["runner_"+m] = net[m] + (WORD + 1)*bool(costs[m]["invalidate"])
        info = dict(first=b.first, n=b.count, hits=sum(b.bits), floor=floors[0] if floors else 0,
                    plain=w["plain"], body=body, starts=w["starts"], calls=len(calls))
        yield info, net, c, event
    assert archive is None or next(archive, None) is None


def compare(j):
    name = "single" if j == 1 else "tall"
    blocks, previous = {}, {}
    for stem, groups in (("quotes", quote_inputs.sources), ("counts", count_inputs.sources),
                         ("joint", joint_inputs.sources), ("handoff", handoff_inputs.sources),
                         ("entry", entry_inputs.sources), ("hybrid", hybrid_inputs.sources),
                         ("hybrid-changes", hybrid_inputs.change_sources),
                         ("retain", inputs.sources), ("retain-changes", inputs.change_sources)):
        data = read_blocks(HERE / f"{stem}-work-{name}.log", groups(j))
        assert blocks.keys().isdisjoint(data)
        blocks.update(data)
    for prefix in ("hybrid", "hybrid-changes"):
        for line in (HERE / f"{prefix}-compare-{name}.log").read_text().splitlines():
            if line.startswith("net "):
                _, label, length, *fields = line.split()
                previous[label] = int(length), dict(f.split("=") for f in fields)
    count = items = 0
    for label, jobs, archive in series(j, name, blocks):
        rows = list(paired(label, jobs, archive, blocks, j))
        totals = {k: sum(r[k] for r, *_ in rows) for k in ("n", "plain", "starts", "body", "calls")}
        fees, events = Counter(), Counter()
        for _, _, c, event in rows:
            fees.update(c)
            events[event] += 1
        for m in SHOW:
            totals[m] = f"{sum(x[m]<0 for _, x, *_ in rows)}/{sum(x[m] for _, x, *_ in rows)}"
        if not label.startswith("keep_"):
            length, old = previous.pop(label)
            assert length == len(rows)
            for k in ("n", "plain", "starts", "body", "calls", "fresh", *CONTROLS):
                assert str(totals[k]) == old[k], (label, k, totals[k], old[k])
            assert totals["cold_retain"] == old["cold_hybrid"]
        print("net", label, len(rows), *(f"{k}={v}" for k, v in totals.items()),
              *(f"{k}={events[k]}" for k in ("skip", "cold", "hit", "keep", "rebind")), flush=True)
        print("fee", label, fees.total(), *(f"{k}={v}" for k, v in sorted(fees.items())))
        if label.endswith("512") or label.startswith(("keep_new_", "keep_short_")) or label == "shape":
            for info, net, c, event in rows:
                print("batch", label, event, *(f"{k}={v}" for k, v in info.items()),
                      f"fee={c.total()}", *(f"{k}={net[k]}" for k in (*CONTROLS, "retain")))
        count += len(rows)
        items += totals["n"]
    assert not previous
    print(name, "batches", count, "items", items)


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in (["single"], ["tall"]):
        sys.exit("python3 -B retain_compare.py single|tall")
    compare(1 if sys.argv[1] == "single" else 3)
