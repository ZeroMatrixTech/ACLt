# SPDX-License-Identifier: Apache-2.0
"""Batch predictions under a fixed rule, artifact and input (#122)."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
from baseline import RULE, SUPPORT, QuestionRejected, describe_reuse
from cases import encode
from dualhost import fixture
import meter_blocks
from meter_blocks import BLOCK
from recorded_resources import Prediction, record_execution
from runtime import Runner
from test_baseline import VECTORS, fixture as vector
from tools.verification_profile import codec


def single(record, artifact, data, target, *, rule=RULE):
    try:
        return Prediction(record.predict(artifact, data, target, rule=rule))
    except QuestionRejected as exc:
        return Prediction(rejection=str(exc))


class BatchChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.artifact, cls.data, cls.limits = fixture()
        cls.saved = record_execution(cls.artifact, cls.data, cls.limits)

    def compare(self, targets, *, artifact=None, data=None, rule=RULE):
        a = self.artifact if artifact is None else artifact
        d = self.data if data is None else data
        expected = [single(self.saved, a, d, row, rule=rule) for row in targets]
        actual = list(self.saved.predict_many(a, d, iter(targets), rule=rule))
        self.assertEqual(actual, expected)
        return actual

    def test_interleaved_candidates_unknown_and_rejections(self):
        old = dict(self.limits, gas_limit=9392, output_limit=143, call_depth_limit=1)
        record = record_execution(self.artifact, self.data, old)
        rows = [dict(old, gas_limit=9408), {}, dict(old, gas_limit=9409),
                dict(old, memory_pages_limit=1), dict(old, gas_limit=9425, output_limit=96), old]
        expected = [single(record, self.artifact, self.data, row) for row in rows]
        result = list(record.predict_many(self.artifact, self.data, rows))
        self.assertEqual(result, expected)
        self.assertEqual([r.status for r in result],
                         ["CANDIDATE", "REJECTED", "UNKNOWN", "REJECTED", "CANDIDATE", "CANDIDATE"])
        self.assertEqual(result[0], result[-1])
        self.assertEqual(codec.decode(result[4].outcome),
                         {"outcome": "TRAP_OUTPUT_LIMIT", "gas_used": 9284})

    def test_shape_types_and_resource_boundaries(self):
        class TextKey(str):
            pass

        valid = self.limits
        rows = [None, [], {}, True, dict(valid, other=0), {TextKey(k): v for k, v in valid.items()}]
        for field in valid:
            rows.append({k: v for k, v in valid.items() if k != field})
            for bad in (True, False, 1.0, -1, 2**64, "1"):
                rows.append(dict(valid, **{field: bad}))
        invalid_count = len(rows)
        for field, low, high in (("gas_limit", 8192, 50000000), ("output_limit", 0, 4800000),
                                 ("call_depth_limit", 1, 64), ("memory_pages_limit", 2, 2)):
            for value in (low, high, high + 1, max(low - 1, 0), 2**64 - 1):
                rows.append(dict(valid, **{field: value}))
        results = self.compare(rows)
        self.assertEqual({r.rejection for r in results[:invalid_count]}, {"INVALID_LIMITS"})
        self.assertEqual(results[-1].rejection, "RIR_REJECT_LIMITS")
        self.assertIn("CANDIDATE", {r.status for r in results})
        # The M9 reuse descriptor deliberately does not admit a fresh solve.
        zero = dict(valid, gas_limit=0)
        self.assertEqual(codec.decode(describe_reuse(self.artifact, self.data, zero))["limits"], zero)
        self.assertEqual(self.compare([zero])[0].rejection, "RIR_REJECT_LIMITS")

    def test_order_of_rejections_and_mismatched_bytes(self):
        rows = [{}, dict(self.limits, gas_limit=1), self.limits, dict(self.limits, gas_limit=False)]
        for name in ("trailing", "field-entry", "wrong-type", "arity-4294967296"):
            artifact = vector(name)[0]
            with self.subTest(name=name):
                result = self.compare(rows, artifact=artifact)
                self.assertEqual(result[0].rejection, "INVALID_LIMITS")
                self.assertEqual(result[1], result[2])
                self.assertEqual(result[3], result[0])
        for options in (dict(artifact=bytearray(self.artifact)), dict(data=bytearray(self.data)),
                        dict(data=bytes(SUPPORT["input_bytes_max"] + 1)),
                        dict(artifact=bytes(SUPPORT["artifact_bytes_max"] + 1))):
            self.assertEqual({r.rejection for r in self.compare(rows, **options)}, {"RIR_REJECT_LIMITS"})
        self.assertEqual({r.rejection for r in self.compare(rows, artifact=b"x", rule="other")},
                         {"UNSUPPORTED_RULE"})
        for options in (dict(artifact=vector("empty")[0]), dict(data=self.data + b"x")):
            results = self.compare(rows, **options)
            self.assertEqual([r.status for r in results], ["REJECTED", "REJECTED", "UNKNOWN", "REJECTED"])

    def test_frozen_questions_preserve_outcomes_and_rejection_codes(self):
        for name, row in VECTORS.items():
            expected = row["expected"]
            if expected["status"] == "HOST_FAULT":
                continue  # These depend on test-only host settings outside the question.
            with self.subTest(name=name):
                artifact, data, limits = vector(name)
                targets = [limits, {}, limits]
                if expected["status"] == "REJECTED":
                    record = self.saved
                    answer = Prediction(rejection=expected["code"])
                else:
                    record = record_execution(artifact, data, limits)
                    answer = Prediction(bytes.fromhex(expected["canonical_outcome_hex"]))
                actual = list(record.predict_many(artifact, data, targets))
                self.assertEqual(actual, [answer, Prediction(rejection="INVALID_LIMITS"), answer])

    def test_one_module_check_per_batch_no_execution_and_no_global_reuse(self):
        valid = self.limits
        rows = [{}, dict(valid, output_limit=4800001), valid, valid]
        with (patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")),
              patch.object(baseline, "validate_artifact", wraps=baseline.validate_artifact) as checked,
              patch.object(baseline, "validate_limits", wraps=baseline.validate_limits) as limits):
            for targets in ([], [{}], [None, dict(valid, gas_limit=False)]):
                self.assertEqual(len(list(self.saved.predict_many(self.artifact, self.data, targets))),
                                 len(targets))
            self.assertEqual(checked.call_count, 0)
            for artifact in (self.artifact, self.artifact, b"broken"):
                self.assertEqual(len(list(self.saved.predict_many(artifact, self.data, rows))), len(rows))
            self.assertEqual(checked.call_count, 3)
            self.assertEqual(limits.call_count, 6)

    def test_lazy_iteration_preserves_mutating_rows_and_host_faults(self):
        seen = []

        def changes():
            target = self.limits.copy()
            for gas in (9408, 9409, 9408):
                target.update(gas_limit=gas, output_limit=143)
                seen.append(gas)
                yield target
            raise OSError("source stopped")

        batch = self.saved.predict_many(self.artifact, self.data, changes())
        self.assertEqual(seen, [])
        first = next(batch)
        self.assertEqual(seen, [9408])
        self.assertNotEqual(first, next(batch))
        self.assertEqual(first, next(batch))
        with self.assertRaisesRegex(OSError, "source stopped"):
            next(batch)
        with patch.object(baseline, "validate_artifact", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                list(self.saved.predict_many(self.artifact, self.data, [self.limits]))

    def test_interleaved_iterators_share_no_decoded_blocks(self):
        target = dict(self.limits, gas_limit=9408, output_limit=143)
        a = self.saved.predict_many(self.artifact, self.data, [target] * 2)
        b = self.saved.predict_many(self.artifact, self.data, [target] * 2)
        with patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate:
            first = next(a)
            self.assertEqual(inflate.call_count, 3)
            self.assertEqual(next(b), first)
            self.assertEqual(next(a), first)
            a.close()
            self.assertEqual(next(b), first)
            self.assertEqual(inflate.call_count, 6)

    def test_eviction_and_nonmonotone_queries_across_blocks(self):
        data = encode(1, [0] * 1000)
        args = self.artifact, data, self.limits
        raw = record_execution(*args, compact=False)
        saved = raw.compact()
        indices = [0, 1, BLOCK - 1, BLOCK, BLOCK + 1, 0, 5999, 2 * BLOCK, 5999]
        targets = [dict(self.limits, output_limit=raw._meter.output_sizes[i] - 1) for i in indices]
        expected = [single(raw, self.artifact, data, target) for target in targets]
        with patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate:
            self.assertEqual(list(saved.predict_many(self.artifact, data, targets)), expected)
            # Output size and paid gas, six page visits per column. No charge lookup needed.
            self.assertEqual(inflate.call_count, 12)
        indices = [1, BLOCK - 1, BLOCK, 12 * BLOCK, 1, 157 * BLOCK, BLOCK, 0]
        targets = [dict(self.limits, gas_limit=raw._meter.charges[i]) for i in indices]
        expected = [single(raw, self.artifact, data, target) for target in targets]
        self.assertEqual(list(saved.predict_many(self.artifact, data, targets)), expected)


if __name__ == "__main__":
    unittest.main()
