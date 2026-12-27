# SPDX-License-Identifier: Apache-2.0
"""M9 accounting after #235. No changes to the historical experiment or runtime."""

import argparse
from collections import Counter
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory


def scan_cost(source, target):
    """Count positions visited by the live prefix replays and by a single replay.

    The alternative index is observational only. It must return the identical
    original ACCEPT event on every lookup, never a REUSE or a later duplicate.
    """
    index = {}
    for event in source:
        if event["kind"] == "ACCEPT":
            index.setdefault(event["slot"], event)
    probes = live = once = 0
    for end in range(1, len(target) + 1):
        for event in target[:end]:
            if event["kind"] != "REUSE":
                continue
            slot = event["source_slot"]
            match = next(((i, e) for i, e in enumerate(source, 1)
                          if e["kind"] == "ACCEPT" and e["slot"] == slot), None)
            if match is None:
                assert slot not in index
                raise ValueError("no original ACCEPT for this source slot")
            position, original = match
            assert index[slot] is original
            live += position
            probes += 1
            if end == len(target):
                once += position
    return live, once, probes, len(index)


def counts():
    """Structural traces only: distinct literals, ascending slots, no retries."""
    reused = dict(kind="REUSE", slot=0, source_slot=0)
    try:
        scan_cost([reused], [reused])
    except ValueError as exc:
        assert "no original ACCEPT" in str(exc)
    else:
        raise AssertionError("a reused result must not become an original ACCEPT")
    print("slots hits target_events live_scan single_scan build_events entries live_probes")
    for n in (4, 16, 64):
        source = [{"kind": "START"}]
        for slot in range(n):
            source.extend(dict(kind=k, slot=slot) for k in ("RESERVE", "ANSWER", "ACCEPT"))
        source.append({"kind": "PUBLISH"})
        for hits in (0, n // 2, n):
            target = [source[0]]
            # Half hits alternate REUSE and a three-event local miss.
            selected = range(0, n, 2) if hits == n // 2 else range(hits)
            for slot in range(n):
                if slot in selected:
                    target.append(dict(kind="REUSE", slot=slot, source_slot=slot))
                else:
                    target.extend(source[1 + slot * 3:4 + slot * 3])
            target.append(source[-1])
            live, once, probes, entries = scan_cost(source, target)
            assert len(target) == 2 + 3 * n - 2 * hits and entries == n
            # ACCEPT position is 4 + 3s (one-based). Each REUSE at position p
            # appears in the prefix ending at p and in every later prefix.
            repetitions = [len(target) - 1 - 3 * s + 2 * j for j, s in enumerate(selected)]
            assert probes == sum(repetitions)
            assert once == sum(4 + 3 * s for s in selected)
            assert live == sum((4 + 3 * s) * k for s, k in zip(selected, repetitions))
            print(n, hits, len(target), live, once, len(source), entries, probes)


def bill(meter, gas=0, read=0):
    return Counter(gas=gas, solve=meter.solve_dispatches, verify=meter.verify_dispatches,
                   rust=meter.rust_verifier_invocations, read=read,
                   wire=sum(row["request_bytes"] + row["response_bytes"]
                            for row in meter.dispatch_trace),
                   commits=meter.journal_add_calls, written=meter.journal_bytes_written_total)


def run_cases(root, executor):
    # Import the original fixture and instrumentation without running its CLI.
    old = runpy.run_path(str(Path(__file__).with_name("m9-reuse-accounting-20261129.py")))
    from general_vm import DEFAULT_BUDGET, fixture, run, source_journal
    from test_m9_auto_reuse import build_job

    if executor is None:
        executor = root / "executor"
        old["build_executor"](old["PROBE"] / "src/independent_executor.rs", executor)
    meter = old["PhaseMeter"]
    tasks = old["BASE_TASKS"]
    base = fixture(bytes(32), DEFAULT_BUDGET)
    origin = build_job(base, nonce=b"a" * 32, tasks=tasks)
    path = root / "source.cbor"
    history = meter(mode="source")
    with history.instrument():
        prior, status = run(origin, old["ROLES"], path, history.make_exchange(executor),
                            order=old["SOURCE_ORDER"])
    assert status == "PUBLISHED" and prior.charged == 32938
    assert history.solve_dispatches == history.verify_dispatches == history.rust_verifier_invocations == 4
    load = meter(mode="load")
    with load.instrument():
        source = source_journal(origin, path, executor)
    assert source.final == prior.final and load.rust_verifier_invocations == 4
    source_bill = bill(history, prior.charged)
    load_bill = bill(load, read=path.stat().st_size)
    print("phase", *source_bill)
    print("source", *source_bill.values())
    print("load", *load_bill.values())

    flat = fixture(bytes(32), DEFAULT_BUDGET, flat=True)
    explicit = {0: 1, 1: 0, 2: 2, 3: 3}
    full = {0: 0, 1: 0, 2: 2, 3: 3}
    partial = {1: 0, 3: 3}
    cases = [
        ("B1", build_job(flat, nonce=b"b" * 32, tasks=tasks), explicit, full),
        ("B2", build_job(flat, nonce=b"d" * 32, tasks=[{"literal": 3}, *tasks[1:]]),
         partial, partial),
        ("B3", build_job(flat, nonce=b"c" * 32, tasks=tasks, caps=[8233, *flat.caps[1:]]),
         {1: 0, 2: 2, 3: 3}, full),
        ("zero", build_job(flat, nonce=b"z" * 32, tasks=tasks, caps=[0] * 4, budget=0),
         explicit, full),
    ]
    print("case mode status output reuse_pairs index_events lookup_keys live_scan single_scan probes")
    for label, job, manual, auto in cases:
        expected = [3, 2, 6, 11] if label == "B2" else [2, 2, 4, 11]
        for mode, mapping, options in [
            ("fresh", {}, {}),
            ("manual", manual, dict(source=source, reuse=manual)),
            ("auto", auto, dict(source=source, auto_reuse=True)),
        ]:
            work = meter(mode=mode)
            destination = root / f"{label}-{mode}.cbor"
            with work.instrument():
                target, status = run(job, old["ROLES"], destination, work.make_exchange(executor),
                                     order=old["TARGET_ORDER"], **options)
            matches = {e["slot"]: e["source_slot"] for e in target.events if e["kind"] == "REUSE"}
            assert matches == mapping and target.reserved == 0
            blocked = label == "zero" and mode == "fresh"
            if blocked:
                assert status == "BUDGET_BLOCKED" and target.final is None and not target.attempts
            else:
                assert status == "PUBLISHED" and target.final["output"] == expected
            misses = set() if blocked else set(range(4)) - matches.keys()
            assert target.charged == sum(base.caps[i] for i in misses)
            assert work.solve_dispatches == work.verify_dispatches == len(misses)
            assert work.rust_verifier_invocations == len(misses)
            n = len(target.events)
            assert work.journal_add_calls == n and work.apply_event_total == n * (n + 1) // 2
            assert destination.read_bytes() == old["c"].encode(target.events)
            assert work.index_source_events_scanned == (len(source.events) if mode == "auto" else 0)
            assert work.reuse_key_calls_lookup == (4 if mode == "auto" else 0)
            live, once, probes, entries = scan_cost(source.events, target.events)
            assert entries == 4 and work.apply_reuse_scan_steps_total == live
            assert work.apply_reuse_calls_total == probes
            replay = old["summarize_single_pass_replay"](job, target, options.get("source"))
            assert once == replay["apply_reuse_source_scan_steps"]
            pairs = ",".join(f"{i}:{matches[i]}" for i in sorted(matches)) or "-"
            output = "-" if blocked else ",".join(map(str, target.final["output"]))
            print(label, mode, status, output, pairs, work.index_source_events_scanned,
                  work.reuse_key_calls_lookup, live, once, probes)
            warm = bill(work, target.charged)
            cold = warm if mode == "fresh" else warm + load_bill
            for scope, row in [("S1", warm), ("S2", cold), ("S3", cold + source_bill)]:
                print(scope, *(row[key] for key in source_bill))


def main():
    if not __debug__:
        raise SystemExit("run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--executor", type=Path, help="use an existing Rust independent_executor")
    how.add_argument("--counts-only", action="store_true", help="only run the structural scan model")
    args = parser.parse_args()
    if args.counts_only:
        counts()
    else:
        with TemporaryDirectory() as tmp:
            run_cases(Path(tmp), args.executor)


if __name__ == "__main__":
    main()
