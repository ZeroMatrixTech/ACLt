# SPDX-License-Identifier: Apache-2.0
"""Reconcile per-batch, per-arm, live and aggregate ledgers without native code."""

from collections import defaultdict
from pathlib import Path
import sys

from joint_summary import numbers, timing

HERE = Path(__file__).parent
SHOW = ("fresh", "held", "count", "joint", "walk", "fused", "early", "span", "emit",
        "cold_fused", "cold_span", "cold_emit", "exposed_span", "half_span",
        "stored_span", "spill_span", "wide_span", "unit_span")
FAMILIES = ("prior_block", "block", "next", "trial_next", "gate_next")


def read(stem):
    return (HERE / f"entry-{stem}.log").read_text().splitlines()


def receipts(name, *, read=read, arms=("early", "span", "emit"), prefix="gate_"):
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
            if arm in ("span", "hybrid"):
                assert r["stored_"+arm] == r[arm] + 8 * (
                    components.get("q_start", 0)//3 + components.get("q_advance", 0)//3)
        else:
            assert kind == "batch"
            groups[label].append(numbers(fields))
    count, items, calls = (sum(r[k] for r in rows.values()) for k in ("batches", "n", "calls"))
    assert last == f"{name} batches {count} items {items}"
    print(name, "streams", len(rows), "batches", count, "items", items, "calls", calls)
    for label, r in rows.items():
        assert set(bills[label]) == set(arms)
        assert r["walk"] == r["body"] + r["walk_fee"]
        assert r["fused"] == r["body"] + r["fused_fee"]
        for m in ("unit", "wide", "stored"):
            assert r[m+"_fused"] - r["fused"] == r[m+"_span"] - r["span"]
        assert all(0 <= v <= r["batches"] for v in wins[label].values())
    for label, lines in groups.items():
        assert len(lines) == rows[label]["batches"]
        for m in set(lines[0]) - {"first", "floor", "hits"}:
            assert sum(r[m] for r in lines) == rows[label][m]
            if m in wins[label]:
                assert sum(r[m]<0 for r in lines) == wins[label][m]
        for r in lines:
            for arm in ("fused", *arms):
                assert r[arm] == r["body"] + r[arm+"_fee"]
        if label.startswith(prefix+"new_forward"):
            assert [r["hits"] for r in lines] == list(range(101))
            for n in sorted({r["calls"] for r in lines}):
                group = [r for r in lines if r["calls"] == n]
                print("calls", name, label, n, "batches", len(group),
                      *(f"{m}={sum(r[m] for r in group)}" for m in
                        ("body", "fused", *arms)))
        if label.startswith(prefix+"new_draws"):
            print("draws", name, label, "min", min(r["hits"] for r in lines),
                  "max", max(r["hits"] for r in lines))
    return rows, wins, bills, groups


def load(name):
    return receipts(name)[:3]


def verify(name):
    rows, wins, bills = load(name)
    live = read("live-" + name)
    seen = defaultdict(set)
    for line in live:
        label, arm, _, tasks, _, starts, _, fee = line.split()
        assert rows[label]["starts"] == int(starts) and rows[label][arm+"_fee"] == int(fee)
        assert int(tasks) == bills[label][arm]["clear"]//20 * 256
        seen[label].add(arm)
        print("live", name, label, arm, tasks, starts, fee)
    assert len(live) == 12 and len(seen) == 6
    assert all(arms == {"span", "emit"} for arms in seen.values())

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
                for arm, warm in (("fused", 224), ("early", 223), ("span", 178),
                                  ("emit", 222 if name == "single" else 218)):
                    actual = r[arm+"_fee"] - (r["batches"]-1) * warm
                    assert actual == rows[f"{family}{k}_8192"][arm+"_fee"]
            all_labels.extend(seq)
            report(family, n, seq)
        report("previous", n, all_labels[:-4])
        report("all", n, all_labels)
        quotes = records = other = 0
        for label in all_labels:
            for field, charge in bills[label]["span"].items():
                if field.startswith("q_") or field in ("bill", "score", "test", "describe"):
                    quotes += charge
                elif field.startswith("r_") or field == "record":
                    records += charge
                else:
                    other += charge
        assert quotes + records + other == sum(rows[l]["span_fee"] for l in all_labels)
        print("span_fees", name, n, "quotes", quotes, "records", records, "other", other,
              "after_omitting_quotes_and_records", other + sum(rows[l]["body"] for l in all_labels))
        for group, seq in (("previous", all_labels[:-4]), ("all", all_labels)):
            print("sensitivity", name, group, n, "one_extra_per_batch",
                  sum(rows[l]["span"] + rows[l]["batches"] for l in seq))
    for label, r in rows.items():
        if label.startswith(("gate_short_", "gate_new_", "draws", "new_draws",
                             "trial_new_draws")) or label in (
                "shape", "budget", "last_bit", "tiny114", "new_tiny114", "trial_new_tiny114"):
            a, b = bills[label]["span"], bills[label]["emit"]
            assert a.get("invalidate", 0) % 42 == b.get("invalidate", 0) % 8 == 0
            print("stream", name, label, "calls", r["calls"], "batches", r["batches"],
                  "span_drops", a.get("invalidate", 0)//42, "emit_changes", b.get("invalidate", 0)//8,
                  *(f"{m}={wins[label][m]}/{r[m]}" for m in SHOW))
    for kind in ("runs", "draws"):
        label = "gate_short_" + kind + "58"
        assert rows[label]["calls"] == rows[label]["body"] == 0
        for c in bills[label].values():
            assert not any(c.get(k, 0) for k in ("r_init", "r_add", "r_runs", "record"))
    for n in (128, 256):
        for prefix in ("", "new_", "trial_new_", "gate_new_"):
            same = [rows[f"{prefix}{order}{n}"] for order in ("forward", "reverse", "shuffle")]
            for k in ("n", "plain", "body", "calls", "starts", "cold_fused", "cold_span", "cold_emit"):
                assert len({r[k] for r in same}) == 1


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B entry_summary.py")
    for shape in ("single", "tall"):
        verify(shape)
        for source in ("first", "cpu", "boundary"):
            timing(shape, source, read=read, new_arms=("span", "emit"))
