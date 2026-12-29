# SPDX-License-Identifier: Apache-2.0
"""Exact candidates from old Outcome bytes and observed prefixes (#122)."""

from collections import Counter
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline import ExecutionError, PROBE, RULE, QuestionRejected, Verdict, ask, solve, verify
from cases import encode
from dualhost import fixture as five_values
from general_vm import artifact_module, program
from job import analyze_stats_root
from meter_blocks import BLOCK, DecodedBlockPool
from recorded_resources import (ArtifactParseLimiter, Prediction, from_trusted_host_report,
                                from_trusted_outcome, record_execution)
from runtime import HostFault, Runner
from test_baseline import VECTORS, build_executor, fixture
from test_resource_outcomes import GAS, OUTPUT, ROWS, order_sensitive
from tools.verification_profile import codec

DEPTH = "TRAP_CALL_DEPTH"


def terminal(name):
    return bytes.fromhex(VECTORS[name]["expected"]["canonical_outcome_hex"])


def caps(gas, output, depth):
    return dict(gas_limit=gas, output_limit=output, call_depth_limit=depth, memory_pages_limit=2)


class RecordScope(unittest.TestCase):
    def test_terminal_only_does_not_invent_steps_or_an_unseen_suffix(self):
        for name, changes in (
            ("stats", dict(gas_limit=9125)), ("stats", dict(output_limit=95)),
            ("stats", dict(call_depth_limit=7)), ("gas-short", dict(gas_limit=9126)),
            ("output-partial-discard", dict(output_limit=48)),
            ("output-partial-discard", dict(output_limit=50)),
            ("depth-trap", dict(call_depth_limit=2)), ("divzero", dict(gas_limit=8201)),
        ):
            with self.subTest(name=name, changes=changes):
                artifact, data, old = fixture(name)
                record = from_trusted_outcome(artifact, data, old, terminal(name), rule=RULE)
                self.assertIsNone(record.predict(artifact, data, dict(old, **changes)))

    def test_malformed_record_is_not_a_task_result(self):
        args = fixture("stats")
        for raw in (
            b"", terminal("stats") + b"\x00", codec.encode({"outcome": "HOST_FAULT", "gas_used": 8192}),
            codec.encode(dict(outcome=GAS, gas_used=8191)), codec.encode(dict(outcome=GAS, gas_used=True)),
            codec.encode(dict(outcome=GAS, gas_used=50000001)),
            codec.encode(dict(outcome=OUTPUT, gas_used=8200, output=b"partial")),
            codec.encode(dict(outcome=DEPTH, gas_used=8221, abort_code=0)),
            codec.encode(dict(outcome="ABORT", gas_used=8200)),
            codec.encode(dict(outcome="ABORT", gas_used=8200, abort_code=2**32)),
            codec.encode(dict(outcome="OK", gas_used=8192, output="")),
            codec.encode(dict(outcome="OK", gas_used=8192)),
        ):
            with self.subTest(raw=raw), self.assertRaises(codec.CodecError):
                from_trusted_outcome(*args, raw, rule=RULE)
        with self.assertRaises(codec.CodecError):
            from_trusted_outcome(*fixture("output-partial-discard"), terminal("stats"), rule=RULE)

    def test_no_record_on_host_fault_or_rejection(self):
        artifact, data, limits = fixture("stats")
        with patch.object(Runner, "run", side_effect=HostFault("step guard")):
            with self.assertRaises(ExecutionError):
                record_execution(artifact, data, limits)
        for changes in (dict(gas_limit=8191), dict(memory_pages_limit=1), dict(call_depth_limit=0)):
            with self.assertRaises(QuestionRejected):
                record_execution(artifact, data, dict(limits, **changes))
        with self.assertRaisesRegex(QuestionRejected, "UNSUPPORTED_RULE"):
            from_trusted_outcome(artifact, data, limits, terminal("stats"), rule=RULE + ".other")

    def test_actual_bytes_rule_and_limits(self):
        artifact, data, old = fixture("stats")
        target = old.copy()
        records = [from_trusted_outcome(artifact, data, old, terminal("stats"), rule=RULE),
                   record_execution(artifact, data, old)]
        old["call_depth_limit"] = 64
        for record in records:
            self.assertEqual(record.predict(artifact, data, target), terminal("stats"))
            self.assertIsNone(record.predict(fixture("empty")[0], data, target))
            self.assertIsNone(record.predict(artifact, data + b"x", target))
            with self.assertRaises(QuestionRejected):
                record.predict(artifact, data, target, rule="unrelated")
            for changes in (dict(memory_pages_limit=3), dict(output_limit=-1), dict(gas_limit=True)):
                with self.assertRaises(QuestionRejected):
                    record.predict(artifact, data, dict(target, **changes))


