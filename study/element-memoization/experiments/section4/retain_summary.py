# SPDX-License-Identifier: Apache-2.0
"""Reconcile per-event, aggregate, live and CPU evidence without native code."""

from collections import Counter, defaultdict
from pathlib import Path
import sys

from joint_summary import numbers, timing

HERE = Path(__file__).parent
ARMS = ("span", "emit", "hybrid", "retain")
SHOW = ("fresh", *ARMS, "cold_retain", "stored_retain", "wide_retain",
        "runner_span", "runner_hybrid")
FAMILIES = ("prior_block", "block", "next", "trial_next", "gate_next", "mix_next", "keep_next")
EVENTS = ("skip", "cold", "hit", "keep", "rebind")


def read(stem):
    return (HERE / f"retain-{stem}.log").read_text().splitlines()


def receipts(name):
    rows, fees, wins = {}, {}, {}
    batches = defaultdict(list)
    *lines, last = read("compare-" + name)
    for line in lines:
        kind, label, *fields = line.split()
        if kind == "net":
            assert label not in rows
            r = rows[label] = {"batches": int(fields[0])}
            wins[label] = {}
            for part in fields[1:]:
                k, v = part.split("=")
                if k in SHOW:
                    n, v = v.split("/")
                    wins[label][k] = int(n)
                    assert 0 <= int(n) <= r["batches"]
                r[k] = int(v)
            assert sum(r[k] for k in EVENTS) == r["batches"]
            assert r["cold"] == int(r["skip"] < r["batches"])
        elif kind == "fee":
            assert label not in fees
            c = fees[label] = Counter(numbers(fields[1:]))
            r = rows[label]
            assert c.total() == int(fields[0]) == r["retain"]-r["body"]
            misses = r["keep"] + r["rebind"]
            assert c["policy"] == 3*misses and c["kind_check"] == 4*misses
            assert c["rewrite_actions"] == 20*r["keep"] and c["replace_range"] == 14*r["keep"]
            assert c["invalidate"] == 42*r["rebind"] and c["refresh"] == 4*r["hit"]
            installs = r["cold"] + r["rebind"]
            assert c["deliver"] == 47*installs and c["save"] == 7*installs
            assert 62*installs <= c["install"] <= 66*installs
            assert (c["install"]-62*installs) % 4 == 0
            assert c["limits"] == 4*(r["cold"]+misses)
            assert c["deliver_actions"] == 18*(r["cold"]+misses)
            # Charge every rebind even for streams without per-batch output.
            kept = r["hybrid"]-r["retain"]+7*r["rebind"]
            assert 117*r["keep"] <= kept <= 121*r["keep"]
            assert (kept-117*r["keep"]) % 4 == 0
            assert c["clear"] == 20*(r["batches"]-r["skip"])
            for m in ("span", "hybrid"):
                assert r["runner_"+m] == r[m]+c["policy"]
            if not misses:
                assert r["hybrid"] == r["retain"] and wins[label]["hybrid"] == wins[label]["retain"]
        else:
            assert kind == "batch" and fields[0] in EVENTS
            x = numbers(fields[1:])
            assert x["body"]+x["fee"] == x["retain"]
            saved = x["hybrid"]-x["retain"]
            if fields[0] == "keep":
                assert saved in (117, 121)
            else:
                assert saved == (-7 if fields[0] == "rebind" else 0)
            batches[label].append((fields[0], x))
    assert rows.keys() == fees.keys() and len(rows) == 279
    for label, group in batches.items():
        events = Counter(event for event, _ in group)
        assert all(events[m] == rows[label][m] for m in EVENTS)
        for k in ("plain", "starts", "body", "calls", "n", *ARMS):
            assert sum(x[k] for _, x in group) == rows[label][k]
            if k in ARMS:
                assert sum(x[k]<0 for _, x in group) == wins[label][k]
    count, items, calls = (sum(r[k] for r in rows.values()) for k in ("batches", "n", "calls"))
    assert last == f"{name} batches {count} items {items}"
    print(name, "streams", len(rows), "batches", count, "items", items, "calls", calls)
    return rows, wins, batches


