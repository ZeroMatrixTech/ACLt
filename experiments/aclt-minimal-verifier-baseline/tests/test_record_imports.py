# SPDX-License-Identifier: Apache-2.0
"""Checked source limits for existing results, reports and a metered solve (#122)."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
from baseline import RULE, QuestionRejected
from dualhost import fixture
import recorded_resources as records
from runtime import Runner, load_candidate
from test_resource_outcomes import GAS, OUTPUT, ROWS
from tools.verification_profile import codec


class RecordImports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw, cls.data, _ = fixture()
        cls.limits = dict(gas_limit=9425, output_limit=144, call_depth_limit=1, memory_pages_limit=2)
        cls.outcome = codec.encode(dict(outcome="OK", gas_used=9425, output=ROWS))
        runner = load_candidate(cls.raw, [cls.data], **cls.limits)
        cls.report = dict(status="TASK_OUTCOME", result=runner.run(), host_trace=runner.host.trace)
        cls.sources = ((records.from_trusted_outcome, cls.outcome),
                       (records.from_trusted_host_report, cls.report))

    def test_imports_skip_question_but_preserve_different_evidence(self):
        def unexpected(*args, **kwargs):
            self.fail("unexpected Question, recording or execution")

        saved = []
        for build, payload in self.sources:
            with (self.subTest(entry=build.__name__),
                  patch.object(baseline, "_question", unexpected),
                  patch.object(codec, "domain_hash", unexpected),
                  patch.object(Runner, "run", unexpected),
                  patch.object(codec, "decode", wraps=codec.decode) as decode,
                  patch.object(baseline, "check_artifact", wraps=baseline.check_artifact) as check):
                record = build(self.raw, self.data, self.limits, payload, rule=RULE)
                check.assert_called_once_with(self.raw)
                decode.assert_called_once_with(self.outcome)
                self.assertEqual(record.outcome, self.outcome)
                self.assertIsNone(record.meter_bytes())
                saved.append(record)

        terminal, host = saved
        for gas, kind, used in ((9408, GAS, 9392), (9409, OUTPUT, 9409)):
            target = dict(self.limits, gas_limit=gas, output_limit=143)
            self.assertIsNone(terminal.predict(self.raw, self.data, target))
            self.assertEqual(host.predict(self.raw, self.data, target),
                             codec.encode(dict(outcome=kind, gas_used=used)))
        self.assertIsNone(host.predict(self.raw, self.data, dict(self.limits, gas_limit=9424)))

    def test_caller_cannot_change_caps_during_import(self):
        check = baseline.check_artifact

        def change_during_check(raw):
            supplied.clear()
            return check(raw)

        for build, payload in self.sources:
            supplied = self.limits.copy()
            with (self.subTest(entry=build.__name__),
                  patch.object(baseline, "check_artifact", change_during_check),
                  patch.object(baseline, "validate_limits", wraps=baseline.validate_limits) as validate,
                  patch.object(records, "_check_outcome", wraps=records._check_outcome) as read):
                record = build(self.raw, self.data, supplied, payload, rule=RULE)
                self.assertEqual(supplied, {})
                checked = validate.call_args.args[0]
                self.assertEqual(checked, self.limits)
                self.assertIs(read.call_args.args[1], checked)
                self.assertEqual(record.predict(self.raw, self.data, self.limits), self.outcome)

    def test_source_error_precedes_invalid_payload(self):
        zero = dict(self.limits, gas_limit=0)
        for build, _ in self.sources:
            for raw, data, cap, rule, code in (
                (b"", bytearray(), {}, "other", "UNSUPPORTED_RULE"),
                (self.raw, bytearray(), {}, RULE, "RIR_REJECT_LIMITS"),
                (b"", self.data, dict(self.limits, output_limit=True), RULE, "INVALID_LIMITS"),
                (b"", self.data, zero, RULE, "RIR_REJECT_ENCODING"),
                (self.raw, self.data, zero, RULE, "RIR_REJECT_LIMITS"),
            ):
                with self.subTest(entry=build.__name__, reason=code):
                    with self.assertRaises(QuestionRejected) as caught:
                        build(raw, data, cap, None, rule=rule)
                    self.assertEqual(str(caught.exception), code)
            with patch.object(baseline, "check_artifact", side_effect=MemoryError):
                with self.assertRaises(MemoryError):
                    build(self.raw, self.data, self.limits, None, rule=RULE)

    def test_original_caps_still_constrain_both_results_before_trace_checks(self):
        incomplete = dict(self.report, host_trace=None)
        for caps, error in ((dict(self.limits, gas_limit=9424), "invalid recorded gas"),
                            (dict(self.limits, output_limit=143), "invalid output")):
            for build, payload in ((records.from_trusted_outcome, self.outcome),
                                   (records.from_trusted_host_report, incomplete)):
                with self.subTest(entry=build.__name__, error=error):
                    with self.assertRaisesRegex(codec.CodecError, error):
                        build(self.raw, self.data, caps, payload, rule=RULE)
        with self.assertRaisesRegex(codec.CodecError, "missing host trace"):
            records.from_trusted_host_report(self.raw, self.data, self.limits, incomplete, rule=RULE)

    def test_metered_solve_uses_the_question_given_to_the_solver(self):
        supplied = self.limits.copy()
        solve = records.solve

        def change_after_ask(question, *args, **kwargs):
            supplied.clear()
            self.assertEqual(codec.decode(question)["limits"], self.limits)
            return solve(question, *args, **kwargs)

        with patch.object(records, "solve", change_after_ask):
            saved = records.record_execution(self.raw, self.data, supplied)
        self.assertEqual(saved.outcome, self.outcome)
        self.assertEqual((saved._gas_cap, saved._depth_cap), (9425, 1))
        self.assertIsNotNone(saved.meter_bytes())


if __name__ == "__main__":
    unittest.main()
