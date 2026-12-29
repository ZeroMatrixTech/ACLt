# SPDX-License-Identifier: Apache-2.0
"""Reconcile the archived ledgers, live runs and timings without native code."""

import sys

from entry_summary import FAMILIES, HERE, receipts
from joint_summary import timing

ARMS = ("early", "span", "emit", "hybrid")
SHOW = ("fresh", "held", "walk", "fused", *ARMS, "cold_span", "cold_emit", "cold_hybrid",
        "exposed_hybrid", "half_hybrid", "stored_hybrid", "spill_hybrid", "wide_hybrid", "unit_hybrid")
ORDER = ("forward", "reverse", "shuffle")


def read(stem):
    return (HERE / f"hybrid-{stem}.log").read_text().splitlines()


def verify(name):
    data = receipts(name, read=read, arms=ARMS, prefix="mix_")
    extra = receipts(name, read=lambda stem: read("changes-"+stem), arms=ARMS, prefix="mix_")
    for old, new in zip(data, extra, strict=True):
        assert old.keys().isdisjoint(new)
        old.update(new)
    rows, wins, bills, groups = data
    assert len(rows) == 232
    print("combined", name, *(f"{m}={sum(r[m] for r in rows.values())}"
                              for m in ("batches", "n", "calls")))
    live = read("live-" + name) + read("changes-live-" + name)
    expected = {f"mix_next{k}_512" for k in range(4)} | {"mix_new_shuffle256", "mix_new_draws256"}
    expected.add("mix_new_shuffle512")
    for line in live:
        label, arm, _, tasks, _, starts, _, fee = line.split()
        expected.remove(label)
        assert arm == "hybrid" and rows[label]["starts"] == int(starts)
        assert int(fee) == rows[label]["hybrid_fee"]
        n = 512 if label.endswith("512") else 256
        assert int(tasks) == bills[label][arm]["clear"]//20 * n
        print("live", name, label, tasks, starts, fee)
    assert not expected

    whole = read("whole-" + name)
    assert len(whole) == 4
    for k, line in enumerate(whole):
        label, *parts = line.split()
        assert label == f"mix_next{k}_8192"
        full = dict(zip(parts[::2], map(int, parts[1::2]), strict=True))
        assert set(full) == {"plain", "starts", "body", "hybrid_fee", "hybrid"}
        assert all(rows[label][field] == value for field, value in full.items())
        print("whole", name, line)

    def report(group, n, seq):
        print("alt", name, group, n, "batches", sum(rows[l]["batches"] for l in seq),
              "body", sum(rows[l]["body"] for l in seq), "profitable_streams/batches/net",
              *(f"{m}={sum(rows[l][m]<0 for l in seq)}/{sum(wins[l][m] for l in seq)}/"
                f"{sum(rows[l][m] for l in seq)}" for m in SHOW))
        print("spread", name, group, n, "min", min(rows[l]["hybrid"] for l in seq),
              "max", max(rows[l]["hybrid"] for l in seq),
              "one_extra_per_batch", sum(rows[l]["hybrid"] + rows[l]["batches"] for l in seq))

    for n in (128, 256, 512, 1024, 2048, 8192):
        labels = []
        for family in (*FAMILIES, "mix_next"):
            for k in range(4):
                label = f"{family}{k}_{n}"
                labels.append(label)
                r = rows[label]
                assert all(r[m] == rows[f"{family}{k}_128"][m]
                           for m in ("n", "body", "plain", "starts"))
                assert r["calls"] == 5 * r["batches"]
                assert r["hybrid_fee"] == (671 if name == "single" else 672) + 178*(r["batches"]-1)
                assert r["span"] - r["hybrid"] == (76 if name == "single" else 66)
                if n == 512:
                    first, *warm = groups[label]
                    assert first["hybrid_fee"] == (600 if name == "single" else 601)
                    assert all(b["span_fee"] == b["hybrid_fee"] for b in warm)
                    assert [b["hybrid_fee"] for b in warm] == [178]*14 + [249]
                    print("segment", name, label, *(f"{m}={r[m]}" for m in (
                        "body", "span", "emit", "hybrid", "stored_hybrid")),
                        "first", first["span"], first["hybrid"])
        for group, seq in (("initial", labels[:-8]), ("previous", labels[:-4]),
                           ("new", labels[-4:]), ("all", labels)):
            report(group, n, seq)

    for label, r in rows.items():
        a, b = bills[label]["hybrid"], bills[label]["emit"]
        changes = a.get("invalidate", 0)
        builds = a.get("deliver_actions", 0)
        assert changes % 42 == b.get("invalidate", 0) % 8 == builds % 18 == 0
        assert builds//18 == bool(a.get("clear")) + changes//42
        assert a.get("refresh", 0)//4 + builds//18 == a.get("clear", 0)//20
        for m in ("stored", "spill", "wide", "unit"):
            assert r[m+"_hybrid"] - r["hybrid"] == r[m+"_span"] - r["span"]
        if label.startswith(("mix_short_", "mix_new_", "gate_new_draws", "draws", "new_draws",
                             "trial_new_draws")) or label in ("shape", "budget", "last_bit"):
            print("stream", name, label, "calls", r["calls"], "batches", r["batches"],
                  "hits", a.get("refresh", 0)//4, "drops", changes//42,
                  "emit_changes", b.get("invalidate", 0)//8,
                  *(f"{m}={wins[label][m]}/{r[m]}" for m in SHOW))
    for kind in ("runs", "draws"):
        label = "mix_short_" + kind + "58"
        assert rows[label]["calls"] == rows[label]["body"] == 0
        assert not any(bills[label]["hybrid"].get(k, 0)
                       for k in ("r_init", "r_add", "r_runs", "record", "lookup"))
    for n in (128, 256, 512):
        seq = [f"mix_new_{order}{n}" for order in ORDER]
        for k in ("n", "plain", "body", "calls", "starts", "cold_span", "cold_emit", "cold_hybrid"):
            assert len({rows[l][k] for l in seq}) == 1
        if n == 512:
            keys = ("first", "hits", "floor", "calls", "body", "cold_hybrid")
            records = [[tuple(b[k] for k in keys) for b in groups[l]] for l in seq]
            forward, reverse, shuffle = records
            assert forward == reverse[::-1] == sorted(shuffle)
            assert all(a[0]+512 == b[0] for a, b in zip(forward, forward[1:]))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B hybrid_summary.py")
    for shape in ("single", "tall"):
        verify(shape)
        for source in ("first", "cpu", "boundary"):
            timing(shape, source, read=read, new_arms=("hybrid",))
