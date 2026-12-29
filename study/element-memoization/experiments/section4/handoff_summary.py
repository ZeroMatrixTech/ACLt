# SPDX-License-Identifier: Apache-2.0
"""Reconcile per-batch, per-arm, live and aggregate ledgers without native code."""

from collections import defaultdict
from pathlib import Path
import sys

from joint_summary import numbers, timing

HERE = Path(__file__).parent
SHOW = ("fresh", "held", "count", "joint", "walk", "direct", "fused",
        "cold_walk", "cold_fused", "scan_walk", "exposed_fused", "half_fused",
        "stored_fused", "spill_fused", "wide_fused", "unit_fused")
FAMILIES = ("prior_block", "block", "next", "trial_next")


def read(stem):
    return (HERE / f"handoff-{stem}.log").read_text().splitlines()


def load(name):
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
            bills[label][arm] = components
            r = rows[label]
            assert r[arm] == r["body"] + int(total) and r[arm + "_fee"] == int(total)
            assert components.get("q_trace", 0) == 2 * (r["record"]//409) + r["calls"]
            if arm == "fused":
                assert r["stored_fused"] == r[arm] + 8 * (
                    components.get("q_start", 0)//3 + components.get("q_advance", 0)//3)
        else:
            assert kind == "batch"
            groups[label].append(numbers(fields))
    count, items, calls = (sum(r[k] for r in rows.values()) for k in ("batches", "n", "calls"))
    assert last == f"{name} batches {count} items {items}"
    print(name, "streams", len(rows), "batches", count, "items", items, "calls", calls)
    for label, r in rows.items():
        assert set(bills[label]) == {"direct", "fused"}
        assert r["walk"] == r["body"] + r["walk_fee"]
        for m in ("unit", "wide"):
            assert r[m+"_walk"] - r["walk"] == r[m+"_fused"] - r["fused"]
        assert all(0 <= v <= r["batches"] for v in wins[label].values())
    for label, lines in groups.items():
        assert len(lines) == rows[label]["batches"]
        for m in set(lines[0]) - {"first", "floor", "hits"}:
            assert sum(r[m] for r in lines) == rows[label][m]
            if m in wins[label]:
                assert sum(r[m]<0 for r in lines) == wins[label][m]
        for r in lines:
            assert r["walk"] == r["body"] + r["walk_fee"]
            assert r["fused"] == r["body"] + r["fused_fee"]
        if label.startswith("trial_new_forward"):
            assert [r["hits"] for r in lines] == list(range(101))
            for n in sorted({r["calls"] for r in lines}):
                group = [r for r in lines if r["calls"] == n]
                print("calls", name, label, n, "batches", len(group),
                      *(f"{m}={sum(r[m] for r in group)}" for m in
                        ("body", "walk_fee", "fused_fee", "walk", "fused")))
        if label.startswith("trial_new_draws"):
            print("draws", name, label, "min", min(r["hits"] for r in lines),
                  "max", max(r["hits"] for r in lines))
    return rows, wins, bills


def verify(name):
    rows, wins, bills = load(name)
    live = read("live-" + name)
    assert len(live) == 6
    for line in live:
        label, _, tasks, _, starts, _, fee = line.split()
        assert rows[label]["starts"] == int(starts) and rows[label]["fused_fee"] == int(fee)
        assert int(tasks) == bills[label]["fused"]["clear"]//20 * 256
        print("live", name, label, tasks, starts, fee)

    def report(group, n, seq):
        print("alt", name, group, n, "batches", sum(rows[l]["batches"] for l in seq),
              "body", sum(rows[l]["body"] for l in seq), "profitable_streams/batches/net",
              *(f"{m}={sum(rows[l][m]<0 for l in seq)}/{sum(wins[l][m] for l in seq)}/"
                f"{sum(rows[l][m] for l in seq)}" for m in SHOW))

    for n in (128, 256, 512, 1024, 2048, 8192):
        all_labels = []
        for family in FAMILIES:
            seq = [f"{family}{k}_{n}" for k in range(4)]
            for k, label in enumerate(seq):
                r = rows[label]
                assert all(r[m] == rows[f"{family}{k}_128"][m]
                           for m in ("n", "body", "plain", "starts"))
                assert r["calls"] == 5 * r["batches"]
                for arm, warm in (("walk", 269), ("direct", 248), ("fused", 224)):
                    actual = r[arm+"_fee"] - (r["batches"]-1) * warm
                    assert actual == rows[f"{family}{k}_8192"][arm+"_fee"]
            all_labels.extend(seq)
            report(family, n, seq)
        report("all", n, all_labels)
        quotes = records = other = 0
        for label in all_labels:
            for field, charge in bills[label]["fused"].items():
                if field.startswith("q_") or field in ("bill", "score", "test", "describe"):
                    quotes += charge
                elif field.startswith("r_") or field == "record":
                    records += charge
                else:
                    other += charge
        assert quotes + records + other == sum(rows[l]["fused_fee"] for l in all_labels)
        print("fused_fees", name, n, "quotes", quotes, "records", records, "other", other,
              "after_omitting_quotes_and_records", other + sum(rows[l]["body"] for l in all_labels))
    for label, r in rows.items():
        if label.startswith(("trial_new_", "draws", "new_draws")) or label in (
                "shape", "budget", "last_bit", "tiny114", "new_tiny114"):
            print("stream", name, label, "calls", r["calls"], "batches", r["batches"],
                  *(f"{m}={wins[label][m]}/{r[m]}" for m in SHOW))
    for n in (128, 256):
        for prefix in ("", "new_", "trial_new_"):
            same = [rows[f"{prefix}{order}{n}"] for order in ("forward", "reverse", "shuffle")]
            for k in ("n", "plain", "body", "calls", "starts", "cold_fused"):
                assert len({r[k] for r in same}) == 1


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B handoff_summary.py")
    for shape in ("single", "tall"):
        verify(shape)
        for source in ("first", "cpu"):
            timing(shape, source, read=read, new_arms=("direct", "fused"))
