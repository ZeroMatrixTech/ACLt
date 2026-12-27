# SPDX-License-Identifier: Apache-2.0
"""Finite resource boundaries for the experimental stats core (#122)."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import runpy
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline import PROBE, ROOT, QuestionRejected, Verdict, ask, solve, verify
from cases import encode
from dualhost import fixture
from general_vm import artifact_module, program
from independent import execute, validate
from job import (
    HEADER, ROW, VALUE, admit_stats_root, compose_rows, freeze_slice, merge_job, prepare_job,
    record_verdict, stats_success_candidate,
)
from lan import handle_request, operations, request, run_job
from multivm_job import run_many
from runtime import Runner
from test_baseline import VECTORS, build_executor
from tools.formal_migration.s2_transport import receive, send
from tools.verification_profile import codec
from tree import prepare_tree
from wasm import artifact as encode_artifact

ROWS = (ROW.pack(0, 0, 2, 2, -1, 3) + ROW.pack(1, 2, 2, 13, 5, 8)
        + ROW.pack(2, 4, 1, -2, -2, -2))
GAS = "TRAP_GAS_EXHAUSTED"
OUTPUT = "TRAP_OUTPUT_LIMIT"


def node(op, *args, **fields):
    return dict(op=op, args=list(args), **fields)


def prefixed(artifact, limits, instructions):
    module = validate(artifact, limits)
    module.code[module.run - len(module.imports)][1][:0] = instructions
    return encode_artifact(module.canonical())


def order_sensitive(artifact, limits):
    # Only for a 56-byte input, read its first value into scratch memory.
    # Run one extra nop if the value is 3. Neither shard reaches the read.
    return prefixed(artifact, limits, [
        node(0x41, 0), node(0x10, 1), node(0x42, 56), node(0x51),
        node(4, body=[
            node(0x41, 0), node(0x42, 16), node(0x41, 0), node(0x41, 8), node(0x10, 2),
            node(0x41, 0), node(0x29, 3, 0), node(0x42, 3), node(0x51),
            node(4, body=[node(1)]),
        ]),
    ])


class ResourceOutcomes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory(prefix="aclt-resource-outcomes-")
        cls.addClassCleanup(temp.cleanup)
        cls.executor = Path(temp.name).resolve() / "executor"
        build_executor(PROBE / "src/independent_executor.rs", cls.executor)

    def setUp(self):
        self.artifact, self.data, limits = fixture()
        self.limits = dict(limits, gas_limit=9425, output_limit=144, call_depth_limit=1)

    def checked(self, artifact, data, gas, output, trap_or_bytes, used):
        limits = dict(self.limits, gas_limit=gas, output_limit=output)
        question = ask(artifact, data, limits)
        answer = solve(question, artifact, data)
        if isinstance(trap_or_bytes, bytes):
            expected = dict(outcome="OK", gas_used=used, output=trap_or_bytes)
        else:
            expected = dict(outcome=trap_or_bytes, gas_used=used)
        self.assertEqual(answer.outcome, codec.encode(expected))
        self.assertEqual(verify(question, artifact, data, answer, executor=self.executor), Verdict("ACCEPT"))
        return answer

    def test_fixed_rule_rejects_an_extra_nop_even_with_spare_gas(self):
        other = prefixed(self.artifact, self.limits, [node(1)])
        self.checked(other, self.data, 9425, 144, GAS, 9425)
        self.checked(other, self.data, 9426, 144, ROWS, 9426)
        _, slices = prepare_job(self.artifact, self.data, self.limits, allocate_gas=True)
        for shard, cap in zip(slices, (8719, 9018), strict=True):
            self.checked(other, shard.data, cap, 144, GAS, cap)
        limits = dict(self.limits, gas_limit=9426)
        self.assertIsNone(stats_success_candidate(other, self.data, limits, ROWS))
        for entry in (admit_stats_root, prepare_job, prepare_tree):
            with self.subTest(entry=entry.__name__), self.assertRaisesRegex(codec.CodecError, "unsupported stats"):
                entry(other, self.data, limits)
        with self.assertRaisesRegex(codec.CodecError, "unsupported stats"):
            freeze_slice(other, memoryview(self.data)[HEADER.size:], 2, 0, 2, limits, allocate_gas=True)
        for tree in (False, True):
            with TemporaryDirectory() as tmp, patch("lan.send") as send, patch("lan.solve") as worker:
                with self.assertRaisesRegex(codec.CodecError, "unsupported stats"):
                    run_job(None, other, self.data, limits, self.executor, Path(tmp), recursive=tree)
                send.assert_not_called()
                worker.assert_not_called()
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_peer_checks_actual_module_and_values_before_solve_or_verify(self):
        other = prefixed(self.artifact, self.limits, [node(1)])
        plan, slices = prepare_job(self.artifact, self.data, self.limits, allocate_gas=True)
        for action, shard in zip(("VERIFY", "SOLVE"), slices, strict=True):
            limits = codec.decode(shard.question)["limits"]
            invalid = shard.data[:-VALUE.size] + VALUE.pack(10**9 + 1)
            for artifact, data, reason in ((other, shard.data, "unsupported stats artifact"),
                                           (self.artifact, invalid, "invalid stats value")):
                with self.subTest(action=action, reason=reason):
                    changed = replace(shard, data=data, question=ask(artifact, data, limits))
                    answer = solve(changed.question, artifact, data) if action == "VERIFY" else None
                    raw = request(action, plan, artifact, changed, answer)
                    with patch("lan.solve") as worker, patch("lan.verify") as verifier:
                        with self.assertRaisesRegex(codec.CodecError, reason):
                            handle_request(raw, action, self.executor)
                        worker.assert_not_called()
                        verifier.assert_not_called()

    def test_dispatch_diagnostic_and_actual_first_failure(self):
        for gas, size, expected, used in (
            (9425, 144, ROWS, 9425), (9424, 144, GAS, 9424),
            (9425, 143, OUTPUT, 9409), (9424, 143, OUTPUT, 9409),
            (9409, 143, OUTPUT, 9409), (9408, 143, GAS, 9392), (9018, 144, GAS, 9016),
        ):
            with self.subTest(gas=gas, size=size):
                limits = dict(self.limits, gas_limit=gas, output_limit=size)
                ticket = (self.artifact, self.data, limits)
                if expected == ROWS:
                    self.assertEqual(codec.decode(admit_stats_root(*ticket))["limits"], limits)
                else:
                    reason = "gas limit" if gas < 9425 else "output limit"
                    with self.assertRaisesRegex(codec.CodecError, reason):
                        admit_stats_root(*ticket)
                    self.assertIsNone(stats_success_candidate(*ticket, ROWS))
                self.checked(self.artifact, self.data, gas, size, expected, used)

    def test_dual_limit_trap_has_exact_reason_cost_and_no_partial_output(self):
        question = ask(self.artifact, self.data, dict(self.limits, gas_limit=9424, output_limit=143))
        answer = solve(question, self.artifact, self.data)
        for change in (dict(outcome=GAS), dict(gas_used=9424), dict(output=ROWS[:136])):
            bad = replace(answer, outcome=codec.encode(dict(codec.decode(answer.outcome), **change)))
            self.assertEqual(verify(question, self.artifact, self.data, bad, executor=self.executor),
                             Verdict("REJECT", "OUTCOME_MISMATCH"))

    def test_all_eighteen_output_writes(self):
        # Recorded cumulative charges from the unmodified successful control.
        charged = (8722, 8747, 8772, 8797, 8822, 8847, 9033, 9058, 9083,
                   9108, 9133, 9158, 9284, 9309, 9334, 9359, 9384, 9409)
        runner = Runner(validate(self.artifact, self.limits), [self.data], **self.limits)
        runner.run()
        writes = [(e["gas_used"], e["args"][-1]) for e in runner.host.trace if e["name"] == "output_write"]
        self.assertEqual(writes, [(gas, 8) for gas in charged])
        for i, gas in enumerate(charged, 1):
            with self.subTest(write=i):
                self.checked(self.artifact, self.data, gas - 1, i * 8 - 1, GAS, gas - 17)
                self.checked(self.artifact, self.data, gas, i * 8 - 1, OUTPUT, gas)
                self.checked(self.artifact, self.data, gas, i * 8, GAS, gas)

    def test_gas_before_host_arguments_then_output_and_call_depth(self):
        module = artifact_module()
        for src, gas, cap, result, used in (
            (131072, 8210, 0, GAS, 8194), (131072, 8211, 0, "TRAP_HOST_ARGUMENT", 8211),
            (131071, 8211, 0, OUTPUT, 8211), (131071, 8211, 1, b"\x00", 8211),
        ):
            with self.subTest(src=src, gas=gas, cap=cap):
                write = program(module, [(0x41, src), (0x41, 1), (0x10, 3)])
                self.checked(write, b"", gas, cap, result, used)
        recurse = program(module, [(0x10, module.run)])
        self.checked(recurse, b"", 8195, 0, GAS, 8192)
        self.checked(recurse, b"", 8196, 0, "TRAP_CALL_DEPTH", 8196)

    def test_static_reject_and_host_fault_do_not_supply_task_bytes(self):
        with patch.object(sys, "path", sys.path.copy()):
            run_native = runpy.run_path(str(ROOT / "scripts/check-rir-independent.py"))["run_native"]
        limits = dict(self.limits, gas_limit=8192, output_limit=0)
        for changed in (dict(gas_limit=8191), dict(memory_pages_limit=1), dict(call_depth_limit=0)):
            with self.assertRaisesRegex(QuestionRejected, "RIR_REJECT_LIMITS"):
                ask(self.artifact, self.data, limits | changed)
        for steps, hook, status, code in (
            (1, "", "HOST_FAULT", "HOST_RESOURCE_OR_INTERNAL_FAILURE"),
            (2, "test-memory-fault", "HOST_FAULT", "HOST_RESOURCE_EXHAUSTED"),
            (2, "", "TASK_OUTCOME", None),
        ):
            with self.subTest(steps=steps, hook=hook), TemporaryDirectory() as tmp:
                row = dict(VECTORS["stats"], input_hex=self.data.hex(), hook=hook,
                           limits=dict(limits, max_steps=steps))
                python = execute(self.artifact, self.data, row["limits"], hook=hook)
                rust = run_native(self.executor, row, Path(tmp))
                for report in (python, rust):
                    self.assertEqual((report["status"], report.get("code")), (status, code))
                    if status == "HOST_FAULT":
                        self.assertNotIn("canonical_outcome_hex", report)
                        self.assertNotIn("result", report)
                    else:
                        self.assertEqual(bytes.fromhex(report["canonical_outcome_hex"]),
                                         codec.encode(dict(outcome=GAS, gas_used=8192)))

    def test_merge_and_root_result_have_different_resource_requirements(self):
        plan, slices = prepare_job(self.artifact, self.data, self.limits, allocate_gas=True)
        submissions = []
        for shard in slices:
            answer = solve(shard.question, self.artifact, shard.data)
            verdict = verify(shard.question, self.artifact, shard.data, answer, executor=self.executor)
            self.assertEqual(verdict, Verdict("ACCEPT"))
            submissions.append((answer, record_verdict(plan, shard.start, answer, verdict)))
        for gas, size, result, used in ((9425, 144, ROWS, 9425), (9018, 144, GAS, 9016)):
            # Changing just the root's gas does not change the two allocated questions.
            ticket = (self.artifact, self.data, dict(self.limits, gas_limit=gas, output_limit=size))
            merged = merge_job(plan, *ticket, submissions, allocate_gas=True)
            self.assertEqual(merged, ROWS)
            candidate = stats_success_candidate(*ticket, merged)
            actual = self.checked(self.artifact, self.data, gas, size, result, used)
            self.assertEqual(candidate, actual.outcome if result == ROWS else None)
        with self.assertRaisesRegex(codec.CodecError, "merged output size"):
            stats_success_candidate(self.artifact, self.data, self.limits, ROWS[:-1])

    def mispriced_root(self, question, artifact, data):
        answer = solve(question, artifact, data)
        if data != self.data:
            return answer
        value = codec.decode(answer.outcome)
        value["gas_used"] -= 1
        return replace(answer, outcome=codec.encode(value))

    def test_coordinator_rejects_wrong_root_gas_with_unchanged_output(self):
        def exchange(role, action, index, raw):
            return handle_request(raw, action, self.executor, leaf_index=index, leaf_count=3)[1]

        with TemporaryDirectory() as tmp, patch("multivm_job.solve", self.mispriced_root):
            with self.assertRaisesRegex(codec.CodecError, "whole-task outcome mismatch"):
                run_many(("A", "B", "C"), 3, Path(tmp), exchange, solve_budget=26049)
            self.assertFalse((Path(tmp) / "merged-output.bin").exists())
            self.assertFalse((Path(tmp) / "result.json").exists())

    def test_flat_and_tree_files_wait_for_exact_root_check(self):
        def peer(conn, count):
            plan = None
            for action, index, _ in operations(count):
                plan, reply = handle_request(receive(conn), action, self.executor, prior_plan=plan,
                                             leaf_index=index, leaf_count=count)
                send(conn, reply)

        for count, budget in ((2, 17737), (3, 26049)):
            for change in (False, True):
                with self.subTest(leaves=count, changed=change), TemporaryDirectory() as tmp:
                    output = Path(tmp)
                    local, remote = socket.socketpair()
                    with ThreadPoolExecutor(1) as pool, local, remote, patch(
                            "lan.solve", self.mispriced_root if change else solve):
                        local.settimeout(15)
                        remote.settimeout(15)
                        worker = pool.submit(peer, remote, count)
                        args = (local, self.artifact, self.data, self.limits, self.executor, output)
                        if change:
                            with self.assertRaisesRegex(codec.CodecError, "whole-task outcome mismatch"):
                                run_job(*args, solve_budget=budget, recursive=count == 3)
                            expected = set()
                        else:
                            run_job(*args, solve_budget=budget, recursive=count == 3)
                            expected = {"merged-output.bin", "reference-output.bin"}
                            if count == 3:
                                expected.add("flat-output.bin")
                        worker.result()
                    self.assertEqual({p.name for p in output.glob("*-output.bin")}, expected)
                    for name in expected:
                        self.assertEqual((output / name).read_bytes(), ROWS)

    def test_same_leaf_outcomes_different_whole_outcomes(self):
        other = order_sensitive(self.artifact, self.limits)
        caps = dict(self.limits, gas_limit=9460)
        pairs = []
        # These ordinary questions do not use the fixed job's admission or allocation.
        for first, total, result in (((3, -1), 9461, GAS), ((-1, 3), 9460, ROWS)):
            with self.subTest(first=first):
                values = first + (5, 8, -2)
                data = encode(2, values)
                left = self.checked(other, encode(2, first), 9460, 144, ROWS[:48], 8727)
                right_rows = ROW.pack(0, 0, 2, 13, 5, 8) + ROW.pack(1, 2, 1, -2, -2, -2)
                right = self.checked(other, encode(2, values[2:]), 9460, 144, right_rows, 9026)
                pairs.append((left.outcome, right.outcome))
                merged = compose_rows(0, 5, 2, [(0, 2, codec.decode(left.outcome)["output"]),
                                               (2, 5, codec.decode(right.outcome)["output"])])
                self.assertEqual(merged, ROWS)
                self.assertIsNone(stats_success_candidate(other, data, caps, merged))
                self.checked(other, data, 9461, 144, ROWS, total)
                self.checked(other, data, 9460, 144, result, 9460)
        self.assertEqual(pairs[0], pairs[1])


if __name__ == "__main__":
    unittest.main()
