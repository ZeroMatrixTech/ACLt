# SPDX-License-Identifier: Apache-2.0
"""Check archived controls and summarize native batches. No extension needed."""

import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent


def read(prefix, *, paths=None):
    rows = {}
    for path in sorted(HERE.glob(prefix + "*.log") if paths is None else paths):
        label = None
        for line in path.read_text().splitlines():
            if line.startswith("batch "):
                label = line.split()[1]
            if label and line.startswith("first "):
                w = line.split()
                key = tuple(int(w[i]) for i in (1, 3, 5))
                assert key not in rows
                rows[key] = {k: int(v) for k, v in (s.split("=") for s in w[6:])}
                rows[key]["label"] = label
    return rows


def compare():
    from static_branches import by_minimum, decide, samples

    old, compact, rows = map(read, ("static", "compact", "native"))
    assert old.keys() == compact.keys() < rows.keys()
    assert len(old) == 169 and len(rows) == 171
    # Reconstruct installation from the batch inputs. Both paths pay setup.
    routes = {}
    for label in {row["label"] for row in old.values()}:
        for first, shape, bits, count in samples(label):
            k = first, count, sum(bits)
            assert k not in routes and old[k]["label"] == label
            routes[k] = decide(count, bits, shape, base_only=False, builder=by_minimum)
    assert routes.keys() == old.keys()
    print("batches", len(rows), "items", sum(n for _, n, _ in rows))
    for k, d in rows.items():
        total = d["setup"] + d["other"] + d["after"]
        assert d["early"] == total + d["checks"] + d["switch"] + d["extra"]
        assert d["late"] == (total + d["later"] + d["exit_late"] + d["wrapper"]
                             + 9 * d["first"] + 7 * d["second"])
        assert d["split_early"] == d["early"] + d["checks"]
        assert d["split_late"] == d["late"] + d["later"]
        assert d["bridge"] == d["split_early"] + 18 * d["roots"]
        if k not in old:
            assert d["label"] == "extra"
            continue
        a, b = old[k], compact[k]
        for field in ("label", "plain", "starts", "after", "pair", "folded"):
            assert d[field] == a[field] == b[field], (k, field)
        assert d["direct"] == a["direct"]
        assert d["checks"] == a["copies"] + a["kind_exit"]
        assert d["switch"] == a["hit"] + a["kind_exit"]
        assert a["slots"] == d["ops"] * 6
        for row in (a, b):
            assert row["direct"] == row["setup"] + row["fee"] + row["after"], k
            assert 0 <= row["reject"] <= row["fee"], k
        assert a["setup"] == b["setup"], k
        if routes[k].path == "dispatch":
            assert d["setup"] == a["setup"] + 14, k
        else:
            assert d["setup"] == a["setup"] == routes[k].costs.total(), k
            assert d["other"] == a["fee"] == b["fee"], k
            assert d["reject"] == a["reject"] == b["reject"], k
        d.update(compact=b["direct"], traffic=a["traffic"])

    def report(name, test):
        values = [d for k, d in rows.items() if test(k, d)]
        print(name, len(values), *(f"{field}={sum(v[field] < 0 for v in values)}/"
                                    f"{sum(v[field] for v in values)}"
            for field in ("pair", "folded", "direct", "compact", "traffic", "early",
                          "late", "split_early", "split_late", "bridge")))

    for label in ("short", "grid", "fresh", "holdout", "new"):
        report(label, lambda k, d: d["label"] == label)
    for j in (1, 3):
        for size in (128, 256):
            report(f"short_depth{(j+5)//2}_{size}", lambda k, d:
                   d["label"] == "short" and (k[0] - 1_400_000) // 4000 == j and k[1] == size)
        for k, d in sorted(rows.items()):
            if k[0] == 1_380_000 + j * 1000:
                print(*k, *(f"{x}={d[x]}" for x in ("direct", "early", "split_early")))


def timing(rates=False):
    groups = defaultdict(list)
    source = "native-rates.log" if rates else "native-cpu.log"
    skipped = 0
    for line in (HERE / source).read_text().splitlines()[2:]:
        fields = line.split()
        n = 3 if rates else 2
        if fields[n].startswith("plain-"):
            skipped += 1
            continue
        key = tuple(fields[:n])
        groups[key].append({k: int(v) for k, v in (s.split("=") for s in fields[n:])})
    assert (len(groups), skipped) == ((13, 9) if rates else (6, 0))
    for key, runs in groups.items():
        arms = runs[0].keys()
        assert len(runs) == len(arms) and {next(iter(r)) for r in runs} == arms
        print(*key, "median_ms", *(f"{a}={median(r[a] for r in runs)/1e6:.1f}" for a in arms),
              "early_faster", *(f"{a}={sum(r['early'] < r[a] for r in runs)}/{len(runs)}"
                                for a in ("recursive", "plain", "static")))


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    compare()
    timing()
    timing(rates=True)