class RecordedOutcomes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory(prefix="aclt-recorded-outcomes-")
        cls.addClassCleanup(temp.cleanup)
        cls.executor = Path(temp.name).resolve() / "executor"
        build_executor(PROBE / "src/independent_executor.rs", cls.executor)

    def reference(self, artifact, data, limits):
        question = ask(artifact, data, limits)
        actual = solve(question, artifact, data)
        self.assertEqual(verify(question, artifact, data, actual, executor=self.executor), Verdict("ACCEPT"))
        return actual.outcome

    def test_concurrent_parse_workloads_against_rust(self):
        from measure_parse_limit import DENSE, SPARSE, TARGETS, cases

        limiter = ArtifactParseLimiter(2)
        for prefix in (DENSE, SPARSE):
            for i, (artifact, saved, expected) in enumerate(cases(prefix)):
                with self.subTest(instructions=len(prefix) + 2, variant=i):
                    actual = list(saved.predict_many(artifact, b"", TARGETS, parse_limiter=limiter))
                    self.assertEqual(actual, expected)
                    self.assertEqual(actual[1].rejection, "INVALID_LIMITS")
                    self.assertEqual(actual[3].rejection, "RIR_REJECT_LIMITS")
                    for index in (0, 2):
                        self.assertEqual(actual[index].outcome,
                                         self.reference(artifact, b"", TARGETS[index]))

    def test_check_only_workloads_against_rust(self):
        from measure_function_parse import CASES, workload

        full = caps(50000000, 0, 1)
        low = dict(full, gas_limit=8192)
        for case in CASES:
            with self.subTest(case=case):
                raw = workload(case)
                saved = record_execution(raw, b"", full)
                results = list(saved.predict_many(raw, b"", [low, full]))
                for row, limits, kind in zip(results, (low, full), (GAS, "OK"), strict=True):
                    self.assertEqual(row.outcome, self.reference(raw, b"", limits))
                    self.assertEqual(codec.decode(row.outcome)["outcome"], kind)

    def test_large_imports_and_final_write_against_rust(self):
        from baseline import SUPPORT
        from measure_record_imports import write_artifact

        for size in (1 << 20, SUPPORT["output_bytes_max"]):
            with self.subTest(output=size):
                raw = write_artifact(size)
                full = caps(SUPPORT["gas_max"], size, 1)
                tight = dict(full, output_limit=size - 1)
                success = self.reference(raw, b"", full)
                failure = self.reference(raw, b"", tight)
                report = self.host_report(raw, b"", full)
                brief = from_trusted_outcome(raw, b"", full, success, rule=RULE)
                host = from_trusted_host_report(raw, b"", full, report, rule=RULE)
                self.assertIs(brief.outcome, success)
                self.assertEqual(host.outcome, success)
                self.assertEqual(codec.decode(failure)["outcome"], OUTPUT)
                self.assertIsNone(brief.predict(raw, b"", tight))
                self.assertEqual(host.predict(raw, b"", tight), failure)

    def test_existing_terminal_records_under_different_limits(self):
        count = 0
        for name, row in VECTORS.items():
            if row["expected"]["status"] != "TASK_OUTCOME":
                continue
            with self.subTest(name=name):
                artifact, data, old = fixture(name)
                original = terminal(name)
                self.assertEqual(self.reference(artifact, data, old), original)
                result = codec.decode(original)
                target = dict(old, gas_limit=result["gas_used"])
                if result["outcome"] == "OK":
                    target["output_limit"] = len(result["output"])
                if result["outcome"] != DEPTH:
                    target["call_depth_limit"] += 1
                self.assertNotEqual(target, old)
                with patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")):
                    record = from_trusted_outcome(artifact, data, old, original, rule=RULE)
                    candidate = record.predict(artifact, data, target)
                self.assertEqual(candidate, original)
                self.assertEqual(candidate, self.reference(artifact, data, target))
                count += 1
        self.assertEqual(count, 12)

    def test_equal_totals_different_last_paid_instruction(self):
        multiply, data, old = fixture("multiply")
        nops = program(artifact_module(), [(1,)] * 6)
        target = dict(old, gas_limit=8196)
        for artifact, used in ((multiply, 8194), (nops, 8196)):
            full = record_execution(artifact, data, old)
            self.assertEqual(full.outcome, terminal("multiply"))
            brief = from_trusted_outcome(artifact, data, old, full.outcome, rule=RULE)
            self.assertIsNone(brief.predict(artifact, data, target))
            candidate = full.predict(artifact, data, target)
            self.assertEqual(candidate, codec.encode(dict(outcome=GAS, gas_used=used)))
            self.assertEqual(candidate, self.reference(artifact, data, target))

    def test_one_run_many_queries_and_no_replay(self):
        artifact, data, limits = five_values()
        cases = ((9408, 143, GAS, 9392), (9409, 143, OUTPUT, 9409),
                 (9424, 144, GAS, 9424), (9425, 144, "OK", 9425))
        with patch.object(Runner, "run", autospec=True, side_effect=Runner.run) as run:
            source = record_execution(artifact, data, limits)
            predictions = [source.predict(artifact, data, caps(gas, size, 1)) for gas, size, _, _ in cases]
            self.assertEqual(run.call_count, 1)
        for candidate, (gas, size, kind, used) in zip(predictions, cases, strict=True):
            expected = dict(outcome=kind, gas_used=used)
            if kind == "OK":
                expected["output"] = ROWS
            self.assertEqual(candidate, codec.encode(expected))
            self.assertEqual(candidate, self.reference(artifact, data, caps(gas, size, 1)))

    def test_unpaid_write_and_later_unknown(self):
        artifact, data, _ = five_values()
        old = caps(9392, 143, 1)
        full = record_execution(artifact, data, old)
        self.assertEqual(full.outcome, codec.encode(dict(outcome=GAS, gas_used=9392)))
        brief = from_trusted_outcome(artifact, data, old, full.outcome, rule=RULE)
        self.assertIsNone(brief.predict(artifact, data, caps(9408, 143, 1)))
        for gas, size, known, kind, used in (
            (9408, 143, True, GAS, 9392), (9409, 143, False, OUTPUT, 9409),
            (9425, 144, False, "OK", 9425), (9425, 96, True, OUTPUT, 9284),
        ):
            target = caps(gas, size, 1)
            actual = self.reference(artifact, data, target)
            result = codec.decode(actual)
            self.assertEqual((result["outcome"], result["gas_used"]), (kind, used))
            self.assertEqual(full.predict(artifact, data, target), actual if known else None)

    @staticmethod
    def host_report(artifact, data, old):
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "artifact.cbor"
            input_file = Path(tmp) / "input.bin"
            report = Path(tmp) / "report.json"
            raw.write_bytes(artifact)
            input_file.write_bytes(data)
            args = [sys.executable, "-B", str(PROBE / "execute.py"), "--artifact", str(raw),
                    "--input", str(input_file), "--report", str(report)]
            for name, value in old.items():
                args.extend(["--" + name.replace("_", "-"), str(value)])
            subprocess.run(args, check=True, stdout=subprocess.DEVNULL, timeout=30)
            return json.loads(report.read_bytes())

    def test_compare_three_records_on_fixed_stats_axes(self):
        # Same targets as test_resource_outcomes' separate Python and Rust sweep.
        artifact, data, _ = five_values()
        old = caps(9425, 144, 1)
        full = record_execution(artifact, data, old)
        raw = record_execution(artifact, data, old, compact=False)
        brief = from_trusted_outcome(artifact, data, old, full.outcome, rule=RULE)
        report = self.host_report(artifact, data, old)
        imports = from_trusted_host_report(artifact, data, old, report, rule=RULE)
        self.assertEqual(full.outcome, imports.outcome)
        counts = Counter()
        targets = [(g, 144) for g in range(8192, 9426)] + [(9425, s) for s in range(144)]
        with patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")):
            converted = raw.compact()
            records = {"terminal": brief, "imports": imports, "steps": full, "raw": raw, "converted": converted}
            batches = {}
            for name, saved in records.items():
                queries = (caps(gas, size, 1) for gas, size in targets)
                batches[name] = list(saved.predict_many(artifact, data, queries))
                self.assertEqual(len(batches[name]), len(targets))
            # These three columns use 2824, 72 and 72 raw bytes, respectively.
            for budget in (0, 71, 72, 2824, 2967, 2968):
                queries = (caps(gas, size, 1) for gas, size in targets)
                result = full.predict_many(artifact, data, queries, decoded_cache_bytes=budget)
                self.assertEqual(list(result), batches["steps"], budget)
            pool = DecodedBlockPool(2968)
            streams = [records[name].predict_many(artifact, data, (caps(g, s, 1) for g, s in targets),
                                                  block_pool=pool) for name in records]
            self.assertEqual(list(zip(*streams, strict=True)), list(zip(*batches.values(), strict=True)))
            self.assertEqual(pool.resident_bytes, 0)
            for position, (gas, size) in enumerate(targets):
                with self.subTest(gas=gas, output=size):
                    args = artifact, data, caps(gas, size, 1)
                    expected = analyze_stats_root(*args).candidate(ROWS)
                    for name, saved in records.items():
                        candidate = saved.predict(*args)
                        self.assertEqual(batches[name][position], Prediction(candidate), name)
                        if name in ("raw", "converted"):
                            self.assertEqual(candidate, expected)
                        elif candidate is not None:
                            self.assertEqual(candidate, expected)
                            counts[name] += 1
        self.assertEqual(counts["steps"], len(targets))
        self.assertEqual(counts["terminal"], 1)
        self.assertGreater(counts["imports"], counts["terminal"])
        self.assertLess(counts["imports"], len(targets))
        print("fixed stats axes", dict(counts))

    def test_existing_execute_report_covers_imports_but_not_instruction_gaps(self):
        artifact, data, old = five_values()
        source = self.host_report(artifact, data, old)

        with patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")):
            record = from_trusted_host_report(artifact, data, old, source, rule=RULE)
            source["host_trace"].clear()
            cases = ((9391, 143, False), (9392, 143, True), (9408, 143, True),
                     (9409, 143, True), (9424, 144, False), (9425, 144, True))
            predictions = []
            for gas, size, known in cases:
                target = dict(old, gas_limit=gas, output_limit=size)
                predictions.append((target, known, record.predict(artifact, data, target)))
            self.assertIsNone(record.predict(artifact, data, caps(9409, 143, 1)))
        for target, known, candidate in predictions:
            with self.subTest(target=target):
                actual = self.reference(artifact, data, target)
                self.assertEqual(candidate, actual if known else None)

    def test_host_report_needs_consistent_calls_and_complete_output_size(self):
        artifact = program(artifact_module(), [(0x41, 0), (0x41, 1), (0x10, 3)])
        source = caps(8211, 1, 1)
        write = dict(name="output_write", args=[0, 1], gas_used=8211)
        report = dict(status="TASK_OUTCOME", result=dict(outcome="OK", gas_used=8211, output_hex="00"),
                      host_trace=[write])
        for changes in (dict(status="HOST_FAULT"), dict(result=dict(outcome=GAS, gas_used=8194)),
                        dict(host_trace=None), dict(host_trace=[]), dict(host_trace=[write, write]),
                        dict(host_trace=[dict(write, gas_used=8208)]),
                        dict(host_trace=[dict(write, gas_used=8212)]),
                        dict(host_trace=[dict(write, args=[0, True])]),
                        dict(host_trace=[dict(write, args=[131072, 1])]),
                        dict(host_trace=[dict(write, name="abort", args=[5])])):
            with self.subTest(changes=changes), self.assertRaises(codec.CodecError):
                from_trusted_host_report(artifact, b"", source, dict(report, **changes), rule=RULE)

    def test_order_sensitive_artifact_needs_its_own_input(self):
        fixed, data, limits = five_values()
        other = order_sensitive(fixed, limits)
        reordered = encode(2, [-1, 3, 5, 8, -2])
        target = caps(9460, 144, 1)
        for original, wrong, kind in ((data, reordered, GAS), (reordered, data, "OK")):
            source = record_execution(other, original, limits)
            self.assertIsNone(source.predict(other, wrong, target))
            self.assertIsNone(source.predict(fixed, original, target))
            candidate = source.predict(other, original, target)
            self.assertEqual(codec.decode(candidate)["outcome"], kind)
            self.assertEqual(candidate, self.reference(other, original, target))

    def test_non_resource_traps_and_import_arguments(self):
        module = artifact_module()
        old = caps(50000000, 4800000, 8)
        bad_write = program(module, [(0x41, 131072), (0x41, 1), (0x10, 3)])
        huge_write = program(module, [(0x41, 0), (0x41, -1), (0x10, 3)])
        abort = program(module, [(0x41, 0), (0x41, 1), (0x10, 3), (0x41, -1), (0x10, 4)])
        for artifact, gas, size, kind, used in (
            (bad_write, 8210, 0, GAS, 8194), (bad_write, 8211, 0, "TRAP_HOST_ARGUMENT", 8211),
            (huge_write, 50000000, 0, GAS, 8194),
            (abort, 8213, 0, OUTPUT, 8211), (abort, 8212, 1, GAS, 8212), (abort, 8213, 1, "ABORT", 8213),
        ):
            with self.subTest(gas=gas, size=size, kind=kind):
                full = record_execution(artifact, b"", old)
                target = caps(gas, size, 1)
                expected = dict(outcome=kind, gas_used=used)
                if kind == "ABORT":
                    expected["abort_code"] = 2**32 - 1
                candidate = full.predict(artifact, b"", target)
                self.assertEqual(candidate, codec.encode(expected))
                self.assertEqual(candidate, self.reference(artifact, b"", target))

    def test_first_unpaid_call_in_a_new_block(self):
        # The two constants finish block one. Only the second block contains
        # the attempted output charge, and its effect has never been observed.
        artifact = program(artifact_module(), [(1,)] * (BLOCK - 3)
                           + [(0x41, 0), (0x41, 1), (0x10, 3)])
        before = 8192 + BLOCK - 1
        source = record_execution(artifact, b"", caps(before, 0, 1))
        for gas, size, known, kind in ((before - 1, 0, True, GAS), (before, 0, True, GAS),
                                       (before + 16, 0, True, GAS), (before + 17, 0, False, OUTPUT),
                                       (before + 17, 1, False, "OK")):
            with self.subTest(gas=gas, size=size):
                args = artifact, b"", caps(gas, size, 1)
                actual = self.reference(*args)
                self.assertEqual(codec.decode(actual)["outcome"], kind)
                self.assertEqual(source.predict(*args), actual if known else None)

    def test_zero_length_writes_cross_output_block_boundary(self):
        # Equal cumulative sizes can span a whole block. Write number
        # BLOCK+1 is the first nonempty write and must be charged in full.
        empty = [(0x41, 0), (0x41, 0), (0x10, 3)]
        artifact = program(artifact_module(), empty * BLOCK + [(0x41, 0), (0x41, 1), (0x10, 3)])
        old = caps(50000000, 1, 1)
        full = record_execution(artifact, b"", old)
        raw = record_execution(artifact, b"", old, compact=False)
        last = codec.decode(raw.outcome)["gas_used"]
        for gas, size, kind in ((last - 1, 0, GAS), (last, 0, OUTPUT), (last, 1, "OK")):
            with self.subTest(gas=gas, size=size):
                args = artifact, b"", caps(gas, size, 1)
                actual = self.reference(*args)
                self.assertEqual(codec.decode(actual)["outcome"], kind)
                for record in full, raw, raw.compact():
                    self.assertEqual(record.predict(*args), actual)

    def test_depth_output_gas_matrix(self):
        # Each frame writes one byte, then calls itself. The first three
        # writes cost through 8211, 8234, 8257. Calls charge four more each.
        module = artifact_module()
        artifact = program(module, [(0x41, 0), (0x41, 1), (0x10, 3), (0x10, module.run)])
        sources = (
            (caps(8214, 4, 4), GAS, 8211, lambda g, o, d: g < 8215 or o == 0),
            (caps(8284, 1, 4), OUTPUT, 8234, lambda g, o, d: g < 8234 or o <= 1 or d == 1),
            (caps(8284, 4, 3), DEPTH, 8261, lambda g, o, d: g < 8261 or o < 3 or d <= 3),
            (caps(8284, 4, 4), DEPTH, 8284, lambda g, o, d: True),
        )
        records = []
        for old, kind, used, covered in sources:
            full = record_execution(artifact, b"", old)
            self.assertEqual(full.outcome, codec.encode(dict(outcome=kind, gas_used=used)))
            self.assertEqual(full.outcome, self.reference(artifact, b"", old))
            brief = from_trusted_outcome(artifact, b"", old, full.outcome, rule=RULE)
            raw = record_execution(artifact, b"", old, compact=False)
            records.append((brief, full, raw, raw.compact(), covered))
        gas_caps = [8192, 8194, 8210, 8211, 8214, 8215, 8233, 8234, 8237, 8238,
                    8256, 8257, 8260, 8261, 8284]
        counts = Counter()
        targets = list(product(gas_caps, range(5), range(1, 5)))
        batches = []
        for _, full, _, _, _ in records:
            batch = list(full.predict_many(artifact, b"", (caps(*triple) for triple in targets)))
            self.assertEqual(len(batch), len(targets))
            batches.append(batch)
            for budget in (0, 16, 4096):
                queries = (caps(*triple) for triple in targets)
                result = full.predict_many(artifact, b"", queries, decoded_cache_bytes=budget)
                self.assertEqual(list(result), batch, budget)
        # Prefixes from four distinct stopping conditions share only readings.
        for budget in (0, 16, 4096):
            pool = DecodedBlockPool(budget)
            streams = [full.predict_many(artifact, b"", (caps(*triple) for triple in targets),
                                         block_pool=pool) for _, full, _, _, _ in records]
            self.assertEqual(list(zip(*streams, strict=True)), list(zip(*batches, strict=True)))
            self.assertEqual(pool.resident_bytes, 0)
        for position, (gas, size, depth) in enumerate(targets):
            target = caps(gas, size, depth)
            actual = self.reference(artifact, b"", target)
            for index, (brief, full, raw, converted, covered) in enumerate(records):
                with self.subTest(source=index, gas=gas, size=size, depth=depth):
                    candidate = full.predict(artifact, b"", target)
                    self.assertEqual(candidate, actual if covered(gas, size, depth) else None)
                    self.assertEqual(batches[index][position], Prediction(candidate))
                    self.assertEqual(raw.predict(artifact, b"", target), candidate)
                    self.assertEqual(converted.predict(artifact, b"", target), candidate)
                    counts["step_known" if candidate is not None else "step_unknown"] += 1
                    terminal_only = brief.predict(artifact, b"", target)
                    if terminal_only is not None:
                        self.assertEqual(terminal_only, actual)
                    counts["terminal_known" if terminal_only is not None else "terminal_unknown"] += 1
        print("recursive write matrix", dict(counts))


if __name__ == "__main__":
    unittest.main()
