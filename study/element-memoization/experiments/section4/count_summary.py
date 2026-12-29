# SPDX-License-Identifier: Apache-2.0
"""Check archived bills, event counts and paired timings without the native module."""

from collections import defaultdict
from pathlib import Path
from statistics import median
import sys

from quote_summary import numbers

HERE = Path(__file__).parent
SHOW = ("fresh", "held", "inline", "bank_scalar", "inline_scalar", "count", "once",
        "half", "exposed", "spill", "wide", "unit", "cold_scan", "cold_count")


def read(stem):
    return (HERE / f"counts-{stem}.log").read_text().splitlines()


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
            mode, total, *parts = fields
            components = numbers(parts)
            assert mode not in bills[label] and sum(components.values()) == int(total)
            bills[label][mode] = int(total)
            net = rows[label]
            batches = net["batches"]
            scanned, remainder = divmod(net["record"], 409)
            assert not remainder and components.get("r_check", 0) == 12 * scanned
            assert components["r_make"] == 3*batches and components["r_save"] == 8*batches
            assert components["r_pass"] == 16*batches and components["r_clear"] == 5*batches
            assert components["r_open"] == components["r_close"] == 6
            assert net[mode] == net["inline_scalar"] - net["record"] + int(total)
            if mode == "count":
                assert net["spill"] == net["count"] + 4*components.get("r_add", 0)
                assert components.get("record", 0) == (net["record"] if label == "last_bit"
                                                       else 8*scanned)
            if mode == "exposed":
                assert components.get("record", 0) == net["record"]
                assert components["r_invalid"] == 13*batches
        else:
            assert kind == "batch"
            groups[label].append(numbers(fields))

    count, items, calls = (sum(r[k] for r in rows.values()) for k in ("batches", "n", "calls"))
    assert last == f"{name} batches {count} items {items}"
    print(name, "streams", len(rows), "batches", count, "items", items, "calls", calls)
    for label, r in rows.items():
        assert r["inline_scalar"] == r["body"] + r["inline_fee"]
        assert set(bills[label]) == {"count", "once", "half", "exposed"}
    for label, lines in groups.items():
        assert len(lines) == rows[label]["batches"]
        assert sum(r["charge"] for r in lines) == bills[label]["count"]
        for r in lines:
            assert r["count"] == r["body"] + r["inline_fee"] - r["record"] + r["charge"]
        for m in set(lines[0]) - {"first", "floor", "hits", "charge"}:
            assert sum(r[m] for r in lines) == rows[label][m]
            if m in wins[label]:
                assert sum(r[m]<0 for r in lines) == wins[label][m]
        if label.startswith("forward"):
            assert [r["hits"] for r in lines] == list(range(101))
            for f in sorted({r["floor"] for r in lines}, reverse=True):
                part = [r for r in lines if r["floor"] == f]
                print("floor", name, label, f, part[0]["hits"], part[-1]["hits"],
                      *(f"{m}={sum(r[m]<0 for r in part)}/{sum(r[m] for r in part)}"
                        for m in ("inline_scalar", "count")))
        if label.startswith("draws"):
            print("draws", name, label, "min", min(r["hits"] for r in lines),
                  "max", max(r["hits"] for r in lines))
    live = read("live-" + name)
    assert len(live) == 6
    for line in live:
        label, _, tasks, _, starts, _, fee = line.split()
        assert rows[label]["starts"] == int(starts)
        assert rows[label]["count"] == rows[label]["body"] + int(fee)
        print("live", name, label, tasks, starts, fee)
    for family in ("prior_block", "block"):
        for n in (128, 256, 512, 1024, 2048, 8192):
            seq = [f"{family}{k}_{n}" for k in range(4)]
            for k, label in enumerate(seq):
                assert all(rows[label][m] == rows[f"{family}{k}_128"][m]
                           for m in ("n", "body", "plain", "starts"))
                assert bills[label]["count"] == 31 + 57 * rows[label]["batches"]
                assert bills[label]["once"] == bills[label]["count"] + 391
            print("alt", name, family, n, "batches", sum(rows[l]["batches"] for l in seq),
                  "profitable_streams/batches/net",
                  *(f"{m}={sum(rows[l][m]<0 for l in seq)}/{sum(wins[l][m] for l in seq)}/"
                    f"{sum(rows[l][m] for l in seq)}" for m in SHOW))
    for label, r in rows.items():
        if "block" not in label:
            print("stream", name, label, "calls", r["calls"], "batches", r["batches"],
                  *(f"{m}={wins[label][m]}/{r[m]}" for m in SHOW))


def timing(name, mode):
    first, *lines = read(mode+"-"+name)
    cc, = [float(s.split()[-1]) for s in read("build") if s.startswith("_tail_source ")]
    once = cc + int(first.split()[-1])/1e6
    groups = defaultdict(list)
    for line in lines:
        label, count, tasks, repeats, *parts = line.split()
        groups[label, count, tasks, int(repeats)].append(numbers(parts))
    assert len(groups) == 4
    for (label, count, tasks, repeats), trials in groups.items():
        a, b, c, d = trials
        assert list(a) == list(b)[::-1] and list(c) == list(d)[::-1]
        assert list(c) == list(a)[len(a)//2:] + list(a)[:len(a)//2]
        ms = {m: median(r[m] for r in trials)/repeats/1e6 for m in a}
        print(mode, name, label, count, tasks, "median_ms", *(f"{k}={v:.3f}" for k, v in ms.items()))
        print("count_faster", mode, name, label,
              *(f"{m}={sum(r['count']<r[m] for r in trials)}/4" for m in a if m != "count"))
        if mode == "cpu":
            print("with_build_ms", name, label,
                  *(f"{k}={v+(0 if k=='recursive' else once):.3f}" for k, v in ms.items()))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B count_summary.py")
    for shape in ("single", "tall"):
        verify(shape)
        for source in ("setup", "cpu"):
            timing(shape, source)
