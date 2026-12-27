# SPDX-License-Identifier: Apache-2.0
"""Check preparation bills, split the distinct-count grid and summarize CPU logs."""

from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path
from statistics import median
import sys

from action_table import Actions, MODES
from prep_streams import ALT, SHAPES
from preparation import fresh
from root_summary import ledger

HERE = Path(__file__).parent


def read(stem):
    return (HERE / f"actions-{stem}.log").read_text().splitlines()


def numbers(fields):
    return {k: int(v.split("/")[-1]) for k, v in (f.split("=") for f in fields)}


def verify(name):
    totals, grids = {}, defaultdict(list)
    events, static_body = {}, {}
    for line in read("compare-" + name):
        kind, label, *fields = line.split()
        if kind == "net":
            net = totals[label] = numbers(fields[1:])
            assert net["body"] + net["quote"] == net["before_table"]
            assert net["before_table"] + net["build"] + net["install"] == net["fresh"]
            for m in ("span", "bound", "inline"):
                assert net[m] + net["move"] == net[m + "_move"]
        elif kind == "fee":
            mode, _, hit, _, miss, _, total, *parts = fields
            assert int(total) == sum(numbers(parts).values())
            net = totals[label]
            if mode == "inline":
                events[label] = int(hit), int(miss)
            if mode == "span":
                assert net["static_span"] == net["static"] - net["build"] + int(total)
            if mode.startswith("static_"):
                rest = net[mode] - int(total)
                assert static_body.setdefault(label, rest) == rest
            else:
                assert net[mode] == net["before_table"] + int(total) + (
                    net["install"] if mode in MODES else 0)
            if label in ("up256", "permuted256", "changed256", "shape"):
                print("reuse", name, label, mode, hit, miss, "after_quote", total)
        elif kind == "batch" and label.startswith("up"):
            grids[label].append(numbers(fields[:fields.index("reuse")]))
    live = read("live-" + name)
    assert len(live) == 5
    for line in live:
        label, _, _, tasks, _, starts, _, warm, _, bill = line.split()
        net = totals[label]
        hit, miss = events[label]
        assert int(tasks) == (hit + miss)*256 and int(warm) == hit
        assert int(starts) == net["starts"] and net["body"] + int(bill) == net["inline"]
        print("live", name, label, tasks, starts, warm, bill)
    for n in (128, 256, 512, 1024, 16384):
        net = totals[f"again{n}"]
        assert all(net[k] == totals["again128"][k] for k in ("plain", "starts", "body", "n"))
        print("alt", name, n, "body", net["body"], "before_table", net["before_table"],
              "saving_vs_fresh", *(f"{m}={net['fresh']-net[m]}" for m in (*MODES, "bound", "inline")))
    for n in (128, 256, 512):
        seq = [totals[f"reserve{k}_{n}"] for k in range(4)]
        for k, net in enumerate(seq):
            assert all(net[m] == totals[f"reserve{k}_128"][m] for m in (
                "plain", "starts", "body", "n"))
        print("reserve", name, n, "profitable_streams/total",
              *(f"{m}={sum(t[m]<0 for t in seq)}/{sum(t[m] for t in seq)}"
                for m in ("fresh", "index", "held", "bank", "span", "bound", "inline",
                          "static_inline", "before_table")))
    for label, rows in grids.items():
        assert [r["hits"] for r in rows] == list(range(101))
        for order in ("up", "down", "permuted"):
            net = totals[label.replace("up", order)]
            for k in ("plain", "quote", "build", "install", "body", "fresh", "direct", "bank"):
                assert net[k] == totals[label][k]
        for k in ("quote", "build", "install", "body", "fresh", *MODES, "bound", "inline"):
            assert sum(r[k] for r in rows) == totals[label][k]
        for f, group in groupby(rows, lambda r: r["floor"]):
            part = list(group)
            print("floor", name, label, f, part[0]["hits"], part[-1]["hits"],
                  *(f"{m}={sum(r[m]<0 for r in part)}/{sum(r[m] for r in part)}"
                    for m in ("fresh", "bank", "span", "bound", "inline")))


def archive(j, name):
    long = [(k, r) for k, r in sorted(ledger().items()) if k[1:] == (20000, 50)]
    stream = long[(j-1)//2::2]
    assert len(stream) == 6
    states = {m: Actions(m) for m in MODES}
    costs = Counter()
    for (first, n, _), r in stream:
        plan = fresh(n, ALT, SHAPES[j])
        assert r["setup"] == 1360
        costs["fresh"] += r["fused"]
        for m, state in states.items():
            current = state.prepare(n, list(ALT), SHAPES[j])
            costs[m] += r["fused"] + current.costs.total() - plan.costs.total()
    for m, state in states.items():
        costs[m] += state.close().total()
    print("archive", name, len(stream), *(f"{m}={v}" for m, v in costs.items()))


def timing(name, source):
    header, *lines = read(source + "-" + name)
    trials = defaultdict(list)
    for line in lines:
        label, batches, tasks, times, *parts = line.split()
        trials[label, batches, tasks, int(times)].append(numbers(parts))
    assert len(trials) == (4 if source != "setup" else 7)
    if source != "setup":
        cc, = [float(s.split()[-1]) for s in read("build") if s.startswith("_tail_source ")]
        native_ms = cc + int(header.split()[4])/1e6
        static_ms = int(header.split()[6])/1e6
    for (label, batches, tasks, times), runs in trials.items():
        a, b, c, d = runs
        assert list(a) == list(b)[::-1] and list(c) == list(d)[::-1]
        assert list(c) == list(a)[len(a)//2:] + list(a)[:len(a)//2]
        ms = {m: median(r[m] for r in runs)/times/1e6 for m in a}
        print(source, name, label, batches, tasks, "median_ms",
              *(f"{k}={v:.3f}" for k, v in ms.items()))
        refs = ("fresh", "raw", "recursive") if source != "setup" else ("fresh",)
        for ref in refs:
            print("faster_than_" + ref, source, name, label,
                  *(f"{k}={sum(r[k]<r[ref] for r in runs)}/4" for k in a if k != ref))
        if source != "setup":
            def once(k):
                if k == "recursive":
                    return 0
                return static_ms if k.startswith("static") else native_ms
            print("with_build_ms", source, name, label, *(f"{k}={v+once(k):.3f}" for k, v in ms.items()))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B action_summary.py")
    for j, name in ((1, "single"), (3, "tall")):
        verify(name)
        archive(j, name)
        for source in ("setup", "cpu", "inline"):
            timing(name, source)
