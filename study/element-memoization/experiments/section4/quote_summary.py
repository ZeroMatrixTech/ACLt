# SPDX-License-Identifier: Apache-2.0
"""Verify archived receipts and summarize paired timings without the native module."""

from collections import defaultdict
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).parent
ARMS = ("stub", "common", "columns", "scalar", "local")
SHOW = ("fresh", "held", "bank", "inline", "scalar", "inline_local", "inline_scalar",
        "bank_scalar", "static_inline_scalar", "scalar_wide", "scalar_unit",
        "free_quotes", "scan_only")


def read(stem):
    return (HERE / f"quotes-{stem}.log").read_text().splitlines()


def numbers(parts):
    return {k: int(v) for k, v in (p.split("=") for p in parts)}


def verify(name):
    rows, wins = {}, {}
    bills, groups = defaultdict(dict), defaultdict(list)
    *lines, last = read("compare-" + name)
    for line in lines:
        kind, label, *fields = line.split()
        if kind == "net":
            assert label not in rows
            net = rows[label] = {"batches": int(fields[0])}
            wins[label] = {}
            for entry in fields[1:]:
                k, value = entry.split("=")
                if "/" in value:
                    n, value = value.split("/")
                    wins[label][k] = int(n)
                net[k] = int(value)
        elif kind == "fee":
            arm, total, *parts = fields
            assert sum(numbers(parts).values()) == int(total)
            bills[label][arm] = int(total)
        else:
            assert kind == "batch"
            groups[label].append(numbers(fields))

    count, items, calls = (sum(r[k] for r in rows.values()) for k in ("batches", "n", "calls"))
    assert last == f"{name} batches {count} items {items}"
    print(name, "streams", len(rows), "batches", count, "items", items, "calls", calls)
    for label, net in rows.items():
        q = bills[label]
        for m in ARMS:
            diff = q[m] - q["original"]
            assert net[m] == net["fresh"] + diff
            assert net["inline_" + m] == net["inline"] + diff
        for m in ("bank", "static_inline"):
            assert net[m+"_scalar"] == net[m] + q["scalar"] - q["original"]
        assert net["inline_scalar"] == net["body"] + net["inline_fee"]
        assert net["free_quotes"] == net["inline"] - q["original"]
        assert net["scan_only"] == net["body"] + net["record"]
    for label, lines in groups.items():
        assert len(lines) == rows[label]["batches"]
        for m in ("original", *ARMS):
            assert sum(r["q_"+m] for r in lines) == bills[label][m]
        for m in ("body", "inline", "fresh", "inline_scalar", "bank_scalar", "calls"):
            assert sum(r[m] for r in lines) == rows[label][m]
        if label.startswith("forward"):
            assert [r["hits"] for r in lines] == list(range(101))
            # The original candidate floor, never a new gate on the record.
            for f in sorted({r["floor"] for r in lines}, reverse=True):
                part = [r for r in lines if r["floor"] == f]
                print("floor", name, label, f, part[0]["hits"], part[-1]["hits"],
                      *(f"{m}={sum(r[m]<0 for r in part)}/{sum(r[m] for r in part)}"
                        for m in ("fresh", "inline", "inline_scalar", "bank_scalar")))
    live = read("live-" + name)
    assert len(live) == 5
    for line in live:
        label, _, tasks, _, starts, _, fee = line.split()
        assert rows[label]["starts"] == int(starts) and rows[label]["inline_fee"] == int(fee)
        print("live", name, label, tasks, starts, fee)
    for family, lengths in (("reserve", (128, 256, 512)), ("block", (128, 256, 512, 1024, 2048, 8192))):
        for n in lengths:
            seq = [f"{family}{k}_{n}" for k in range(4)]
            for k, label in enumerate(seq):
                assert all(rows[label][m] == rows[f"{family}{k}_128"][m]
                           for m in ("n", "body", "plain", "starts"))
            print("alt", name, family, n, "batches", sum(rows[l]["batches"] for l in seq),
                  "profitable_streams/batches/net",
                  *(f"{m}={sum(rows[l][m]<0 for l in seq)}/{sum(wins[l][m] for l in seq)}/"
                    f"{sum(rows[l][m] for l in seq)}" for m in SHOW))
    for label in ("block0_256", "budget", "shape", "last_bit", "forward128", "descending128", "shuffle128"):
        print("bill", name, label, *(f"{k}={v}" for k, v in bills[label].items()))


def timing(name, mode):
    first, *lines = read(mode+"-"+name)
    cc, = [float(s.split()[-1]) for s in read("build") if s.startswith("_tail_source ")]
    once = cc + int(first.split()[-1])/1e6
    groups = defaultdict(list)
    for line in lines:
        label, count, tasks, repeats, *parts = line.split()
        groups[label, count, tasks, int(repeats)].append(numbers(parts))
    assert len(groups) == (3 if mode == "cpu" else 9)
    for (label, count, tasks, repeats), trials in groups.items():
        a, b, c, d = trials
        assert list(a) == list(b)[::-1] and list(c) == list(d)[::-1]
        assert list(c) == list(a)[len(a)//2:] + list(a)[:len(a)//2]
        ms = {m: median(r[m] for r in trials)/repeats/1e6 for m in a}
        print(mode, name, label, count, tasks, "median_ms", *(f"{k}={v:.3f}" for k, v in ms.items()))
        refs = ("fresh",) if mode == "setup" else ("recursive", "raw", "fresh", "bank", "inline")
        for ref in refs:
            print("faster_than_" + ref, mode, name, label,
                  *(f"{m}={sum(r[m]<r[ref] for r in trials)}/4" for m in a if m != ref))
        if mode == "cpu":
            print("with_build_ms", name, label,
                  *(f"{k}={v+(0 if k=='recursive' else once):.3f}" for k, v in ms.items()))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B quote_summary.py")
    for shape in ("single", "tall"):
        verify(shape)
        for source in ("setup", "cpu"):
            timing(shape, source)
