# SPDX-License-Identifier: Apache-2.0
"""TG-9 (#214): observed differences for the four-slot M9 fixture only."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from baseline import PROBE
from general_job import INT
import general_vm as vm
from loopback_workers import ROLES, WORKERS, loopback_workers
from test_baseline import build_executor


def journal_columns(journal):
    """Only these coordinator columns are compared across distinct executions."""
    return [(e["kind"], e.get("slot"), e.get("attempt"), e.get("worker"), e.get("verifier"))
            for e in journal.events]


class DeploymentObservations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.executor = cls.root / "executor"
        build_executor(PROBE / "src/independent_executor.rs", cls.executor)
        cls.normal = vm.fixture(bytes(32), vm.DEFAULT_BUDGET)
        cls.reference = vm.standalone_probe(cls.normal, vm.DEFAULT_BUDGET)

    def test_whole_program_uses_its_own_limits(self):
        self.assertEqual((self.reference["outcome"], self.reference["gas_used"]), ("OK", 8253))
        self.assertEqual([v for v, in INT.iter_unpack(self.reference["output"])], [2, 3, 4, 11])
        self.assertEqual(vm.standalone_probe(self.normal, max(vm.CAPS))["outcome"], "TRAP_GAS_EXHAUSTED")

    def worker_calls(self, roots, journal, fault):
        """Measure completed calls separately from the coordinator's charges."""
        executions = [row for role in WORKERS
                      for row in vm.read_lines(roots[role] / "executions.jsonl")]

        def calls(event):
            return sorted((r["action"], r["slot"], r["attempt"])
                          for r in executions if r["event"] == event)

        done = calls("execute-end")
        self.assertEqual(calls("execute-begin"), done)
        expected = [(action, slot, attempt)
                    for (slot, attempt), row in journal.attempts.items() if row["state"] == "ACCEPTED"
                    for action in ("SOLVE", "VERIFY")]
        if fault == "no_reply":
            expected.append(("SOLVE", 1, 1))
        self.assertEqual(done, sorted(expected))
        return {action: sum(row[0] == action for row in done) for action in ("SOLVE", "VERIFY")}

    def observe(self, budget, fault, order):
        base = self.root / str(budget) / (fault or "clean") / "".join(map(str, order))
        job = vm.fixture(os.urandom(32), budget)
        self.assertEqual(job.declaration, self.normal.declaration)
        self.assertEqual(job.artifacts, self.normal.artifacts)
        self.assertEqual(job.caps, self.normal.caps)
        inject = f"{fault}:1:first" if fault else ""
        with loopback_workers(base, self.executor, injection=inject) as (roots, dispatch):
            _, status = vm.run(job, ROLES, roots["A"] / "journal.cbor", order=order,
                               dispatch=dispatch, placement=vm.coordinator_only(WORKERS, len(order)),
                               retry_worker=vm.retry_after(WORKERS))
        journal = vm.replay(job, roots, self.executor, suppressed_reply=fault == "no_reply")
        self.assertEqual(journal.reserved, 0)
        self.assertLessEqual(journal.charged, budget)
        if fault:
            first = journal.attempts[1, 1]
            self.assertEqual(first["state"], "NO_REPLY")
            self.assertNotIn("outcome", first)
        calls = self.worker_calls(roots, journal, fault)
        if __name__ == "__main__":
            print(json.dumps(dict(budget=budget, fault=fault or "none", order=order, status=status,
                                  accepted=list(journal.accepted), charged=journal.charged, calls=calls,
                                  committed_output=journal.final and journal.final["output"])))
        return status, journal

    def test_loss_before_and_after_solve(self):
        order = (1, 0, 2, 3)
        for budget in (vm.DEFAULT_BUDGET, vm.DEFAULT_BUDGET - 1):
            histories = {}
            for fault in ("", "tcp_disconnect", "no_reply"):
                with self.subTest(budget=budget, fault=fault or "none"):
                    status, journal = self.observe(budget, fault, order)
                    histories[fault] = journal_columns(journal)
                    if fault and budget < vm.DEFAULT_BUDGET:
                        self.assertEqual(status, "BUDGET_BLOCKED")
                        self.assertIsNone(journal.final)
                        self.assertEqual(journal.charged, vm.CAPS[1])
                        self.assertEqual(list(journal.attempts), [(1, 1)])
                        self.assertFalse(journal.accepted)
                    else:
                        self.assertEqual(status, "PUBLISHED")
                        output = b"".join(INT.pack(i) for i in journal.final["output"])
                        self.assertEqual(output, self.reference["output"])
                        self.assertEqual(tuple(journal.accepted), order)
                        self.assertEqual(journal.charged, vm.DEFAULT_BUDGET if fault else sum(vm.CAPS))
                        self.assertEqual(sum(e["kind"] == "PUBLISH" for e in journal.events), 1)
            if len(histories) == 3:
                self.assertEqual(histories["tcp_disconnect"], histories["no_reply"])
                self.assertNotEqual(histories[""], histories["no_reply"])

    def test_same_blocked_status_can_preserve_a_different_prefix(self):
        status, journal = self.observe(vm.DEFAULT_BUDGET - 1, "no_reply", (0, 2, 3, 1))
        self.assertEqual(status, "BUDGET_BLOCKED")
        self.assertIsNone(journal.final)
        self.assertEqual(list(journal.accepted), [0, 2, 3])
        self.assertEqual(journal.charged, sum(vm.CAPS))
        self.assertNotIn((1, 2), journal.attempts)


if __name__ == "__main__":
    unittest.main()
