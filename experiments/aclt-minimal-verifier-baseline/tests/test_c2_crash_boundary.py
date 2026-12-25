# SPDX-License-Identifier: Apache-2.0
"""C2: a coordinator killed at a persistence boundary restarts into an exact stop.

The coordinator is a real process killed with SIGKILL and the workers are real serving
processes on loopback, driven through the same dispatch and supervision code as the guest.
"""
from functools import partial
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from baseline import PROBE, ROOT
import crash_boundary
import general_vm
from general_job import Journal, c
import guest_multivm
from test_baseline import build_executor

ROLES = ("A", "B", "C", "D")
WORKERS = ROLES[1:]
ORDER = (1, 0, 2, 3)
CAPS = general_vm.CAPS
ARCHIVE = ROOT / "docs/testing/public-evidence/C2-COORDINATOR-CRASH-public-evidence.tar.gz"


def free_ports(count):
    listeners = [socket.create_server(("127.0.0.1", 0)) for _ in range(count)]
    try:
        return [listener.getsockname()[1] for listener in listeners]
    finally:
        for listener in listeners:
            listener.close()


def play(base, executor, boundary):
    """Crash one coordinator at the boundary and return the job and evidence roots."""
    roots = {role: base / role for role in ROLES}
    for root in roots.values():
        root.mkdir(parents=True)
    ports = dict(zip(WORKERS, free_ports(len(WORKERS))))
    environment = dict(os.environ, PYTHONPATH=str(PROBE.parents[1]))
    workers = [subprocess.Popen(
        [sys.executable, "-B", "-c",
         "import sys; from pathlib import Path; from general_vm import serve; "
         "serve(sys.argv[1], int(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), "
         "drop_first_b=False, address='127.0.0.1', peer='127.0.0.1')",
         role, str(ports[role]), str(executor), str(roots[role])],
        cwd=Path(general_vm.__file__).parent, env=environment) for role in WORKERS]

    def connect(owner):
        deadline = time.monotonic() + 30
        while True:
            try:
                connection = socket.create_connection(("127.0.0.1", ports[owner]), timeout=5)
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
            else:
                connection.settimeout(30)
                return connection

    job = general_vm.fixture(bytes(32), general_vm.DEFAULT_BUDGET)
    output = roots["A"]
    dispatch = guest_multivm.C1Dispatch(connect, output, "A")
    point = crash_boundary.CrashPoint(boundary, output)

    def coordinate():
        general_vm.run(job, ROLES, output / "journal.cbor", order=ORDER, dispatch=dispatch,
                       placement=general_vm.coordinator_only(WORKERS, len(job.tasks)),
                       retry_worker=general_vm.retry_after(WORKERS),
                       journal_factory=partial(crash_boundary.CrashJournal, crash=point))

    try:
        crash = crash_boundary.supervise(job, output, coordinate)
        for role in WORKERS:
            dispatch.stop(role)
        codes = [worker.wait(30) for worker in workers]
    finally:
        for worker in workers:
            if worker.poll() is None:
                worker.kill()
                worker.wait()
    if codes != [0, 0, 0]:
        raise RuntimeError(f"workers failed: {codes}")
    (output / "guest.json").write_text(json.dumps(
        dict(general_status=crash_boundary.SAFE_STOP, c2_crash=crash)), encoding="utf-8")
    return job, roots


class CrashBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.work = Path(work.name)
        cls.executor = cls.work / "executor"
        build_executor(PROBE / "src/independent_executor.rs", cls.executor)
        cls.runs = {boundary: play(cls.work / boundary, cls.executor, boundary)
                    for boundary in crash_boundary.BOUNDARIES}

    def copy(self, boundary):
        job, roots = self.runs[boundary]
        temporary = TemporaryDirectory(dir=self.work)
        self.addCleanup(temporary.cleanup)
        copied = {}
        for role, root in roots.items():
            copied[role] = Path(shutil.copytree(root, Path(temporary.name) / role))
        return job, copied

    def check(self, boundary, roots=None):
        job, original = self.runs[boundary]
        return crash_boundary.check(job, roots or original, self.executor, boundary)

    def test_every_boundary_stops_exactly(self):
        # boundary: named stop, ledger state, charged, reserved, accepted, solves, verifies
        expected = {
            "reserve": ("RESERVED_NOT_SENT", "RESERVED", CAPS[1], CAPS[0], [1], 1, 1),
            "solved": ("SOLVED_NOT_RECORDED", "RESERVED", CAPS[1], CAPS[0], [1], 2, 1),
            "answer": ("ANSWERED_NOT_VERIFIED", "ANSWER", CAPS[1], CAPS[0], [1], 2, 1),
            "accept": ("ACCEPT_COMMITTED", "QUIESCENT", CAPS[1] + CAPS[0], 0, [0, 1], 2, 2),
            "publish": ("PUBLISHED_NOT_DELIVERED", "PUBLISHED", sum(CAPS), 0, [0, 1, 2, 3], 4, 4),
        }
        for boundary, row in expected.items():
            with self.subTest(boundary=boundary):
                result = self.check(boundary)
                stop, executions = result["stop"], result["executions"]
                self.assertEqual(
                    (stop["boundary"], stop["ledger_state"], stop["charged"], stop["reserved"],
                     stop["accepted"], executions["SOLVE"], executions["VERIFY"]), row)
                self.assertEqual(stop["status"], "SAFE_STOP")
                self.assertFalse(stop["resumed"] or stop["delivered"])
                self.assertEqual(result["frames"]["in_flight"],
                                 {"coordinator to worker": {}, "worker to coordinator": {}})

    def test_existing_handoff_rule_refuses_unfinished_and_published_journals(self):
        reasons = {boundary: self.check(boundary)["stop"]["handoff"]["reason"]
                   for boundary in crash_boundary.BOUNDARIES}
        quiescent = "handoff needs a quiescent journal"
        self.assertEqual(reasons, {"reserve": quiescent, "solved": quiescent, "answer": quiescent,
                                   "accept": None, "publish": "execution already published"})

    def test_ledger_alone_does_not_separate_unsent_from_solved(self):
        reserve, solved = (self.check(name)["stop"] for name in ("reserve", "solved"))
        self.assertEqual(reserve["ledger_state"], solved["ledger_state"])
        self.assertNotEqual(reserve["boundary"], solved["boundary"])

    def test_missing_reply_is_reported_as_unknown(self):
        job, roots = self.copy("solved")
        (roots["A"] / "0-0-1-SOLVE-response.cbor").unlink()
        self.assertEqual(crash_boundary.inspect(job, roots["A"])["boundary"], "SOLVE_OUTCOME_UNKNOWN")

    def test_verify_frames_are_named_when_accept_is_missing(self):
        job, roots = self.copy("accept")
        path = roots["A"] / "journal.cbor"
        path.write_bytes(c.encode(c.decode(path.read_bytes())[:-1]))
        self.assertEqual(crash_boundary.inspect(job, roots["A"])["boundary"], "VERIFIED_NOT_RECORDED")
        (roots["A"] / "0-0-1-VERIFY-response.cbor").unlink()
        self.assertEqual(crash_boundary.inspect(job, roots["A"])["boundary"], "VERIFY_OUTCOME_UNKNOWN")

    def test_other_ledgers_are_named_without_a_crash_claim(self):
        job, roots = self.copy("publish")
        journal = Journal(job, roots["A"] / "journal.cbor",
                          c.decode((roots["A"] / "journal.cbor").read_bytes()))
        (roots["A"] / "publication.cbor").write_bytes(c.encode(journal.final))
        self.assertEqual(crash_boundary.inspect(job, roots["A"])["boundary"], "PUBLISHED_AND_DELIVERED")
        (roots["A"] / "publication.cbor").write_bytes(c.encode({}))
        with self.assertRaisesRegex(c.CodecError, "delivered output differs"):
            crash_boundary.inspect(job, roots["A"])
        empty = self.work / "empty"
        empty.mkdir()
        self.assertEqual(crash_boundary.inspect(job, empty)["boundary"], "NOT_STARTED")

    def refused(self, boundary, roots, message):
        with self.assertRaisesRegex(c.CodecError, message):
            self.check(boundary, roots)

    def test_checker_refuses_a_ledger_changed_after_the_crash(self):
        job, roots = self.copy("accept")
        path = roots["A"] / "journal.cbor"
        journal = Journal(job, path, c.decode(path.read_bytes()))
        journal.add("HANDOFF", epoch=1)
        self.refused("accept", roots, "restart changed the durable journal")

    def test_checker_refuses_a_delivered_output(self):
        job, roots = self.copy("publish")
        path = roots["A"] / "journal.cbor"
        final = Journal(job, path, c.decode(path.read_bytes())).final
        (roots["A"] / "publication.cbor").write_bytes(c.encode(final))
        self.refused("publish", roots, "recorded stop differs")

    def test_checker_refuses_a_stop_reported_as_success(self):
        for name, key, value, message in (
                ("stop.json", "resumed", True, "recorded stop differs"),
                ("stop.json", "boundary", "ACCEPT_COMMITTED", "recorded stop differs"),
                ("guest.json", "general_status", "PUBLISHED", "reported as another status")):
            with self.subTest(name=name, key=key):
                _, roots = self.copy("publish")
                path = roots["A"] / name
                path.write_text(json.dumps({**json.loads(path.read_text()), key: value}))
                self.refused("publish", roots, message)

    def test_checker_refuses_a_dispatch_after_the_crash(self):
        _, roots = self.copy("reserve")
        path = roots["A"] / "dispatch.jsonl"
        rows = general_vm.read_lines(path)
        activation = next(row for row in rows if row["event"] == "activation")
        general_vm.append_record(path, dict(activation, sequence=99))
        self.refused("reserve", roots, "dispatched after the crash")

    def test_checker_refuses_missing_or_extra_executions(self):
        _, roots = self.copy("solved")
        owner = next(role for role in WORKERS if any(
            row["slot"] == 0 for row in general_vm.read_lines(roots[role] / "executions.jsonl")))
        path = roots[owner] / "executions.jsonl"
        rows = general_vm.read_lines(path)
        for changed in (rows + [row for row in rows if row["slot"] == 0],
                        [row for row in rows if row["slot"] != 0]):
            path.write_text("".join(json.dumps(row) + "\n" for row in changed))
            self.refused("solved", roots, "executions differ")

    def test_checker_refuses_another_boundary(self):
        _, roots = self.copy("reserve")
        self.refused("solved", roots, "wrong crash record")

    def test_supervisor_requires_the_crash(self):
        job, _ = self.runs["reserve"]
        output = self.work / "no-crash"
        output.mkdir()
        with self.assertRaisesRegex(RuntimeError, "did not die at its crash point"):
            crash_boundary.supervise(job, output, lambda: None)

    def test_runner_refuses_combined_scenarios(self):
        base = ["--general", "--guests", "4", "--general-c2", "reserve", "--kernel", "/nonexistent",
                "--output", str(self.work / "never")]
        layout = ["--general-workers", "BCD", "--general-order", "1023"]
        for extra, message in (
                (layout + ["--general-drop"], "another scenario"),
                (layout + ["--coordinated"], "another scenario"),
                (["--general-order", "1023"], "coordinator-only layout"),
                (["--general-workers", "BCD"], "after another slot was accepted")):
            with self.subTest(extra=extra):
                result = subprocess.run(
                    [sys.executable, "-B", str(Path(general_vm.__file__).with_name("multivm.py")),
                     "run", *base, *extra], capture_output=True, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(message, result.stdout)
        self.assertFalse((self.work / "never").exists())

    def test_published_evidence_replays(self):
        with tarfile.open(ARCHIVE) as archive:
            archive.extractall(self.work / "published", filter="data")
        base = self.work / "published/C2-COORDINATOR-CRASH"
        results = sorted(base.glob("*/*/result.json"))
        guest = {path.parent.name for path in results if path.parent.parent.name == "guest"}
        self.assertEqual(guest, set(crash_boundary.BOUNDARIES))
        physical = {path.parent.name for path in results if path.parent.parent.name == "dualhost"}
        self.assertEqual(physical, {"solved", "accept"})
        for path in results:
            with self.subTest(run=str(path.parent.relative_to(base))):
                record = json.loads(path.read_text())
                roots = {role: path.parent / role / role for role in ROLES}
                execution = c.decode((roots["A"] / "execution.cbor").read_bytes())
                job = general_vm.fixture(execution["nonce"], execution["budget"])
                self.assertEqual(job.execution, (roots["A"] / "execution.cbor").read_bytes())
                self.assertEqual((record["status"], record["output"]), ("SAFE_STOP", None))
                self.assertEqual(record["c2_evidence"], crash_boundary.check(
                    job, roots, self.executor, record["c2"]))


if __name__ == "__main__":
    unittest.main()
