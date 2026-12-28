# SPDX-License-Identifier: Apache-2.0
"""Reconcile search changes and report receipts without loading any extension."""

from collections import defaultdict
from pathlib import Path
from statistics import median
import sys

from quote_summary import numbers

HERE = Path(__file__).parent
SHOW = ("fresh", "held", "inline_scalar", "count", "joint", "walk", "scan_walk",
        "exposed_walk", "half_walk", "cold_count", "cold_walk", "stored", "wide_walk",
        "unit_walk", "no_quote")


def read(stem):
    return (HERE / f"joint-{stem}.log").read_text().splitlines()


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
            components = numbers(parts)
            assert arm not in bills[label] and sum(components.values()) == int(total)
            bills[label][arm] = int(total)
            r = rows[label]
            assert r[arm] == r["count"] - r["scalar"] + int(total)
            assert components.get("q_trace", 0) == 2 * (r["record"]//409) + r["calls"]
            if arm == "walk":
                assert r["stored"] == r[arm] + 8 * (
                    components.get("q_start", 0)//3 + components.get("q_advance", 0)//3)
        else:
            assert kind == "batch"
            groups[label].append(numbers(fields))
    count, items, calls = (sum(r[k] for r in rows.values()) for k in ("batches", "n", "calls"))
    assert last == f"{name} batches {count} items {items}"
    print(name, "streams", len(rows), "batches", count, "items", items, "calls", calls)
    for label, r in rows.items():
        assert set(bills[label]) == {"joint", "walk"}
        assert r["count"] == r["inline_scalar"] - r["record"] + r["record_fee"]
        assert r["no_quote"] == r["count"] - r["scalar"]
        assert r["walk"] == r["body"] + r["walk_fee"]
        assert r["walk"] - r["count"] == r["scan_walk"] - r["inline_scalar"]
    for label, lines in groups.items():
        assert len(lines) == rows[label]["batches"]
        for m in set(lines[0]) - {"first", "floor", "hits"}:
            v = bills[label][m[2:]] if m.startswith("q_") else rows[label][m]
            assert sum(r[m] for r in lines) == v
            if m in wins[label]:
                assert sum(r[m]<0 for r in lines) == wins[label][m]
        for r in lines:
            assert r["walk"] - r["count"] == r["q_walk"] - r["scalar"]
            assert r["joint"] - r["count"] == r["q_joint"] - r["scalar"]
        if label.startswith("new_forward"):
            assert [r["hits"] for r in lines] == list(range(101))
            for n in sorted({r["calls"] for r in lines}):
                group = [r for r in lines if r["calls"] == n]
                print("calls", name, label, n, "batches", len(group),
                      *(f"{m}={sum(r[m] for r in group)}" for m in
                        ("scalar", "q_joint", "q_walk", "count", "walk")))
        if label.startswith("new_draws"):
            print("draws", name, label, "min", min(r["hits"] for r in lines),
                  "max", max(r["hits"] for r in lines))
    live = read("live-" + name)
    assert len(live) == 6
    for line in live:
        label, _, tasks, _, starts, _, fee = line.split()
        assert rows[label]["starts"] == int(starts) and rows[label]["walk_fee"] == int(fee)
        print("live", name, label, tasks, starts, fee)
    for family in ("prior_block", "block", "next"):
        for n in (128, 256, 512, 1024, 2048, 8192):
            seq = [f"{family}{k}_{n}" for k in range(4)]
            for k, label in enumerate(seq):
                r = rows[label]
                assert all(r[m] == rows[f"{family}{k}_128"][m]
                           for m in ("n", "body", "plain", "starts"))
                assert r["calls"] == 5 * r["batches"]
                assert bills[label]["walk"] == 83*r["batches"] + (294-83) + 12
                assert bills[label]["joint"] - bills[label]["walk"] == 9*r["batches"]
            print("alt", name, family, n, "batches", sum(rows[l]["batches"] for l in seq),
                  "profitable_streams/batches/net",
                  *(f"{m}={sum(rows[l][m]<0 for l in seq)}/{sum(wins[l][m] for l in seq)}/"
                    f"{sum(rows[l][m] for l in seq)}" for m in SHOW))
    for label, r in rows.items():
        if label.startswith("new_") or label in ("shape", "budget", "last_bit"):
            print("stream", name, label, "calls", r["calls"], "batches", r["batches"],
                  *(f"{m}={wins[label][m]}/{r[m]}" for m in SHOW))


def timing(name, mode, *, read=read, new_arms=("joint", "walk"), group_count=4):
    first, *lines = read(mode+"-"+name)
    cc, = [float(s.split()[-1]) for s in read("build") if s.startswith("_tail_source ")]
    once = cc + int(first.split()[-1])/1e6
    groups = defaultdict(list)
    for line in lines:
        label, count, tasks, repeats, *parts = line.split()
        groups[label, count, tasks, int(repeats)].append(numbers(parts))
    assert len(groups) == group_count
    for (label, count, tasks, repeats), trials in groups.items():
        a, b, c, d = trials
        assert list(a) == list(b)[::-1] and list(c) == list(d)[::-1]
        assert list(c) == list(a)[len(a)//2:] + list(a)[:len(a)//2]
        ms = {m: median(r[m] for r in trials)/repeats/1e6 for m in a}
        print(mode, name, label, count, tasks, "median_ms", *(f"{k}={v:.3f}" for k, v in ms.items()))
        for new in new_arms:
            print(new+"_faster", mode, name, label,
                  *(f"{m}={sum(r[new]<r[m] for r in trials)}/4" for m in a if m != new))
        if mode == "cpu":
            print("with_build_ms", name, label,
                  *(f"{k}={v+(0 if k=='recursive' else once):.3f}" for k, v in ms.items()))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B joint_summary.py")
    for shape in ("single", "tall"):
        verify(shape)
        for source in ("setup", "cpu"):
            timing(shape, source)
