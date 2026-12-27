# SPDX-License-Identifier: Apache-2.0
"""Single-record predictions keep ask validation without building a Question (#122)."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
from baseline import RULE, SUPPORT, QuestionRejected
from dualhost import fixture
from recorded_resources import from_trusted_outcome, record_execution
from runtime import Runner
from test_baseline import fixture as vector
from tools.verification_profile import codec


class SinglePrediction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.artifact, cls.data, cls.full = fixture()
        cls.saved = record_execution(cls.artifact, cls.data, cls.full)
        cls.low = dict(cls.full, gas_limit=9424)
        cls.trap = record_execution(cls.artifact, cls.data, cls.low).outcome
        cls.terminal = from_trusted_outcome(cls.artifact, cls.data, cls.full, cls.saved.outcome, rule=RULE)

    def test_no_question_record_decoding_or_execution(self):
        def unexpected(*args, **kwargs):
            self.fail("unexpected Question, recording, decoding or solve")

        a, d = self.artifact, self.data
        copied = memoryview(d).tobytes()
        self.assertIsNot(copied, d)
        self.assertEqual(codec.decode(self.trap)["outcome"], "TRAP_GAS_EXHAUSTED")
        with (patch.object(baseline, "_question", unexpected),
              patch.object(codec, "domain_hash", unexpected),
              patch.object(codec, "decode", unexpected),
              patch.object(Runner, "run", unexpected),
              patch.object(baseline, "check_artifact", wraps=baseline.check_artifact) as checked):
            self.assertEqual(self.saved.predict(a, copied, self.full), self.saved.outcome)
            self.assertEqual(self.saved.predict(a, d, self.low), self.trap)
            self.assertIsNone(self.terminal.predict(a, d, self.low))
            self.assertIsNone(self.saved.predict(a, d[:-1] + bytes([d[-1] ^ 1]), self.full))
            self.assertIsNone(self.saved.predict(vector("empty")[0], d, self.full))
            self.assertEqual(checked.call_count, 5)

    def test_exact_snapshot_is_checked_and_used_even_if_caller_changes_limits(self):
        target = dict(self.full, gas_limit=9425)
        check = baseline.check_artifact

        def change_during_check(raw):
            target["gas_limit"] -= 1
            return check(raw)

        with (patch.object(baseline, "check_artifact", change_during_check),
              patch.object(baseline, "validate_limits", wraps=baseline.validate_limits) as validate,
              patch.object(type(self.saved), "_predict", wraps=self.saved._predict) as predict):
            self.assertEqual(self.saved.predict(self.artifact, self.data, target), self.saved.outcome)
            validate.assert_called_once()
            snapshot = validate.call_args.args[0]
            self.assertIsNot(snapshot, target)
            self.assertEqual(snapshot["gas_limit"], 9425)
            self.assertIs(predict.call_args.args[0], snapshot)
        self.assertEqual(target, self.low)
        self.assertEqual(self.saved.predict(self.artifact, self.data, target), self.trap)

    def test_rejection_priority_before_mismatch_matches_ask(self):
        class TextKey(str):
            pass

        a, d = self.artifact, self.data + b"x"
        zero = dict(self.full, gas_limit=0)
        self.assertEqual(codec.decode(baseline.describe_reuse(a, d, zero))["limits"], zero)
        for artifact, data, target, rule, code in (
            (b"", bytearray(), {}, "other", "UNSUPPORTED_RULE"),
            (bytearray(a), d, {}, RULE, "RIR_REJECT_LIMITS"),
            (a, bytes(SUPPORT["input_bytes_max"] + 1), {}, RULE, "RIR_REJECT_LIMITS"),
            (b"", d, {}, RULE, "INVALID_LIMITS"),
            (b"", d, dict(self.full, gas_limit=True), RULE, "INVALID_LIMITS"),
            (a, d, {TextKey(k): v for k, v in self.full.items()}, RULE, "INVALID_LIMITS"),
            (b"", d, zero, RULE, "RIR_REJECT_ENCODING"),
            (a, d, zero, RULE, "RIR_REJECT_LIMITS"),
            (a, d, dict(self.full, memory_pages_limit=1), RULE, "RIR_REJECT_LIMITS"),
        ):
            for entry in (baseline.ask, self.saved.predict):
                with self.subTest(entry=entry.__name__, code=code, limits=target):
                    with self.assertRaises(QuestionRejected) as caught:
                        entry(artifact, data, target, rule=rule)
                    self.assertEqual(str(caught.exception), code)

    def test_host_failure_during_inspection_still_propagates(self):
        with patch.object(baseline, "check_artifact", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                self.saved.predict(self.artifact, self.data + b"x", self.full)


if __name__ == "__main__":
    unittest.main()
