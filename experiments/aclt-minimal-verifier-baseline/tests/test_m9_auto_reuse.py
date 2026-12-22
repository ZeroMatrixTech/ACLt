# SPDX-License-Identifier: Apache-2.0
"""Regression tests for M9 automatic reuse hits, dispatch fallbacks, and compatibility paths."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

TESTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS_DIR))
sys.path.insert(0, str(TESTS_DIR.parent))

from baseline import PROBE, QuestionRejected
from general_job import Job, Journal, c, digest, handle
from general_vm import DEFAULT_BUDGET, fixture, reuse_key, run, source_journal
from test_baseline import build_executor

ROLES = ("A", "B", "C")
BASE_TASKS = [{"literal": 2}, {"literal": 2}, {"double": 0}, {"literal": 11}]


def build_job(job, *, nonce, tasks=None, caps=None, budget=None):
    declaration, plan = c.decode(job.declaration), c.decode(job.plan)
    if tasks is not None:
        declaration["tasks"] = tasks
        plan["dependencies"] = {
            slot: task["double"]
            for slot, task in enumerate(tasks)
            if "double" in task
        }
    if caps is not None:
        plan["caps"] = caps
    declaration, plan = c.encode(declaration), c.encode(plan)
    execution = c.encode(
        dict(
            declaration_id=digest("Declaration", declaration),
            plan_id=digest("Plan", plan),
            nonce=nonce,
            budget=job.budget if budget is None else budget,
        )
    )
    return Job(declaration, plan, execution, job.artifacts)


def event_slots(journal, kind):
    return {event["slot"] for event in journal.events if event["kind"] == kind}


def reuse_events_by_slot(journal):
    return {event["slot"]: event for event in journal.events if event["kind"] == "REUSE"}


class AutoReuseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        executor_dir = TemporaryDirectory()
        cls.addClassCleanup(executor_dir.cleanup)
        cls.executor = Path(executor_dir.name) / "executor"
        build_executor(PROBE / "src/independent_executor.rs", cls.executor)

        source_dir = TemporaryDirectory()
        cls.addClassCleanup(source_dir.cleanup)
        cls.source_root = Path(source_dir.name)
        cls.base_job = fixture(bytes(32), DEFAULT_BUDGET)
        cls.old = build_job(cls.base_job, nonce=b"a" * 32, tasks=BASE_TASKS)
        original, status = run(
            cls.old,
            ROLES,
            cls.source_root / "source.cbor",
            lambda role, raw: handle(raw, cls.executor),
            order=(0, 1, 2, 3),
        )
        assert status == "PUBLISHED"
        cls.source = source_journal(cls.old, original.path, cls.executor)

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.target = build_job(
            fixture(bytes(32), DEFAULT_BUDGET, flat=True),
            nonce=b"b" * 32,
            tasks=BASE_TASKS,
        )

    def recording_exchange(self):
        dispatched = []

        def exchange(role, raw):
            request = c.decode(raw)
            dispatched.append((request["slot"], request["action"], role))
            return handle(raw, self.executor)

        return exchange, dispatched

    def assert_valid_reuses(self, target, source, allowed_sources):
        by_slot = reuse_events_by_slot(target)
        self.assertEqual(set(by_slot), set(allowed_sources))
        for slot, valid_source_slots in allowed_sources.items():
            event = by_slot[slot]
            source_slot = event["source_slot"]
            self.assertIn(source_slot, valid_source_slots)
            self.assertEqual(event["source_execution"], source.job.execution_id)
            self.assertEqual(
                event["source_evidence"],
                source.accepted[source_slot]["evidence"],
            )
            self.assertEqual(
                target.accepted[slot]["output"],
                source.accepted[source_slot]["output"],
            )
            self.assertNotEqual(
                target.accepted[slot]["evidence"],
                source.accepted[source_slot]["evidence"],
            )

    def assert_dispatched_slots(self, dispatched, expected_slots):
        expected_calls = {
            (slot, action)
            for slot in expected_slots
            for action in ("SOLVE", "VERIFY")
        }
        self.assertEqual({(slot, action) for slot, action, _ in dispatched}, expected_calls)

    def assert_replays(self, job, target, *, source=None):
        replayed = Journal(job, target.path, target.events, source=source)
        self.assertEqual(replayed.final, target.final)
        self.assertEqual(replayed.charged, target.charged)

    def test_auto_reuse_plan_change_with_equivalent_literal_sources(self):
        target, status = run(
            self.target,
            ROLES,
            self.root / "auto-plan-change.cbor",
            lambda *_: self.fail("reused slot dispatched work"),
            order=(2, 0, 1, 3),
            source=self.source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(self.target.declaration_id, self.old.declaration_id)
        self.assertNotEqual(self.target.plan_id, self.old.plan_id)
        self.assertEqual(target.final["output"], [2, 2, 4, 11])
        self.assertEqual(target.charged, 0)
        self.assertEqual(target.final["charged_gas"], 0)
        self.assertFalse(target.attempts)
        self.assertEqual(event_slots(target, "ACCEPT"), set())
        self.assert_valid_reuses(
            target,
            self.source,
            {0: {0, 1}, 1: {0, 1}, 2: {2}, 3: {3}},
        )
        self.assert_replays(self.target, target, source=self.source)

    def test_auto_reuse_equivalent_sources_remain_valid_across_source_accept_order(self):
        reordered_old = build_job(self.base_job, nonce=b"r" * 32, tasks=BASE_TASKS)
        original, status = run(
            reordered_old,
            ROLES,
            self.root / "reordered-source.cbor",
            lambda role, raw: handle(raw, self.executor),
            order=(1, 0, 2, 3),
        )
        self.assertEqual(status, "PUBLISHED")
        reordered_source = source_journal(reordered_old, original.path, self.executor)

        target, status = run(
            self.target,
            ROLES,
            self.root / "auto-reordered-source.cbor",
            lambda *_: self.fail("reused slot dispatched work"),
            order=(2, 0, 1, 3),
            source=reordered_source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(target.final["output"], [2, 2, 4, 11])
        self.assertEqual(target.charged, 0)
        self.assertFalse(target.attempts)
        self.assert_valid_reuses(
            target,
            reordered_source,
            {0: {0, 1}, 1: {0, 1}, 2: {2}, 3: {3}},
        )
        self.assert_replays(self.target, target, source=reordered_source)

    def test_auto_reuse_dispatches_changed_literal_and_rebound_double(self):
        changed_tasks = [{"literal": 3}, {"literal": 2}, {"double": 0}, {"literal": 11}]
        changed = build_job(self.target, nonce=b"c" * 32, tasks=changed_tasks)
        exchange, dispatched = self.recording_exchange()

        target, status = run(
            changed,
            ROLES,
            self.root / "changed-upstream.cbor",
            exchange,
            order=(2, 0, 1, 3),
            source=self.source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(target.final["output"], [3, 2, 6, 11])
        self.assert_dispatched_slots(dispatched, {0, 2})
        self.assertEqual(event_slots(target, "ACCEPT"), {0, 2})
        self.assertEqual({slot for slot, _ in target.attempts}, {0, 2})
        self.assert_valid_reuses(target, self.source, {1: {0, 1}, 3: {3}})
        expected_gas = sum(
            attempt["outcome"]["gas_used"] for attempt in target.attempts.values()
        )
        self.assertGreater(target.charged, 0)
        self.assertEqual(target.charged, expected_gas)
        self.assertEqual(target.final["charged_gas"], expected_gas)
        self.assert_replays(changed, target, source=self.source)

    def test_auto_reuse_rebinds_double_dependency_across_distinct_and_equivalent_inputs(self):
        distinct_tasks = [{"literal": 2}, {"literal": 2}, {"double": 3}, {"literal": 11}]
        distinct_job = build_job(self.target, nonce=b"d" * 32, tasks=distinct_tasks)
        exchange, dispatched = self.recording_exchange()

        distinct_target, status = run(
            distinct_job,
            ROLES,
            self.root / "double-rebound-distinct.cbor",
            exchange,
            order=(2, 0, 1, 3),
            source=self.source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(distinct_target.final["output"], [2, 2, 22, 11])
        self.assert_dispatched_slots(dispatched, {2})
        self.assertEqual(event_slots(distinct_target, "ACCEPT"), {2})
        self.assert_valid_reuses(
            distinct_target,
            self.source,
            {0: {0, 1}, 1: {0, 1}, 3: {3}},
        )
        self.assertEqual(
            distinct_target.charged,
            distinct_target.attempts[(2, 1)]["outcome"]["gas_used"],
        )
        self.assert_replays(distinct_job, distinct_target, source=self.source)

        equivalent_tasks = [{"literal": 2}, {"literal": 2}, {"double": 1}, {"literal": 11}]
        equivalent_job = build_job(self.target, nonce=b"e" * 32, tasks=equivalent_tasks)

        equivalent_target, status = run(
            equivalent_job,
            ROLES,
            self.root / "double-rebound-equivalent.cbor",
            lambda *_: self.fail("rebound double with equivalent input dispatched work"),
            order=(2, 0, 1, 3),
            source=self.source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(equivalent_target.final["output"], [2, 2, 4, 11])
        self.assertEqual(equivalent_target.charged, 0)
        self.assertFalse(equivalent_target.attempts)
        self.assert_valid_reuses(
            equivalent_target,
            self.source,
            {0: {0, 1}, 1: {0, 1}, 2: {2}, 3: {3}},
        )
        self.assert_replays(equivalent_job, equivalent_target, source=self.source)

    def test_reuse_with_zero_solve_budget_and_different_caps(self):
        manual = {0: 1, 1: 0, 2: 2, 3: 3}
        for cap in (0, 1, 100, 8231, 8232, 8233):
            job = build_job(self.target, nonce=b"f" * 32, budget=0, caps=[cap, 8232, cap, 8232])
            for mode in (dict(auto_reuse=True), dict(reuse=manual)):
                with self.subTest(cap=cap, mode=mode):
                    target, status = run(
                        job, ROLES, self.root / "reused.cbor",
                        lambda *_: self.fail("unexpected dispatch"),
                        order=(2, 0, 1, 3), source=self.source, **mode,
                    )
                    self.assertEqual(status, "PUBLISHED")
                    self.assertEqual(event_slots(target, "REUSE"), set(manual))
                    self.assertFalse(target.attempts)
                    replay = Journal(job, target.path, c.decode(target.path.read_bytes()), source=self.source)
                    self.assertEqual(replay.final["output"], [2, 2, 4, 11])
                    self.assertEqual((replay.final["charged_gas"], replay.reserved), (0, 0))
        self.assertEqual(self.source.charged, 32938)

    def test_cap_below_source_usage_still_traps_without_reuse(self):
        job = build_job(self.target, nonce=b"t" * 32, caps=[8231, *self.target.caps[1:]])
        path = self.root / "fresh.cbor"
        exchange, dispatched = self.recording_exchange()
        with self.assertRaisesRegex(ValueError, "task did not return a composable value"):
            run(job, ROLES, path, exchange, order=(0, 1, 2, 3))
        self.assert_dispatched_slots(dispatched, {0})
        replay = Journal(job, path, c.decode(path.read_bytes()))
        self.assertEqual(replay.attempts[0, 1]["outcome"]["outcome"], "TRAP_GAS_EXHAUSTED")
        self.assertFalse(replay.accepted)
        self.assertIsNone(replay.final)

    def test_gas_exemption_does_not_change_other_limits_or_enable_solving(self):
        job = build_job(self.target, nonce=b"l" * 32, caps=[100, *self.target.caps[1:]])
        frame = job.reuse_frame(0, {})
        question = c.decode(frame["question"])
        self.assertEqual(question["limits"]["gas_limit"], 100)
        with self.assertRaisesRegex(QuestionRejected, "RIR_REJECT_LIMITS"):
            job.question(0, {})
        key = reuse_key("literal", frame)
        for field in ("output_limit", "call_depth_limit", "memory_pages_limit"):
            changed = c.decode(frame["question"])
            changed["limits"][field] += 1
            self.assertNotEqual(key, reuse_key("literal", dict(frame, question=c.encode(changed))))
        with self.assertRaisesRegex(ValueError, "output violates task family"):
            run(job, ROLES, self.root / "wrong.cbor", lambda *_: self.fail("unexpected dispatch"),
                order=(0, 1, 2, 3), source=self.source, reuse={0: 3})

    def test_partial_reuse_funds_only_the_missing_solve(self):
        tasks = [*BASE_TASKS[:3], {"literal": 12}]
        for budget, expected in ((8231, "BUDGET_BLOCKED"), (8232, "PUBLISHED")):
            job = build_job(self.target, nonce=b"p" * 32, tasks=tasks, budget=budget)
            for mode in (dict(auto_reuse=True), dict(reuse={0: 0, 1: 1, 2: 2})):
                with self.subTest(budget=budget, mode=mode):
                    exchange, dispatched = self.recording_exchange()
                    journal, status = run(job, ROLES, self.root / "partial.cbor", exchange,
                                          order=(0, 1, 2, 3), source=self.source, **mode)
                    self.assertEqual(status, expected)
                    self.assertEqual(event_slots(journal, "REUSE"), {0, 1, 2})
                    self.assertEqual(journal.reserved, 0)
                    if status == "PUBLISHED":
                        self.assert_dispatched_slots(dispatched, {3})
                        self.assertEqual(journal.final["output"], [2, 2, 4, 12])
                        self.assertEqual(journal.charged, 8232)
                    else:
                        self.assertFalse(dispatched)
                        self.assertFalse(journal.attempts)
                        self.assertIsNone(journal.final)
                        self.assertEqual(journal.charged, 0)
                    self.assert_replays(job, journal, source=self.source)

    def test_unfunded_miss_never_opens_a_worker(self):
        for cap, budget in ((100, DEFAULT_BUDGET), (8232, 0)):
            job = build_job(self.target, nonce=b"u" * 32, tasks=[{"literal": 3}, *BASE_TASKS[1:]],
                            caps=[cap, *self.target.caps[1:]], budget=budget)
            for mode in ({}, dict(auto_reuse=True, source=self.source)):
                with self.subTest(cap=cap, budget=budget, auto=bool(mode)):
                    journal, status = run(job, ROLES, self.root / "miss.cbor", dispatch=object(),
                                          order=(0, 1, 2, 3), **mode)
                    self.assertEqual(status, "BUDGET_BLOCKED")
                    self.assertEqual([e["kind"] for e in journal.events], ["START"])
                    self.assertIsNone(journal.final)

    def test_auto_reuse_ignores_reused_only_source_slots_and_same_execution(self):
        changed_tasks = [{"literal": 3}, {"literal": 2}, {"double": 0}, {"literal": 11}]
        partial_job = build_job(self.target, nonce=b"g" * 32, tasks=changed_tasks)
        partial_exchange, _ = self.recording_exchange()
        partial_source, status = run(
            partial_job,
            ROLES,
            self.root / "partial-source.cbor",
            partial_exchange,
            order=(0, 1, 2, 3),
            source=self.source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(event_slots(partial_source, "ACCEPT"), {0, 2})
        self.assertEqual(event_slots(partial_source, "REUSE"), {1, 3})

        downstream_job = build_job(self.target, nonce=b"h" * 32, tasks=changed_tasks)
        downstream_exchange, downstream_dispatched = self.recording_exchange()
        downstream, status = run(
            downstream_job,
            ROLES,
            self.root / "from-partial-source.cbor",
            downstream_exchange,
            order=(2, 0, 1, 3),
            source=partial_source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(downstream.final["output"], [3, 2, 6, 11])
        self.assert_dispatched_slots(downstream_dispatched, {1, 3})
        self.assertEqual(event_slots(downstream, "ACCEPT"), {1, 3})
        self.assert_valid_reuses(downstream, partial_source, {0: {0}, 2: {2}})
        self.assert_replays(downstream_job, downstream, source=partial_source)

        same_exchange, same_dispatched = self.recording_exchange()
        same_target, status = run(
            self.old,
            ROLES,
            self.root / "same-execution.cbor",
            same_exchange,
            order=(0, 1, 2, 3),
            source=self.source,
            auto_reuse=True,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(same_target.final["output"], [2, 2, 4, 11])
        self.assert_dispatched_slots(same_dispatched, {0, 1, 2, 3})
        self.assertEqual(event_slots(same_target, "ACCEPT"), {0, 1, 2, 3})
        self.assertEqual(event_slots(same_target, "REUSE"), set())
        self.assert_replays(self.old, same_target, source=self.source)

    def test_default_entry_dispatches_all_slots_with_or_without_source(self):
        for name, extra in (
            ("default-no-source.cbor", {}),
            ("default-with-source.cbor", {"source": self.source}),
        ):
            with self.subTest(case=name):
                exchange, dispatched = self.recording_exchange()
                target, status = run(
                    self.target,
                    ROLES,
                    self.root / name,
                    exchange,
                    order=(2, 0, 1, 3),
                    **extra,
                )
                self.assertEqual(status, "PUBLISHED")
                self.assertEqual(target.final["output"], [2, 2, 4, 11])
                self.assert_dispatched_slots(dispatched, {0, 1, 2, 3})
                self.assertEqual(event_slots(target, "ACCEPT"), {0, 1, 2, 3})
                self.assertEqual(event_slots(target, "REUSE"), set())
                self.assertGreater(target.charged, 0)
                self.assert_replays(self.target, target, source=extra.get("source"))

    def test_manual_reuse_table_full_and_partial_paths_remain_compatible(self):
        full_map = {0: 1, 1: 0, 2: 2, 3: 3}
        full_target, status = run(
            self.target,
            ROLES,
            self.root / "manual-full.cbor",
            lambda *_: self.fail("manual full reuse dispatched work"),
            order=(2, 0, 1, 3),
            source=self.source,
            reuse=full_map,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(full_target.final["output"], [2, 2, 4, 11])
        self.assertEqual(full_target.charged, 0)
        self.assertFalse(full_target.attempts)
        self.assertEqual(
            {slot: event["source_slot"] for slot, event in reuse_events_by_slot(full_target).items()},
            full_map,
        )
        self.assert_replays(self.target, full_target, source=self.source)

        changed_tasks = [{"literal": 3}, {"literal": 2}, {"double": 0}, {"literal": 11}]
        changed = build_job(self.target, nonce=b"m" * 32, tasks=changed_tasks)
        partial_map = {1: 0, 3: 3}
        exchange, dispatched = self.recording_exchange()
        partial_target, status = run(
            changed,
            ROLES,
            self.root / "manual-partial.cbor",
            exchange,
            order=(2, 0, 1, 3),
            source=self.source,
            reuse=partial_map,
        )
        self.assertEqual(status, "PUBLISHED")
        self.assertEqual(partial_target.final["output"], [3, 2, 6, 11])
        self.assert_dispatched_slots(dispatched, {0, 2})
        self.assertEqual(event_slots(partial_target, "ACCEPT"), {0, 2})
        self.assertEqual(
            {slot: event["source_slot"] for slot, event in reuse_events_by_slot(partial_target).items()},
            partial_map,
        )
        self.assert_replays(changed, partial_target, source=self.source)

    def test_auto_reuse_rejects_conflicting_or_incomplete_inputs(self):
        with self.assertRaisesRegex(c.CodecError, "choose automatic or explicit reuse"):
            run(
                self.target,
                ROLES,
                self.root / "conflict.cbor",
                lambda *_: self.fail("should reject before dispatch"),
                order=(0, 1, 2, 3),
                source=self.source,
                reuse={0: 0},
                auto_reuse=True,
            )

        with self.assertRaisesRegex(c.CodecError, "automatic reuse needs a published M9 source"):
            run(
                self.target,
                ROLES,
                self.root / "missing-source.cbor",
                lambda *_: self.fail("should reject before dispatch"),
                order=(0, 1, 2, 3),
                auto_reuse=True,
            )

        unpublished, status = run(
            self.old,
            ROLES,
            self.root / "unpublished-source.cbor",
            lambda role, raw: handle(raw, self.executor),
            order=(0, 1, 2, 3),
            checkpoint=1,
        )
        self.assertEqual(status, "CHECKPOINT")
        self.assertIsNone(unpublished.final)

        with self.assertRaisesRegex(c.CodecError, "automatic reuse needs a published M9 source"):
            run(
                self.target,
                ROLES,
                self.root / "from-unpublished.cbor",
                lambda *_: self.fail("should reject before dispatch"),
                order=(0, 1, 2, 3),
                source=unpublished,
                auto_reuse=True,
            )


if __name__ == "__main__":
    unittest.main()
