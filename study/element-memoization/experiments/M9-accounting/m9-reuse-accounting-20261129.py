#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic accounting replay for M9 no-reuse, manual reuse, and auto reuse.

Measures source historical expenditure, source loading/re-verification work,
target protocol billing (charged_gas), actual dispatch/admission/delivery work,
and candidate discovery/lookup work on fixed inputs and target plans without
modifying M9 runtime modules.  All quantities are reported in their native units
without cross-unit conversion (see issue #124).
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import inspect
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

REPO_ROOT = Path(__file__).resolve().parents[4]
BASELINE_DIR = REPO_ROOT / "experiments/aclt-minimal-verifier-baseline"
TESTS_DIR = BASELINE_DIR / "tests"
sys.path[:0] = [str(BASELINE_DIR), str(TESTS_DIR), str(REPO_ROOT)]

import baseline
import general_job
import general_vm
from baseline import PROBE
from general_job import INT, Job, Journal, digest, handle
from general_vm import DEFAULT_BUDGET, fixture, run, source_journal
from multivm_job import assignments
from test_baseline import build_executor
from tools.verification_profile import codec as c

ROLES = ("A", "B", "C")
BASE_TASKS = [{"literal": 2}, {"literal": 2}, {"double": 0}, {"literal": 11}]
TARGET_ORDER = (2, 0, 1, 3)
SOURCE_ORDER = (0, 1, 2, 3)


def change(job: Job, *, nonce: bytes, tasks=None, caps=None) -> Job:
    """Clone a fixture job with explicit nonce and optional tasks/caps overrides."""
    declaration = c.decode(job.declaration)
    plan = c.decode(job.plan)
    if tasks is not None:
        declaration["tasks"] = tasks
    if caps is not None:
        plan["caps"] = caps
    declaration_raw = c.encode(declaration)
    plan_raw = c.encode(plan)
    execution_raw = c.encode(
        dict(
            declaration_id=digest("Declaration", declaration_raw),
            plan_id=digest("Plan", plan_raw),
            nonce=nonce,
            budget=job.budget,
        )
    )
    return Job(declaration_raw, plan_raw, execution_raw, job.artifacts)


def _key_payload_bytes(key) -> int:
    total = 0
    for item in key:
        if isinstance(item, bytes):
            total += len(item)
        elif isinstance(item, str):
            total += len(item.encode("utf-8"))
    return total


def _frame_payload_bytes(frame: dict) -> int:
    total = 0
    for field in ("artifact", "data", "dependency", "answer"):
        value = frame.get(field)
        if type(value) is bytes:
            total += len(value)
    return total


def _source_accept_scan_steps(source: Journal, source_slot: int) -> int:
    for idx, entry in enumerate(source.events, start=1):
        if entry["kind"] == "ACCEPT" and entry["slot"] == source_slot:
            return idx
    raise RuntimeError(f"source slot {source_slot} ACCEPT event not found")


class PhaseMeter:
    """Non-invasive counter collector for one M9 phase (source, load, or target)."""

    def __init__(self, *, mode: str):
        self.mode = mode
        # Dispatch / execution
        self.solve_dispatches = 0
        self.verify_dispatches = 0
        self.solve_request_bytes = 0
        self.solve_response_bytes = 0
        self.verify_request_bytes = 0
        self.verify_response_bytes = 0
        self.solve_payload_bytes = 0
        self.verify_payload_bytes = 0
        self.baseline_ask_calls = 0
        self.baseline_solve_calls = 0
        self.baseline_verify_calls = 0
        self.rust_verifier_invocations = 0
        self.dispatch_trace: list[dict] = []

        # Journal / admission / persistence
        self.journal_add_calls = 0
        self.journal_add_by_kind: dict[str, int] = {}
        self.journal_fsync_file_calls = 0
        self.journal_fsync_dir_calls = 0
        self.journal_bytes_written_total = 0
        self.apply_event_total = 0
        self.apply_event_in_add_replay = 0
        self.apply_event_outside_add = 0
        self.apply_event_by_kind: dict[str, int] = {}
        self.apply_reuse_calls_total = 0
        self.apply_reuse_in_add_replay = 0
        self.apply_reuse_scan_steps_total = 0
        self.apply_reuse_scan_steps_in_add_replay = 0
        self.apply_reuse_request_cbor_bytes_decoded = 0

        # Job.question calls by caller context
        self.job_question_total = 0
        self.reuse_frame_calls = 0
        self.job_question_by_context: dict[str, int] = {
            "run_lookup_or_reuse_prep": 0,
            "journal_frame_live": 0,
            "journal_frame_add_replay": 0,
            "apply_reuse_add_replay": 0,
            "other": 0,
        }

        # Candidate discovery & lookup (auto_reuse / manual_reuse)
        self.index_build_calls = 0
        self.index_source_events_scanned = 0
        self.index_accept_events_indexed = 0
        self.index_request_cbor_bytes_decoded = 0
        self.index_unique_keys = 0
        self.index_duplicate_keys_skipped = 0
        self.index_key_payload_bytes = 0
        self.reuse_key_calls_index = 0
        self.reuse_key_calls_lookup = 0
        self.reuse_key_question_cbor_bytes_index = 0
        self.reuse_key_question_cbor_bytes_lookup = 0
        self.reuse_key_limits_cbor_bytes_index = 0
        self.reuse_key_limits_cbor_bytes_lookup = 0

        # Source loading specific
        self.source_cbor_bytes_read = 0
        self.source_events_loaded = 0

        # Optional wall-clock reference (excluded from default deterministic stdout)
        self.wall_ns = 0

        # Internal call-stack flags
        self._in_add_replay = False
        self._in_frame = False
        self._in_apply_reuse = False
        self._in_index_build = False

    def make_exchange(self, executor: Path):
        def metered_exchange(role: str, raw: bytes) -> bytes:
            request = c.decode(raw)
            action = request["action"]
            response = handle(raw, executor)
            payload_bytes = _frame_payload_bytes(request)
            entry = {
                "slot": request["slot"],
                "attempt": request["attempt"],
                "role": role,
                "action": action,
                "request_bytes": len(raw),
                "response_bytes": len(response),
                "payload_bytes": payload_bytes,
            }
            if action == "SOLVE":
                self.solve_dispatches += 1
                self.solve_request_bytes += len(raw)
                self.solve_response_bytes += len(response)
                self.solve_payload_bytes += payload_bytes
                answer_bytes = c.decode(response)["answer"]
                parsed = general_job.decode_answer(answer_bytes)
                outcome = c.decode(parsed.outcome)
                entry["gas_used"] = outcome["gas_used"]
                entry["outcome"] = outcome["outcome"]
            elif action == "VERIFY":
                self.verify_dispatches += 1
                self.verify_request_bytes += len(raw)
                self.verify_response_bytes += len(response)
                self.verify_payload_bytes += payload_bytes
                entry["verdict"] = c.decode(response)["verdict"]
            self.dispatch_trace.append(entry)
            return response

        return metered_exchange

    @contextmanager
    def instrument(self):
        orig_add = Journal.add
        orig_apply_event = Journal.apply_event
        orig_apply_reuse = Journal.apply_reuse
        orig_frame = Journal.frame
        orig_question = Job.question
        orig_reuse_frame = Job.reuse_frame
        orig_ask = general_job.ask
        orig_solve = general_job.solve
        orig_verify = general_job.verify
        orig_index = getattr(general_vm, "original_reuse_index", None)
        orig_reuse_key = getattr(general_vm, "reuse_key", None)

        meter = self

        def wrapped_add(self_journal, kind, **fields):
            prev_len = len(self_journal.events)
            meter._in_add_replay = True
            try:
                result = orig_add(self_journal, kind, **fields)
            finally:
                meter._in_add_replay = False
            if len(self_journal.events) > prev_len:
                meter.journal_add_calls += 1
                meter.journal_add_by_kind[kind] = meter.journal_add_by_kind.get(kind, 0) + 1
                meter.journal_fsync_file_calls += 1
                meter.journal_fsync_dir_calls += 1
                meter.journal_bytes_written_total += len(c.encode(self_journal.events))
            return result

        def wrapped_apply_event(self_journal, event, recorded):
            kind = event["kind"]
            meter.apply_event_total += 1
            meter.apply_event_by_kind[kind] = meter.apply_event_by_kind.get(kind, 0) + 1
            if meter._in_add_replay:
                meter.apply_event_in_add_replay += 1
            else:
                meter.apply_event_outside_add += 1
            return orig_apply_event(self_journal, event, recorded)

        def wrapped_apply_reuse(self_journal, event, recorded):
            meter.apply_reuse_calls_total += 1
            if meter._in_add_replay:
                meter.apply_reuse_in_add_replay += 1
            source_slot = c.uint(event["source_slot"])
            scan_steps = _source_accept_scan_steps(self_journal.source, source_slot)
            meter.apply_reuse_scan_steps_total += scan_steps
            if meter._in_add_replay:
                meter.apply_reuse_scan_steps_in_add_replay += scan_steps
            original = self_journal.source.events[scan_steps - 1]
            meter.apply_reuse_request_cbor_bytes_decoded += len(original["request"])
            prev_flag = meter._in_apply_reuse
            meter._in_apply_reuse = True
            try:
                return orig_apply_reuse(self_journal, event, recorded)
            finally:
                meter._in_apply_reuse = prev_flag

        def wrapped_frame(self_journal, slot, attempt, action, answer=None, boot=None):
            prev_flag = meter._in_frame
            meter._in_frame = True
            try:
                return orig_frame(self_journal, slot, attempt, action, answer=answer, boot=boot)
            finally:
                meter._in_frame = prev_flag

        def wrapped_question(self_job, slot, accepted):
            meter.job_question_total += 1
            if meter._in_apply_reuse and meter._in_add_replay:
                meter.job_question_by_context["apply_reuse_add_replay"] += 1
            elif meter._in_frame and meter._in_add_replay:
                meter.job_question_by_context["journal_frame_add_replay"] += 1
            elif meter._in_frame:
                meter.job_question_by_context["journal_frame_live"] += 1
            elif not meter._in_add_replay:
                meter.job_question_by_context["run_lookup_or_reuse_prep"] += 1
            else:
                meter.job_question_by_context["other"] += 1
            return orig_question(self_job, slot, accepted)

        def wrapped_reuse_frame(self_job, slot, accepted):
            meter.reuse_frame_calls += 1
            return orig_reuse_frame(self_job, slot, accepted)

        def wrapped_ask(*args, **kwargs):
            meter.baseline_ask_calls += 1
            return orig_ask(*args, **kwargs)

        def wrapped_solve(*args, **kwargs):
            meter.baseline_solve_calls += 1
            return orig_solve(*args, **kwargs)

        def wrapped_verify(*args, **kwargs):
            meter.baseline_verify_calls += 1
            if kwargs.get("executor") is not None:
                meter.rust_verifier_invocations += 1
            return orig_verify(*args, **kwargs)

        def wrapped_index(source):
            meter.index_build_calls += 1
            meter.index_source_events_scanned += len(source.events)
            accept_events = [e for e in source.events if e["kind"] == "ACCEPT"]
            meter.index_accept_events_indexed += len(accept_events)
            meter.index_request_cbor_bytes_decoded += sum(len(e["request"]) for e in accept_events)
            prev_flag = meter._in_index_build
            meter._in_index_build = True
            try:
                index = orig_index(source)
            finally:
                meter._in_index_build = prev_flag
            meter.index_unique_keys += len(index)
            meter.index_duplicate_keys_skipped += len(accept_events) - len(index)
            meter.index_key_payload_bytes += sum(_key_payload_bytes(k) for k in index)
            return index

        def wrapped_reuse_key(operation, frame):
            key = orig_reuse_key(operation, frame)
            q_len = len(frame["question"])
            lim_len = len(key[4])
            if meter._in_index_build:
                meter.reuse_key_calls_index += 1
                meter.reuse_key_question_cbor_bytes_index += q_len
                meter.reuse_key_limits_cbor_bytes_index += lim_len
            else:
                meter.reuse_key_calls_lookup += 1
                meter.reuse_key_question_cbor_bytes_lookup += q_len
                meter.reuse_key_limits_cbor_bytes_lookup += lim_len
            return key

        Journal.add = wrapped_add
        Journal.apply_event = wrapped_apply_event
        Journal.apply_reuse = wrapped_apply_reuse
        Journal.frame = wrapped_frame
        Job.question = wrapped_question
        Job.reuse_frame = wrapped_reuse_frame
        general_job.ask = wrapped_ask
        general_job.solve = wrapped_solve
        general_job.verify = wrapped_verify
        if orig_index is not None:
            general_vm.original_reuse_index = wrapped_index
        if orig_reuse_key is not None:
            general_vm.reuse_key = wrapped_reuse_key

        t0 = time.monotonic_ns()
        try:
            yield meter
        finally:
            meter.wall_ns = time.monotonic_ns() - t0
            Journal.add = orig_add
            Journal.apply_event = orig_apply_event
            Journal.apply_reuse = orig_apply_reuse
            Journal.frame = orig_frame
            Job.question = orig_question
            Job.reuse_frame = orig_reuse_frame
            general_job.ask = orig_ask
            general_job.solve = orig_solve
            general_job.verify = orig_verify
            if orig_index is not None:
                general_vm.original_reuse_index = orig_index
            if orig_reuse_key is not None:
                general_vm.reuse_key = orig_reuse_key


def summarize_single_pass_replay(job: Job, journal: Journal, source: Journal | None) -> dict:
    """Replay the finalized journal once from scratch and verify final equality."""
    meter = PhaseMeter(mode="single_pass_replay")
    with meter.instrument():
        replayed = Journal(job, journal.path, journal.events, source=source)
    if replayed.final != journal.final:
        raise AssertionError("single-pass replay final differs from live journal final")
    return {
        "events": len(journal.events),
        "apply_event_calls": meter.apply_event_total,
        "apply_reuse_calls": meter.apply_reuse_calls_total,
        "apply_reuse_source_scan_steps": meter.apply_reuse_scan_steps_total,
        "apply_reuse_request_cbor_bytes_decoded": meter.apply_reuse_request_cbor_bytes_decoded,
        "job_question_calls": meter.job_question_total,
        "reuse_frame_calls": meter.reuse_frame_calls,
        "baseline_ask_calls": meter.baseline_ask_calls,
    }


def extract_slot_audit(job: Job, journal: Journal, source: Journal | None, dispatch_trace: list[dict]) -> list[dict]:
    """Produce per-slot execution order, admission mode, source slot, and billing."""
    by_slot_dispatch: dict[int, list[dict]] = {}
    for row in dispatch_trace:
        by_slot_dispatch.setdefault(row["slot"], []).append(row)

    rows = []
    step_order = 0
    for event in journal.events:
        if event["kind"] not in ("ACCEPT", "REUSE"):
            continue
        step_order += 1
        slot = event["slot"]
        task = job.tasks[slot]
        op = next(iter(task))
        if event["kind"] == "REUSE":
            src_slot = event["source_slot"]
            scan_steps = _source_accept_scan_steps(source, src_slot) if source is not None else 0
            rows.append(
                {
                    "exec_step": step_order,
                    "slot": slot,
                    "task": task,
                    "operation": op,
                    "cap_gas": job.caps[slot],
                    "admission": "REUSE",
                    "source_slot": src_slot,
                    "source_scan_steps_single_pass": scan_steps,
                    "dispatches": 0,
                    "charged_gas": 0,
                    "wire_bytes": 0,
                    "output_i64": INT.unpack(journal.accepted[slot]["output"])[0],
                    "evidence_changed_vs_source": (
                        journal.accepted[slot]["evidence"] != source.accepted[src_slot]["evidence"]
                        if source is not None
                        else None
                    ),
                }
            )
        else:
            d_rows = by_slot_dispatch.get(slot, [])
            solve_rows = [r for r in d_rows if r["action"] == "SOLVE"]
            charged = sum(r["gas_used"] for r in solve_rows)
            wire = sum(r["request_bytes"] + r["response_bytes"] for r in d_rows)
            rows.append(
                {
                    "exec_step": step_order,
                    "slot": slot,
                    "task": task,
                    "operation": op,
                    "cap_gas": job.caps[slot],
                    "admission": "ACCEPT",
                    "source_slot": None,
                    "source_scan_steps_single_pass": 0,
                    "dispatches": len(d_rows),
                    "charged_gas": charged,
                    "wire_bytes": wire,
                    "output_i64": INT.unpack(journal.accepted[slot]["output"])[0],
                    "evidence_changed_vs_source": None,
                }
            )
    return rows


def run_target_path(
    *,
    name: str,
    target: Job,
    expected_output: list[int],
    path: Path,
    executor: Path,
    source: Journal | None = None,
    reuse: dict[int, int] | None = None,
    auto_reuse: bool = False,
) -> dict:
    meter = PhaseMeter(mode=name)
    exchange = meter.make_exchange(executor)
    kwargs = dict(order=TARGET_ORDER)
    if source is not None:
        kwargs["source"] = source
    if reuse is not None:
        kwargs["reuse"] = reuse
    if auto_reuse:
        kwargs["auto_reuse"] = True

    with meter.instrument():
        journal, status = run(target, ROLES, path, exchange, **kwargs)

    if status != "PUBLISHED":
        raise AssertionError(f"{name}: expected PUBLISHED, got {status}")
    if journal.final["output"] != expected_output:
        raise AssertionError(
            f"{name}: output {journal.final['output']} != expected {expected_output}"
        )

    accept_events = [e for e in journal.events if e["kind"] == "ACCEPT"]
    reuse_events = [e for e in journal.events if e["kind"] == "REUSE"]
    reuse_map = {e["slot"]: e["source_slot"] for e in reuse_events}
    slot_audit = extract_slot_audit(target, journal, source, meter.dispatch_trace)
    single_pass = summarize_single_pass_replay(target, journal, source)

    # Dependency delivery channel for slot 0 -> slot 2 (double(0))
    slot0_admission = next(r["admission"] for r in slot_audit if r["slot"] == 0)
    slot2_admission = next(r["admission"] for r in slot_audit if r["slot"] == 2)
    if slot2_admission == "REUSE":
        dep_delivery_channel = (
            "local-memory-to-reuse-match"
            if slot0_admission == "REUSE"
            else "dispatched-slot0-output-to-local-reuse-match"
        )
        dep_wire_bytes_on_slot2 = 0
    else:
        dep_delivery_channel = "wire-SOLVE-and-VERIFY-frames-for-slot2"
        # Slot 2 carries 8B data (slot 0 output) + 32B dependency (slot 0 evidence) in SOLVE and VERIFY
        dep_wire_bytes_on_slot2 = 2 * (INT.size + 32)

    # Lookup counts
    if auto_reuse:
        lookup_dict_probes = len(target.tasks)
        lookup_hits = len(reuse_events)
        lookup_misses = len(accept_events)
        manual_table_entries = 0
    elif reuse is not None:
        lookup_dict_probes = len(target.tasks)
        lookup_hits = len(reuse_events)
        lookup_misses = len(accept_events)
        manual_table_entries = len(reuse)
    else:
        lookup_dict_probes = 0
        lookup_hits = 0
        lookup_misses = 0
        manual_table_entries = 0

    return {
        "path_name": name,
        "status": status,
        "final_output": journal.final["output"],
        "protocol_billing": {
            "charged_gas": journal.charged,
            "budget_gas": target.budget,
            "reserved_final_gas": journal.reserved,
            "attempts_recorded": len(journal.attempts),
        },
        "dispatch_and_execution": {
            "solve_dispatches": meter.solve_dispatches,
            "verify_dispatches": meter.verify_dispatches,
            "total_exchange_calls": meter.solve_dispatches + meter.verify_dispatches,
            "python_solve_calls": meter.baseline_solve_calls,
            "rust_verifier_subprocesses": meter.rust_verifier_invocations,
            "solve_request_bytes": meter.solve_request_bytes,
            "solve_response_bytes": meter.solve_response_bytes,
            "verify_request_bytes": meter.verify_request_bytes,
            "verify_response_bytes": meter.verify_response_bytes,
            "total_wire_bytes": (
                meter.solve_request_bytes
                + meter.solve_response_bytes
                + meter.verify_request_bytes
                + meter.verify_response_bytes
            ),
            "solve_payload_bytes": meter.solve_payload_bytes,
            "verify_payload_bytes": meter.verify_payload_bytes,
        },
        "admission_and_journal": {
            "accept_events": len(accept_events),
            "reuse_events": len(reuse_events),
            "reuse_mapping": reuse_map,
            "total_journal_events": len(journal.events),
            "journal_add_commits": meter.journal_add_calls,
            "journal_add_by_kind": meter.journal_add_by_kind,
            "fsync_file_calls": meter.journal_fsync_file_calls,
            "fsync_dir_calls": meter.journal_fsync_dir_calls,
            "journal_bytes_written_cumulative": meter.journal_bytes_written_total,
            "final_journal_cbor_bytes": path.stat().st_size,
            "apply_event_calls_live_total": meter.apply_event_total,
            "apply_event_by_kind_live": meter.apply_event_by_kind,
            "apply_reuse_calls_live_replay": meter.apply_reuse_calls_total,
            "apply_reuse_source_scan_steps_live_replay": meter.apply_reuse_scan_steps_total,
            "apply_reuse_request_cbor_bytes_decoded_live": meter.apply_reuse_request_cbor_bytes_decoded,
            "job_question_calls_live_total": meter.job_question_total,
            "reuse_frame_calls_live_total": meter.reuse_frame_calls,
            "job_question_by_context_live": meter.job_question_by_context,
            "baseline_ask_calls_live_total": meter.baseline_ask_calls,
            "single_pass_verification_replay": single_pass,
        },
        "candidate_discovery_and_lookup": {
            "auto_reuse_enabled": auto_reuse,
            "manual_table_entries": manual_table_entries,
            "index_build_calls": meter.index_build_calls,
            "index_source_events_scanned": meter.index_source_events_scanned,
            "index_accept_events_indexed": meter.index_accept_events_indexed,
            "index_request_cbor_bytes_decoded": meter.index_request_cbor_bytes_decoded,
            "index_unique_keys": meter.index_unique_keys,
            "index_duplicate_keys_skipped": meter.index_duplicate_keys_skipped,
            "index_key_payload_bytes": meter.index_key_payload_bytes,
            "reuse_key_calls_index": meter.reuse_key_calls_index,
            "reuse_key_calls_lookup": meter.reuse_key_calls_lookup,
            "reuse_key_question_cbor_bytes_index": meter.reuse_key_question_cbor_bytes_index,
            "reuse_key_question_cbor_bytes_lookup": meter.reuse_key_question_cbor_bytes_lookup,
            "reuse_key_limits_cbor_bytes_index": meter.reuse_key_limits_cbor_bytes_index,
            "reuse_key_limits_cbor_bytes_lookup": meter.reuse_key_limits_cbor_bytes_lookup,
            "lookup_probes": lookup_dict_probes,
            "lookup_hits": lookup_hits,
            "lookup_misses": lookup_misses,
        },
        "delivery_and_merge": {
            "dependency_edges": len(target.dependencies),
            "dependency_edge_spec": target.dependencies,
            "dependency_output_bytes": len(target.dependencies) * INT.size,
            "dependency_evidence_bytes": len(target.dependencies) * 32,
            "dependency_delivery_channel": dep_delivery_channel,
            "dependency_wire_bytes_on_slot2": dep_wire_bytes_on_slot2,
            "merge_leaf_count": len(target.tasks),
            "merge_input_bytes": len(target.tasks) * INT.size,
            "final_evidence_count": len(journal.final["evidence"]),
            "final_evidence_bytes": sum(len(x) for x in journal.final["evidence"]),
            "final_output_digest_sha256": journal.final["output_digest"].hex(),
            "final_journal_digest_sha256": journal.final["journal_digest"].hex(),
        },
        "slot_audit": slot_audit,
        "wall_ns_reference": meter.wall_ns,
    }


def run_experiment(*, executor_path: Path | None = None) -> dict:
    has_auto_reuse = "auto_reuse" in inspect.signature(run).parameters
    if not has_auto_reuse:
        raise RuntimeError(
            "general_vm.run does not expose auto_reuse; merge or checkout feat/m9-bound-reuse (#227) first"
        )

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        if executor_path is None:
            executor = root / "independent_executor"
            build_executor(PROBE / "src/independent_executor.rs", executor)
            executor_source = "compiled-from-independent_executor.rs-in-tempdir"
        else:
            executor = executor_path
            executor_source = str(executor_path)

        # Shared fixed fixture objects
        base_job = fixture(bytes(32), DEFAULT_BUDGET)
        source_job = change(base_job, nonce=b"a" * 32, tasks=BASE_TASKS)
        source_path = root / "source.cbor"

        # Phase 0a: Source historical execution
        src_meter = PhaseMeter(mode="source_historical")
        src_exchange = src_meter.make_exchange(executor)
        with src_meter.instrument():
            original_journal, src_status = run(
                source_job, ROLES, source_path, src_exchange, order=SOURCE_ORDER
            )
        if src_status != "PUBLISHED":
            raise AssertionError(f"source execution failed: {src_status}")
        src_single_pass = summarize_single_pass_replay(source_job, original_journal, None)
        src_slot_audit = extract_slot_audit(
            source_job, original_journal, None, src_meter.dispatch_trace
        )

        # Phase 0b: Source record loading & re-verification (source_journal)
        load_meter = PhaseMeter(mode="source_load_verify")
        load_meter.source_cbor_bytes_read = source_path.stat().st_size
        with load_meter.instrument():
            verified_source = source_journal(source_job, source_path, executor)
        load_meter.source_events_loaded = len(verified_source.events)
        source_accept_events = [e for e in verified_source.events if e["kind"] == "ACCEPT"]
        load_verify_req_bytes = sum(len(e["request"]) for e in source_accept_events)
        load_verify_resp_bytes = sum(len(e["response"]) for e in source_accept_events)

        # Target fixtures (all flat=True, order=(2, 0, 1, 3), same verified_source)
        flat_base = fixture(bytes(32), DEFAULT_BUDGET, flat=True)
        batch1_target = change(flat_base, nonce=b"b" * 32, tasks=BASE_TASKS)
        batch2_target = change(
            flat_base,
            nonce=b"d" * 32,
            tasks=[{"literal": 3}, *BASE_TASKS[1:]],
        )
        batch3_target = change(
            flat_base,
            nonce=b"c" * 32,
            tasks=BASE_TASKS,
            caps=[8233, *flat_base.caps[1:]],
        )

        # Sanity-check Batch 1 declaration/plan relation
        assert batch1_target.declaration_id == source_job.declaration_id
        assert batch1_target.plan_id != source_job.plan_id

        # Batch 1: primary ReuseTests batch (same declaration, plan tree changed to flat)
        b1_no_reuse = run_target_path(
            name="no_reuse",
            target=batch1_target,
            expected_output=[2, 2, 4, 11],
            path=root / "b1_no_reuse.cbor",
            executor=executor,
        )
        b1_manual_reuse = run_target_path(
            name="manual_reuse",
            target=batch1_target,
            expected_output=[2, 2, 4, 11],
            path=root / "b1_manual_reuse.cbor",
            executor=executor,
            source=verified_source,
            reuse={0: 1, 1: 0, 2: 2, 3: 3},
        )
        b1_auto_reuse = run_target_path(
            name="auto_reuse",
            target=batch1_target,
            expected_output=[2, 2, 4, 11],
            path=root / "b1_auto_reuse.cbor",
            executor=executor,
            source=verified_source,
            auto_reuse=True,
        )

        # Batch 2: partial reuse with dependency cascade (slot 0 literal 2 -> 3)
        b2_no_reuse = run_target_path(
            name="no_reuse",
            target=batch2_target,
            expected_output=[3, 2, 6, 11],
            path=root / "b2_no_reuse.cbor",
            executor=executor,
        )
        b2_manual_reuse = run_target_path(
            name="manual_reuse",
            target=batch2_target,
            expected_output=[3, 2, 6, 11],
            path=root / "b2_manual_reuse.cbor",
            executor=executor,
            source=verified_source,
            reuse={1: 0, 3: 3},
        )
        b2_auto_reuse = run_target_path(
            name="auto_reuse",
            target=batch2_target,
            expected_output=[3, 2, 6, 11],
            path=root / "b2_auto_reuse.cbor",
            executor=executor,
            source=verified_source,
            auto_reuse=True,
        )

        # Batch 3: single-slot cap change (slot 0 cap 8232 -> 8233)
        b3_no_reuse = run_target_path(
            name="no_reuse",
            target=batch3_target,
            expected_output=[2, 2, 4, 11],
            path=root / "b3_no_reuse.cbor",
            executor=executor,
        )
        b3_manual_matched_cap = run_target_path(
            name="manual_reuse_cap_aligned",
            target=batch3_target,
            expected_output=[2, 2, 4, 11],
            path=root / "b3_manual_cap_aligned.cbor",
            executor=executor,
            source=verified_source,
            reuse={1: 0, 2: 2, 3: 3},
        )
        b3_auto_reuse = run_target_path(
            name="auto_reuse",
            target=batch3_target,
            expected_output=[2, 2, 4, 11],
            path=root / "b3_auto_reuse.cbor",
            executor=executor,
            source=verified_source,
            auto_reuse=True,
        )

        return {
            "metadata": {
                "experiment": "M9-accounting",
                "issue": "#224",
                "auto_reuse_source_pr": "#227 (feat/m9-bound-reuse)",
                "unit_conversion_policy": "separate-units-only (no cross-unit conversion; see #124)",
                "sha_consistency_status": general_job.SHA_CONSISTENCY_STATUS,
                "observation_point": (
                    "trusted-host coordinator process wrapping in-process exchange(role, raw) -> "
                    "general_job.handle(raw, independent_executor), Journal.add/apply_event/apply_reuse/frame, "
                    "Job.question, baseline.ask/solve/verify, and general_vm.original_reuse_index/reuse_key"
                ),
                "observable_scope": {
                    "included": [
                        "M9 integer-vector/1 Job (literal/double) protocol charged_gas",
                        "SOLVE and VERIFY exchange dispatches and exact CBOR wire/payload bytes",
                        "Python baseline.solve calls and Rust independent_executor subprocess counts",
                        "Journal.add commits, fsync calls (file+dir), cumulative CBOR bytes written, final journal.cbor size",
                        "Journal.apply_event and Journal.apply_reuse live incremental replays and single-pass replay",
                        "apply_reuse linear scan steps over source.events",
                        "Job.question / baseline.ask calls broken down by caller context",
                        "auto_reuse original_reuse_index scan/decode/key counts and per-slot lookup counts",
                        "dependency output/evidence delivery and PUBLISH merge counts/bytes",
                        "Phase 0a source historical run and Phase 0b source_journal loading/re-verification (reported separately)",
                    ],
                    "excluded": [
                        "one-time rustc compilation of independent_executor.rs",
                        "QEMU/multi-VM TCP sockets, ServingBoot BOOT frames, and kernel network stack (dispatch=None)",
                        "out-of-band human/planner effort to author manual reuse={...} mapping",
                        "Python interpreter heap/allocator overhead and OS page-cache/filesystem internals",
                        "cross-unit cost conversion between gas, bytes, calls, fsyncs, and scan steps (#124)",
                    ],
                },
                "executor_source": executor_source,
                "roles": list(ROLES),
                "placement": [list(pair) for pair in assignments(ROLES, len(BASE_TASKS))],
                "source_order": list(SOURCE_ORDER),
                "target_order": list(TARGET_ORDER),
            },
            "phase0a_source_historical": {
                "declaration_id": source_job.declaration_id.hex(),
                "plan_id": source_job.plan_id.hex(),
                "execution_id": source_job.execution_id.hex(),
                "tasks": source_job.tasks,
                "tree": c.decode(source_job.plan)["tree"],
                "dependencies": source_job.dependencies,
                "caps": source_job.caps,
                "budget_gas": source_job.budget,
                "charged_gas": original_journal.charged,
                "status": src_status,
                "final_output": original_journal.final["output"],
                "solve_dispatches": src_meter.solve_dispatches,
                "verify_dispatches": src_meter.verify_dispatches,
                "total_exchange_calls": src_meter.solve_dispatches + src_meter.verify_dispatches,
                "python_solve_calls": src_meter.baseline_solve_calls,
                "rust_verifier_subprocesses": src_meter.rust_verifier_invocations,
                "solve_request_bytes": src_meter.solve_request_bytes,
                "solve_response_bytes": src_meter.solve_response_bytes,
                "verify_request_bytes": src_meter.verify_request_bytes,
                "verify_response_bytes": src_meter.verify_response_bytes,
                "total_wire_bytes": (
                    src_meter.solve_request_bytes
                    + src_meter.solve_response_bytes
                    + src_meter.verify_request_bytes
                    + src_meter.verify_response_bytes
                ),
                "total_journal_events": len(original_journal.events),
                "journal_add_commits": src_meter.journal_add_calls,
                "fsync_file_calls": src_meter.journal_fsync_file_calls,
                "fsync_dir_calls": src_meter.journal_fsync_dir_calls,
                "journal_bytes_written_cumulative": src_meter.journal_bytes_written_total,
                "final_journal_cbor_bytes": source_path.stat().st_size,
                "apply_event_calls_live_total": src_meter.apply_event_total,
                "job_question_calls_live_total": src_meter.job_question_total,
                "baseline_ask_calls_live_total": src_meter.baseline_ask_calls,
                "single_pass_verification_replay": src_single_pass,
                "slot_audit": src_slot_audit,
                "wall_ns_reference": src_meter.wall_ns,
            },
            "phase0b_source_load_and_verify": {
                "function": "general_vm.source_journal(source_job, source.cbor, executor)",
                "included_in_target_path_tables": False,
                "note": (
                    "Verified source is fixed as an initial available object before target run(...). "
                    "Cold-process single-use callers must add Phase 0b once per source load; "
                    "multi-target callers amortize Phase 0b across K target runs."
                ),
                "source_cbor_bytes_read": load_meter.source_cbor_bytes_read,
                "source_events_loaded": load_meter.source_events_loaded,
                "apply_event_calls_replay": load_meter.apply_event_total,
                "job_question_calls_replay": load_meter.job_question_total,
                "baseline_ask_calls_replay": load_meter.baseline_ask_calls,
                "source_accept_events_reverified": len(source_accept_events),
                "python_solve_calls": load_meter.baseline_solve_calls,
                "rust_verifier_subprocesses": load_meter.rust_verifier_invocations,
                "reverified_request_bytes": load_verify_req_bytes,
                "reverified_response_bytes": load_verify_resp_bytes,
                "protocol_charged_gas_increment": 0,
                "wall_ns_reference": load_meter.wall_ns,
            },
            "batches": [
                {
                    "batch_id": "B1_plan_change_same_decl",
                    "description": (
                        "Primary ReuseTests batch: same declaration [lit(2), lit(2), double(0), lit(11)], "
                        "plan tree changed from [[0,1],[2,3]] to [0,1,2,3], caps=[8232,8232,8242,8232], order=(2,0,1,3)"
                    ),
                    "declaration_id": batch1_target.declaration_id.hex(),
                    "declaration_matches_source": batch1_target.declaration_id == source_job.declaration_id,
                    "plan_id": batch1_target.plan_id.hex(),
                    "plan_matches_source": batch1_target.plan_id == source_job.plan_id,
                    "execution_id": batch1_target.execution_id.hex(),
                    "tasks": batch1_target.tasks,
                    "tree": c.decode(batch1_target.plan)["tree"],
                    "caps": batch1_target.caps,
                    "expected_output": [2, 2, 4, 11],
                    "paths": [b1_no_reuse, b1_manual_reuse, b1_auto_reuse],
                },
                {
                    "batch_id": "B2_changed_literal0_partial",
                    "description": (
                        "Input change on slot 0 (literal 2 -> 3) cascading to slot 2 (double(0): 4 -> 6); "
                        "slots 1 and 3 remain reusable; flat tree, order=(2,0,1,3)"
                    ),
                    "declaration_id": batch2_target.declaration_id.hex(),
                    "declaration_matches_source": batch2_target.declaration_id == source_job.declaration_id,
                    "plan_id": batch2_target.plan_id.hex(),
                    "plan_matches_source": batch2_target.plan_id == source_job.plan_id,
                    "execution_id": batch2_target.execution_id.hex(),
                    "tasks": batch2_target.tasks,
                    "tree": c.decode(batch2_target.plan)["tree"],
                    "caps": batch2_target.caps,
                    "expected_output": [3, 2, 6, 11],
                    "paths": [b2_no_reuse, b2_manual_reuse, b2_auto_reuse],
                },
                {
                    "batch_id": "B3_changed_cap0_partial",
                    "description": (
                        "Cap change on slot 0 only (8232 -> 8233); tasks unchanged; "
                        "manual table omits slot 0; auto_reuse looks up all four slots (see per-slot admissions)"
                    ),
                    "declaration_id": batch3_target.declaration_id.hex(),
                    "declaration_matches_source": batch3_target.declaration_id == source_job.declaration_id,
                    "plan_id": batch3_target.plan_id.hex(),
                    "plan_matches_source": batch3_target.plan_id == source_job.plan_id,
                    "execution_id": batch3_target.execution_id.hex(),
                    "tasks": batch3_target.tasks,
                    "tree": c.decode(batch3_target.plan)["tree"],
                    "caps": batch3_target.caps,
                    "expected_output": [2, 2, 4, 11],
                    "paths": [b3_no_reuse, b3_manual_matched_cap, b3_auto_reuse],
                },
            ],
        }


def format_report(data: dict, *, include_timing: bool = False) -> str:
    lines: list[str] = []
    meta = data["metadata"]
    p0a = data["phase0a_source_historical"]
    p0b = data["phase0b_source_load_and_verify"]

    lines.append("=" * 88)
    lines.append("M9 Reuse Accounting Replay (Issue #224; auto_reuse from PR #227)")
    lines.append("=" * 88)
    lines.append(f"SHA consistency status : {meta['sha_consistency_status']}")
    lines.append(f"Unit policy            : {meta['unit_conversion_policy']}")
    lines.append(f"Roles / Placement      : roles={tuple(meta['roles'])}, placement={[tuple(x) for x in meta['placement']]}")
    lines.append(f"Execution orders       : source={tuple(meta['source_order'])}, target={tuple(meta['target_order'])}")
    lines.append(f"Observation point      : {meta['observation_point']}")
    lines.append("")

    lines.append("-" * 88)
    lines.append("Phase 0a: Source Historical Expenditure (published once before target runs)")
    lines.append("-" * 88)
    lines.append(
        f"Source job             : tasks={p0a['tasks']}, tree={p0a['tree']}, caps={p0a['caps']}, budget={p0a['budget_gas']} gas"
    )
    lines.append(f"Source execution_id    : {p0a['execution_id']}")
    lines.append(f"Source status / output : {p0a['status']} / {p0a['final_output']}")
    lines.append(f"Protocol charged_gas   : {p0a['charged_gas']} gas")
    lines.append(
        f"Dispatches / Executions: {p0a['solve_dispatches']} SOLVE (Python) + {p0a['verify_dispatches']} VERIFY "
        f"({p0a['rust_verifier_subprocesses']} Rust subprocesses) = {p0a['total_exchange_calls']} exchange calls"
    )
    lines.append(
        f"Wire CBOR bytes        : SOLVE req={p0a['solve_request_bytes']} B / resp={p0a['solve_response_bytes']} B; "
        f"VERIFY req={p0a['verify_request_bytes']} B / resp={p0a['verify_response_bytes']} B; "
        f"total={p0a['total_wire_bytes']} B"
    )
    lines.append(
        f"Journal & persistence  : {p0a['total_journal_events']} events, {p0a['journal_add_commits']} Journal.add commits "
        f"({p0a['fsync_file_calls']} file fsync + {p0a['fsync_dir_calls']} dir fsync), "
        f"written_cum={p0a['journal_bytes_written_cumulative']} B, final_cbor={p0a['final_journal_cbor_bytes']} B"
    )
    lines.append(
        f"Live replay work       : apply_event={p0a['apply_event_calls_live_total']} calls, "
        f"Job.question={p0a['job_question_calls_live_total']} calls, baseline.ask={p0a['baseline_ask_calls_live_total']} calls"
    )
    lines.append(
        f"Single-pass replay     : apply_event={p0a['single_pass_verification_replay']['apply_event_calls']} calls, "
        f"Job.question={p0a['single_pass_verification_replay']['job_question_calls']} calls"
    )
    if include_timing:
        lines.append(f"Wall-clock reference   : {p0a['wall_ns_reference'] / 1e6:.3f} ms (non-deterministic)")
    lines.append("")

    lines.append("-" * 88)
    lines.append("Phase 0b: Source Record Loading & Re-Verification (source_journal; EXCLUDED from target tables)")
    lines.append("-" * 88)
    lines.append(f"Function               : {p0b['function']}")
    lines.append(
        f"Disk / Replay work     : read={p0b['source_cbor_bytes_read']} B ({p0b['source_events_loaded']} events), "
        f"apply_event={p0b['apply_event_calls_replay']} calls, "
        f"Job.question={p0b['job_question_calls_replay']} calls, baseline.ask={p0b['baseline_ask_calls_replay']} calls"
    )
    lines.append(
        f"Re-verification work   : {p0b['source_accept_events_reverified']} ACCEPT events re-checked -> "
        f"{p0b['rust_verifier_subprocesses']} Rust verifier subprocesses, {p0b['python_solve_calls']} Python solves; "
        f"req={p0b['reverified_request_bytes']} B, resp={p0b['reverified_response_bytes']} B"
    )
    lines.append(f"Protocol charged_gas   : {p0b['protocol_charged_gas_increment']} gas")
    if include_timing:
        lines.append(f"Wall-clock reference   : {p0b['wall_ns_reference'] / 1e6:.3f} ms (non-deterministic)")
    lines.append("")

    for batch in data["batches"]:
        lines.append("=" * 88)
        lines.append(f"Batch {batch['batch_id']}: {batch['description']}")
        lines.append("=" * 88)
        lines.append(
            f"Target spec            : tasks={batch['tasks']}, tree={batch['tree']}, caps={batch['caps']}, "
            f"expected_output={batch['expected_output']}"
        )
        lines.append(
            f"IDs vs source          : decl_same={batch['declaration_matches_source']}, "
            f"plan_same={batch['plan_matches_source']}, execution_id={batch['execution_id'][:16]}..."
        )
        lines.append("")

        for p in batch["paths"]:
            pb = p["protocol_billing"]
            de = p["dispatch_and_execution"]
            aj = p["admission_and_journal"]
            cd = p["candidate_discovery_and_lookup"]
            dm = p["delivery_and_merge"]
            sp = aj["single_pass_verification_replay"]

            lines.append(f"  [Path: {p['path_name']}] status={p['status']} output={p['final_output']}")
            lines.append(
                f"    1) Protocol billing  : charged_gas={pb['charged_gas']} gas "
                f"(budget={pb['budget_gas']} gas, reserved_final={pb['reserved_final_gas']} gas, "
                f"attempts={pb['attempts_recorded']})"
            )
            lines.append(
                f"    2) Actual dispatch   : solve={de['solve_dispatches']} (Python={de['python_solve_calls']}), "
                f"verify={de['verify_dispatches']} (Rust_subproc={de['rust_verifier_subprocesses']}), "
                f"wire_total={de['total_wire_bytes']} B "
                f"(SOLVE {de['solve_request_bytes']}+{de['solve_response_bytes']} B; "
                f"VERIFY {de['verify_request_bytes']}+{de['verify_response_bytes']} B)"
            )
            lines.append(
                f"    3) Actual admission  : ACCEPT={aj['accept_events']}, REUSE={aj['reuse_events']}, "
                f"reuse_map={aj['reuse_mapping']}, events={aj['total_journal_events']}, "
                f"Journal.add={aj['journal_add_commits']} (fsync={aj['fsync_file_calls']} file+{aj['fsync_dir_calls']} dir)"
            )
            lines.append(
                f"       Journal storage   : written_cum={aj['journal_bytes_written_cumulative']} B, "
                f"final_cbor={aj['final_journal_cbor_bytes']} B"
            )
            lines.append(
                f"       Live replay work  : apply_event={aj['apply_event_calls_live_total']} calls, "
                f"apply_reuse={aj['apply_reuse_calls_live_replay']} calls "
                f"(source.events_scan={aj['apply_reuse_source_scan_steps_live_replay']} steps, "
                f"req_decoded={aj['apply_reuse_request_cbor_bytes_decoded_live']} B), "
                f"Job.question={aj['job_question_calls_live_total']} calls "
                f"(ctx={aj['job_question_by_context_live']}), baseline.ask={aj['baseline_ask_calls_live_total']} calls, "
                f"Job.reuse_frame={aj['reuse_frame_calls_live_total']} calls"
            )
            lines.append(
                f"       Single-pass check : apply_event={sp['apply_event_calls']} calls, "
                f"apply_reuse={sp['apply_reuse_calls']} calls "
                f"(source.events_scan={sp['apply_reuse_source_scan_steps']} steps, "
                f"req_decoded={sp['apply_reuse_request_cbor_bytes_decoded']} B), "
                f"Job.question={sp['job_question_calls']} calls, Job.reuse_frame={sp['reuse_frame_calls']} calls"
            )
            lines.append(
                f"    4) Candidate lookup  : index_builds={cd['index_build_calls']} "
                f"(source_events_scanned={cd['index_source_events_scanned']}, "
                f"accepts_indexed={cd['index_accept_events_indexed']}, "
                f"unique_keys={cd['index_unique_keys']}, dup_skipped={cd['index_duplicate_keys_skipped']}, "
                f"req_decoded={cd['index_request_cbor_bytes_decoded']} B, "
                f"key_payload={cd['index_key_payload_bytes']} B); "
                f"reuse_key_calls=(index:{cd['reuse_key_calls_index']}, lookup:{cd['reuse_key_calls_lookup']}), "
                f"q_cbor_decoded=(index:{cd['reuse_key_question_cbor_bytes_index']} B, "
                f"lookup:{cd['reuse_key_question_cbor_bytes_lookup']} B), "
                f"limits_cbor_encoded=(index:{cd['reuse_key_limits_cbor_bytes_index']} B, "
                f"lookup:{cd['reuse_key_limits_cbor_bytes_lookup']} B); "
                f"probes={cd['lookup_probes']} (hits={cd['lookup_hits']}, misses={cd['lookup_misses']}), "
                f"manual_table_entries={cd['manual_table_entries']}"
            )
            lines.append(
                f"    5) Delivery & merge  : dep_edges={dm['dependency_edges']} "
                f"(data={dm['dependency_output_bytes']} B, evidence={dm['dependency_evidence_bytes']} B, "
                f"channel={dm['dependency_delivery_channel']}, slot2_dep_wire={dm['dependency_wire_bytes_on_slot2']} B); "
                f"merge_leaves={dm['merge_leaf_count']} ({dm['merge_input_bytes']} B), "
                f"final_evidence={dm['final_evidence_count']} ({dm['final_evidence_bytes']} B)"
            )
            slot_summary = ", ".join(
                f"step{r['exec_step']}:s{r['slot']}({r['operation']})->{r['admission']}"
                + (f"[src={r['source_slot']},scan={r['source_scan_steps_single_pass']}]" if r["admission"] == "REUSE" else f"[gas={r['charged_gas']},wire={r['wire_bytes']}B]")
                for r in p["slot_audit"]
            )
            lines.append(f"    6) Per-slot trace    : {slot_summary}")
            if include_timing:
                lines.append(f"    7) Wall-clock ref    : {p['wall_ns_reference'] / 1e6:.3f} ms (non-deterministic)")
            lines.append("")

        # Scope rollup for each path in this batch (explicitly showing Scope 1 vs Scope 2 vs Scope 3)
        lines.append(f"  [Scope Rollup for {batch['batch_id']} — Separate Units Only, No Conversion (#124)]")
        lines.append("  Scope 1 = target run(...) only (verified_source fixed as initial object; excludes Phase 0a & 0b)")
        lines.append("  Scope 2 = target run(...) + 1x cold Phase 0b source_journal (for reuse paths; excludes Phase 0a)")
        lines.append("  Scope 3 = Phase 0a source run + 1x Phase 0b (if reuse) + target run(...)")
        for p in batch["paths"]:
            uses_source = p["path_name"] != "no_reuse"
            pb = p["protocol_billing"]
            de = p["dispatch_and_execution"]
            aj = p["admission_and_journal"]
            s1_gas = pb["charged_gas"]
            s1_solve = de["python_solve_calls"]
            s1_rust = de["rust_verifier_subprocesses"]
            s1_wire = de["total_wire_bytes"]
            s1_commits = aj["journal_add_commits"]

            s2_gas = s1_gas + (p0b["protocol_charged_gas_increment"] if uses_source else 0)
            s2_solve = s1_solve + (p0b["python_solve_calls"] if uses_source else 0)
            s2_rust = s1_rust + (p0b["rust_verifier_subprocesses"] if uses_source else 0)
            s2_read = p0b["source_cbor_bytes_read"] if uses_source else 0

            s3_gas = p0a["charged_gas"] + s2_gas
            s3_solve = p0a["python_solve_calls"] + s2_solve
            s3_rust = p0a["rust_verifier_subprocesses"] + s2_rust
            s3_wire = p0a["total_wire_bytes"] + s1_wire
            s3_commits = p0a["journal_add_commits"] + s1_commits

            lines.append(
                f"    {p['path_name']:<26} | "
                f"S1: gas={s1_gas:5d}, solve={s1_solve}, rust_v={s1_rust}, wire={s1_wire:5d}B, commits={s1_commits:2d} | "
                f"S2(+load): gas={s2_gas:5d}, solve={s2_solve}, rust_v={s2_rust}, src_read={s2_read:4d}B | "
                f"S3(+hist+load): gas={s3_gas:5d}, solve={s3_solve}, rust_v={s3_rust}, wire={s3_wire:5d}B, commits={s3_commits:2d}"
            )
        lines.append("")

    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit deterministic JSON (wall_ns_reference omitted unless --timing is passed)",
    )
    parser.add_argument(
        "--timing",
        action="store_true",
        help="Include non-deterministic wall-clock millisecond references",
    )
    parser.add_argument(
        "--executor",
        type=Path,
        default=None,
        help="Optional pre-built independent_executor binary path",
    )
    args = parser.parse_args(argv)

    data = run_experiment(executor_path=args.executor)
    if args.json:
        if not args.timing:
            data["phase0a_source_historical"].pop("wall_ns_reference", None)
            data["phase0b_source_load_and_verify"].pop("wall_ns_reference", None)
            for batch in data["batches"]:
                for p in batch["paths"]:
                    p.pop("wall_ns_reference", None)
        print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        sys.stdout.write(format_report(data, include_timing=args.timing))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