def verify(name):
    rows, wins, batches = receipts(name)
    expected = {f"keep_next{k}_512" for k in range(4)}
    expected.update(("keep_new_shuffle256", "keep_new_draws256", "keep_new_shuffle512"))
    for line in read("live-" + name):
        label, *fields = line.split()
        expected.remove(label)
        r, x = rows[label], numbers(fields)
        assert all(r[k] == x[k] for k in (*EVENTS, "starts"))
        assert x["tasks"] == (r["batches"]-r["skip"])*(512 if label.endswith("512") else 256)
        assert x["fee"] == r["retain"]-r["body"]
        print("live", name, line)
    assert not expected
    for n in (128, 256, 512, 1024, 2048, 8192):
        labels = [f"{family}{k}_{n}" for family in FAMILIES for k in range(4)]
        for label in labels:
            r = rows[label]
            control = rows[label.rsplit("_", 1)[0]+"_128"]
            assert all(control[k] == r[k] for k in ("n", "plain", "starts", "body"))
            assert r["cold"] == 1 and r["hit"] == r["batches"]-1
            assert r["calls"] == 5*r["batches"]
            if n == 512:
                for i, (event, x) in enumerate(batches[label]):
                    assert x["hits"] == 50 and x["floor"] == 6 and x["calls"] == 5
                    assert x["hybrid"] == x["retain"]
                    assert event == ("hit" if i else "cold")
                    fee = (600 if name == "single" else 601) if i == 0 else 178
                    assert x["fee"] == fee + 71*(i+1 == r["batches"])
            assert r["retain"]-r["body"] == (671 if name == "single" else 672)+178*r["hit"]
        for group, seq in (("prior", labels[:-4]), ("new", labels[-4:]), ("all", labels)):
            print("alt", name, group, n, "batches", sum(rows[l]["batches"] for l in seq),
                  "plain", sum(rows[l]["plain"] for l in seq),
                  "body", sum(rows[l]["body"] for l in seq), "profitable_streams/batches/net",
                  *(f"{m}={sum(rows[l][m]<0 for l in seq)}/{sum(wins[l][m] for l in seq)}/"
                    f"{sum(rows[l][m] for l in seq)}" for m in SHOW))
    for label, r in rows.items():
        if label.startswith(("keep_new_", "keep_short_", "mix_new_")) or label in (
                "shape", "budget", "last_bit"):
            print("stream", name, label, *(f"{m}={r[m]}" for m in ("calls", "batches", *EVENTS)),
                  *(f"{m}={wins[label][m]}/{r[m]}" for m in SHOW))
    for n in (128, 256, 512):
        seq = [f"keep_new_{order}{n}" for order in ("forward", "reverse", "shuffle")]
        for k in ("n", "plain", "body", "calls", "starts", "cold_retain"):
            assert len({rows[l][k] for l in seq}) == 1
        keys = ("first", "hits", "floor", "calls", "body", "starts")
        a, b, d = [[tuple(x[k] for k in keys) for _, x in batches[l]] for l in seq]
        assert a == b[::-1] == sorted(d) and [x[1] for x in a] == list(range(101))
        for order, label in zip(("forward", "reverse", "shuffle"), seq, strict=True):
            for event in EVENTS:
                group = [x for e, x in batches[label] if e == event]
                print("cause", name, n, order, event, len(group),
                      "saved_vs_hybrid", sum(x["hybrid"]-x["retain"] for x in group))
    trials = []
    baseline = rows["keep_new_forward512"]
    for i, line in enumerate(read("orders-" + name)):
        seed, *fields = line.split()
        assert int(seed) == 20261226+i
        x = numbers(fields)
        assert all(baseline[k] == x[k] for k in (
            "plain", "body", "calls", "starts", "skip", "cold", "cold_retain"))
        assert sum(x[k] for k in EVENTS) == 101
        trials.append(x)
    assert len(trials) == 32
    for k in ("hit", "keep", "rebind", "span", "emit", "hybrid"):
        values = [x[k] if k in EVENTS else x[k]-x["retain"] for x in trials]
        print("orders", name, k, "count" if k in EVENTS else "saved_by_retain",
              "min", min(values), "max", max(values), "positive", sum(v>0 for v in values))


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 1:
        sys.exit("python3 -B retain_summary.py")
    for shape in ("single", "tall"):
        verify(shape)
        for source in ("first", "boundary", "cpu"):
            timing(shape, source, read=read, new_arms=("retain",))
        # Extra runs are kept separate from the first four orders.
        for source in (("draws", "shuffle") if shape == "tall" else ("draws",)):
            timing(shape, source, read=read, new_arms=("retain",), group_count=1)
