# SPDX-License-Identifier: Apache-2.0
"""Cross-check root control logs and report all paired timings."""

from collections import defaultdict
from statistics import median
import sys

from native_summary import HERE, read

# root_checks independently expands all child lengths on the measured build.
UNIT = (-30, -3, 24)


def cases(label):
    from static_branches import ALT, SHAPES, samples

    if label in ("extra", "next", "reserve"):
        first = {"extra": 1_900_000, "next": 2_000_000, "reserve": 2_100_000}[label]
        for offset, j in enumerate((1, 3)):
            yield first + offset * 20000, SHAPES[j], ALT, 20000
    else:
        for args in samples(label):
            if args[1][2]:
                yield args


def ledger():
    groups = ("root", "root-full", "root-grid", "root-short", "root-repeat",
              "root-blind", "root-extra", "root-next", "root-reserve")
    old, rest = read("native"), read("arms-tail")
    rows = read("root", paths=[HERE / (name + ".log") for name in groups])
    assert len(rows) == 81 and rows.keys() == rest.keys()
    assert len(rows.keys() & old.keys()) == 77
    for key, d in rows.items():
        if key in old:
            for field in ("plain", "starts", "after", "pair", "folded", "direct",
                          "split_early", "split_late"):
                assert d[field] == old[key][field], (field, key)
        t = rest[key]
        for field in ("label", "starts", "other", "shared", "near_fused",
                      "count0", "count1", "count2", "replace"):
            assert d[field] == t[field], (field, key)
        common = d["setup"] + d["other"] + d["after"]
        assert d["root"] == common + d["control"]
        assert d["fused"] == common + d["shared"]
        counts = [d["count" + str(k)] for k in range(3)]
        assert t["tail_calls"] == counts[1] + 2 * counts[2]
        assert d["calls"] == sum(counts) + t["tail_calls"]
        assert d["replace"] == sum(d["side" + str(k)] for k in range(3))
        assert d["fused_all"] == d["replace"] + d["fused"]
        d["plain_tail"] = d["replace"] + t["adjust"]
        d["tail"] = d["plain_tail"] + d["fused"]
        d["tail_wide"] = d["wide"] + t["adjust"] + t["tail_calls"]
        d["same_wide"] = d["fused"] + d["near_fused"]
        d["unit"] = d["fused"] + sum(n * x for n, x in zip(counts, UNIT, strict=True))
    return rows


def summary(rows):
    print("batches", len(rows), "items", sum(n for _, n, _ in rows))
    for k, d in sorted(rows.items()):
        print(*k, *(f"{v}={d[v]}" for v in ("flat", "root", "fused", "same_wide",
              "fused_all", "plain_tail", "tail", "tail_wide", "unit")))
    for j in (1, 3):
        for size in (128, 256, 512):
            data = [d for (f, n, _), d in rows.items() if n == size and
                    (f == 1_380_000 + j * 1000 if n == 512 else (f-1_400_000)//4000 == j)]
            assert len(data) == (11 if size == 512 else 10)
            fields = ("direct", "split_early", "flat", "root", "fused", "same_wide",
                      "fused_all", "plain_tail", "tail", "tail_wide", "unit")
            print("default" if j == 1 else "deep", size,
                  *(f"{v}={sum(d[v]<0 for d in data)}/{sum(d[v] for d in data)}" for v in fields))


def timing():
    # Keep one-time CPU separate. This addition is a single-batch scenario,
    # not a new timing run. Only charge the one module used by each arm.
    build = {}
    for line in (HERE / "arms-code.log").read_text().splitlines():
        if "_source bytes" in line and not line.startswith("_count"):
            name, _, _, _, ms = line.split()
            build[name.removeprefix("_").removesuffix("_source")] = round(float(ms) * 1e6)
    assert set(build) == {"native", "root", "flat", "fused", "tail"}
    paths = sorted(HERE.glob("root-cpu-*.log"))
    assert len(paths) == 6
    for path in paths:
        groups = defaultdict(list)
        hot = "tail" if "tail-" in path.name else "fused"
        setup = {"recursive": 0}
        skipped = 0
        for line in path.read_text().splitlines()[1:]:
            first, count, hits, *values = line.split()
            if first == "import":
                setup[count] = build[count] + int(hits)
            elif first == "static":
                setup["static"] = int(hits)
            elif values[0].startswith("plain-"):
                skipped += 1
            else:
                groups[first, count, hits].append({k: int(v) for k, v in
                                                    (s.split("=") for s in values)})
        assert (len(groups), skipped) == ((13, 9) if "rates" in path.name else (3, 0))
        setup["early"] = setup["old_raw"] = setup["native"]
        if hot == "tail":
            setup["tail_raw"] = setup["tail"]
        else:
            setup["raw"] = setup["root"]
        for key, runs in groups.items():
            a, b, c, d = runs
            assert list(a) == list(b)[::-1] and list(c) == list(d)[::-1]
            assert list(c) == list(a)[len(a)//2:] + list(a)[:len(a)//2]
            times = {arm: median(r[arm] for r in runs) for arm in a}
            print(hot, *key, "median_ms",
                  *(f"{arm}={v/1e6:.1f}" for arm, v in times.items()),
                  "faster", *(f"{arm}={sum(r[hot]<r[arm] for r in runs)}/4"
                              for arm in a if arm != hot))
            if key[1] == "20000":
                print(hot, *key, "with_build_ms",
                      *(f"{arm}={(v+setup[arm])/1e6:.1f}" for arm, v in times.items()),
                      "faster_than_recursive",
                      f"{sum(r[hot]+setup[hot]<r['recursive'] for r in runs)}/4")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    summary(ledger())
    timing()
