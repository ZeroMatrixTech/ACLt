# SPDX-License-Identifier: Apache-2.0
"""Checked source limits for existing results, reports and a metered solve (#122)."""

from pathlib import Path
import sys
import unittest
import weakref
from unittest.mock import call, patch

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
                  patch.object(codec, "decode", unexpected),
                  patch.object(codec, "decode_checked", wraps=codec.decode_checked) as decode,
                  patch.object(baseline, "check_artifact", wraps=baseline.check_artifact) as check):
                record = build(self.raw, self.data, self.limits, payload, rule=RULE)
                check.assert_called_once_with(self.raw)
                self.assertEqual(decode.call_args_list, [call(self.raw, view_key="body"),
                                                         call(self.outcome, view_key="output")])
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

    def test_fragment_encoding_and_output_views_at_cbor_boundaries(self):
        for size in (0, 1, 23, 24, 255, 256, 65535, 65536, 65537):
            data = (bytes(range(256)) * (size // 256 + 1))[:size]
            for used in (8192, 65535, 65536, baseline.SUPPORT["gas_max"]):
                with self.subTest(size=size, gas=used):
                    result = dict(outcome="OK", gas_used=used, output_hex=data.hex(" ").upper())
                    limits = dict(self.limits, gas_limit=used, output_limit=size)
                    raw, count = records._reported_outcome(result, limits)
                    self.assertEqual(count, size)
                    self.assertEqual(raw, codec.encode(dict(outcome="OK", gas_used=used, output=data)))
                    view = records._check_outcome(raw, limits)["output"]
                    self.assertIsInstance(view, memoryview)
                    self.assertTrue(view.readonly)
                    self.assertIs(view.obj, raw)
                    self.assertEqual(view, data)
                    if size:
                        with self.assertRaisesRegex(codec.CodecError, "invalid output"):
                            records._check_outcome(raw, dict(limits, output_limit=size - 1))

    def test_views_are_temporary_and_records_keep_immutable_bytes(self):
        read = records._check_outcome
        views = []

        def observe(raw, limits):
            value = read(raw, limits)
            self.assertIs(value["output"].obj, raw)
            views.append(weakref.ref(value["output"]))
            return value

        with patch.object(records, "_check_outcome", observe):
            saved = [build(self.raw, self.data, self.limits, payload, rule=RULE)
                     for build, payload in self.sources]
        self.assertIs(saved[0].outcome, self.outcome)
        self.assertEqual(len(views), 2)
        for record, ref in zip(saved, views, strict=True):
            self.assertIsNone(ref())
            self.assertIs(type(record.outcome), bytes)
            self.assertIs(record.predict(self.raw, self.data, self.limits), record.outcome)

    def test_output_must_be_a_canonical_byte_string(self):
        value = dict(outcome="OK", gas_used=9425, output=b"x")
        valid = codec.encode(value)
        # Replace the one-byte output length by its non-minimal encoding.
        invalid = valid.replace(b"\x41x", b"\x58\x01x")
        for raw, message in (
            (invalid, "non-shortest argument"),
            (valid[:-1], "truncated CBOR"),
            (valid + b"x", "trailing bytes"),
            (bytearray(valid), "expected canonical Outcome bytes"),
            (memoryview(valid), "expected canonical Outcome bytes"),
            (codec.encode(dict(value, output="x")), "invalid output"),
            (codec.encode(dict(value, output=[b"x"])), "invalid output"),
            (codec.encode(dict(value, output={"output": b"x"})), "invalid output"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(codec.CodecError, message):
                records.from_trusted_outcome(self.raw, self.data, self.limits, raw, rule=RULE)

    def test_report_hex_and_gas_errors_precede_trace_validation(self):
        for text, gas, message in (("x", True, "invalid output hex"), ("0 0", True, "invalid output hex"),
                                   ("00", True, "uint64"), ("00", 9426, "invalid recorded gas"),
                                   ("00" * 145, 9425, "invalid output")):
            result = dict(outcome="OK", gas_used=gas, output_hex=text)
            report = dict(self.report, result=result, host_trace=None)
            with self.subTest(message=message), self.assertRaisesRegex(codec.CodecError, message):
                records.from_trusted_host_report(self.raw, self.data, self.limits, report, rule=RULE)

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
