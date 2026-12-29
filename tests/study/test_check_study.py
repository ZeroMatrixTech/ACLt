# SPDX-License-Identifier: Apache-2.0
"""Regression checks for the study runner; fixtures never touch the archived logs."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/check-study.py"
spec = importlib.util.spec_from_file_location("check_study", SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerTests(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(len(runner.BASE), 22)
        logs = {item.log: item for item in runner.BASE}
        self.assertEqual(len(logs), 22)
        self.assertEqual(logs["E4/plan-reuse-delivery-rerun-20261128.log"].script,
                         "E4/plan-reuse-delivery-20261127.py")
        for name, args in (("mixed", ("--mixed",)), ("compare", ("--compare",)), ("random", ())):
            item = logs[f"section4/{name}.log"]
            self.assertEqual((item.script, item.args), ("section4/check.py", args))

    def test_bad_settings(self):
        for args in (["-O", str(SCRIPT)], [str(SCRIPT), "--jobs", "0"]):
            result = subprocess.run([sys.executable, "-B", *args], capture_output=True)
            self.assertEqual(result.returncode, 2)

    def setUp(self):
        sandbox = TemporaryDirectory(prefix="study test ")
        self.addCleanup(sandbox.cleanup)
        root = Path(sandbox.name)
        location = patch.object(runner, "ROOT", root)
        location.start()
        self.addCleanup(location.stop)
        self.folder = root / runner.STUDY
        self.folder.mkdir(parents=True)

    def replay(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = runner.main(["--jobs", "2", *args])
        return status, out.getvalue(), err.getvalue()

    def test_compare_and_preserve_logs(self):
        script = self.folder / "sample.py"
        script.write_text("import sys\nassert __debug__\nprint('abc')\nprint(sys.argv[1])\n")
        cases = [runner.case("sample", key, log=key) for key in ("one", "two")]
        (self.folder / "one.log").write_bytes(b"abc\r\none\r\n")
        log = self.folder / "two.log"
        with patch.object(runner, "BASE", cases):
            log.write_bytes(b"abc\ntwo\n")
            self.assertEqual(self.replay()[0], 0)
            for bad in (b"abc\ntwo \n", b"abc\ntwo", b"abc\n", b"abc\nwrong\nnext\n"):
                log.write_bytes(bad)
                status, out, err = self.replay()
                self.assertEqual(status, 1)
                self.assertIn("1/2 matched", out)
                self.assertIn("two.log: line 2", err)
                self.assertIn("sample.py two", err)
                self.assertEqual(log.read_bytes(), bad)

    def test_optional_counts_use_structural_mode(self):
        folder = self.folder / "M9-accounting"
        folder.mkdir()
        (folder / "current.py").write_text("import sys\nprint(*sys.argv[1:])\n")
        (folder / "counts.log").write_bytes(b"--counts-only\n")
        with patch.object(runner, "BASE", ()):
            status, out, err = self.replay("--with-m9-counts")
            self.assertEqual(status, 0, err)
            self.assertIn("1/1 matched", out)

    def test_nonzero_even_when_output_matches(self):
        (self.folder / "bad.py").write_text("print(1)\nraise SystemExit(7)\n")
        (self.folder / "bad.log").write_bytes(b"1\n")
        with patch.object(runner, "BASE", [runner.case("bad")]):
            status, _, err = self.replay()
            self.assertEqual(status, 1)
            self.assertIn("exit 7", err)

    def test_missing_required_files(self):
        with patch.object(runner, "BASE", [runner.case("required")]):
            status, _, err = self.replay()
            self.assertEqual(status, 1)
            self.assertIn("required.log", err)
            (self.folder / "required.log").write_bytes(b"")
            status, out, err = self.replay("--with-reuse-online", "--with-section6")
            self.assertEqual(status, 1)
            self.assertIn("0/5 matched", out)
            for path in ("required.py", "reuse.log", "online.log", "branch_candidate.log",
                         "section6/check.log"):
                self.assertIn(path, err)


if __name__ == "__main__":
    unittest.main()
