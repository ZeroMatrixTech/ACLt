# SPDX-License-Identifier: Apache-2.0
"""Observe the inputs to Question recording. No digest comparisons (#122)."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
from measure_cbor_check import LIMITS
from measure_function_parse import make_artifact
from tools.verification_profile import codec


class Recorder:
    """Hold references to the original arguments, without computing any hashes."""

    def __init__(self):
        self.calls = []

    def sha256(self, initial):
        parts = [initial]
        self.calls.append(parts)

        class Record:
            def update(self, payload):
                parts.append(payload)

            def digest(self):
                return bytes(32)

        return Record()


class QuestionRecording(unittest.TestCase):
    def setUp(self):
        self.artifact = make_artifact(b"\x01" * 4096)
        self.recorder = Recorder()
        patcher = patch.object(codec, "hashlib", self.recorder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_artifact_and_input_are_passed_directly_after_their_own_prefixes(self):
        for build, gas in ((baseline.ask, 8192), (baseline.describe_reuse, 0)):
            for data in (b"", b"\x00\xff" * (baseline.SUPPORT["input_bytes_max"] // 2)):
                with self.subTest(entry=build.__name__, size=len(data)):
                    self.recorder.calls.clear()
                    limits = dict(LIMITS, gas_limit=gas)
                    value = codec.decode(build(self.artifact, data, limits))
                    codec.fields(value, ("rule", "limits", "artifact_digest", "input_digest"))
                    self.assertEqual(value["rule"], baseline.RULE)
                    self.assertEqual(value["limits"], limits)
                    codec.digest_bytes(value["artifact_digest"])
                    codec.digest_bytes(value["input_digest"])
                    artifact_parts, input_parts = self.recorder.calls
                    for parts, tag, raw in (
                        (artifact_parts, baseline.ARTIFACT_TAG, self.artifact),
                        (input_parts, baseline.INPUT_TAG, data),
                    ):
                        prefix, payload = parts
                        self.assertEqual(prefix, bytes([len(tag)]) + tag.encode("ascii"))
                        self.assertIs(payload, raw)

    def test_no_record_on_rejected_question_or_limits_only_query(self):
        too_large = bytes(baseline.SUPPORT["input_bytes_max"] + 1)
        for raw, data, limits, reason in (
            (self.artifact, too_large, LIMITS, "RIR_REJECT_LIMITS"),
            (self.artifact, b"", {}, "INVALID_LIMITS"),
            (b"", b"", LIMITS, "RIR_REJECT_ENCODING"),
            (self.artifact, b"", dict(LIMITS, gas_limit=0), "RIR_REJECT_LIMITS"),
        ):
            with self.assertRaisesRegex(baseline.QuestionRejected, reason):
                baseline.ask(raw, data, limits)
        self.assertEqual(list(baseline.query_limits(self.artifact, b"", [LIMITS])), [LIMITS])
        self.assertFalse(self.recorder.calls)

    def test_shared_helper_preserves_tag_boundaries(self):
        raw = b"\xff\x00"
        for tag in ("", "T" * 255):
            codec.domain_hash(tag, raw)
            prefix, payload = self.recorder.calls[-1]
            self.assertEqual(prefix, bytes([len(tag)]) + tag.encode("ascii"))
            self.assertIs(payload, raw)
        with self.assertRaisesRegex(codec.CodecError, "tag length"):
            codec.domain_hash("T" * 256, raw)
        with self.assertRaises(UnicodeEncodeError):
            codec.domain_hash("é", raw)
        self.assertEqual(len(self.recorder.calls), 2)

    def test_mutable_buffer_still_uses_a_snapshot(self):
        data = bytearray(b"payload")
        codec.domain_hash("T", data)
        codec.domain_hash("T", memoryview(data))
        data[0] = 0
        for parts in self.recorder.calls:
            self.assertEqual(parts, [b"\x01Tpayload"])
            self.assertIs(type(parts[0]), bytes)
        with self.assertRaises(TypeError):
            codec.domain_hash("T", memoryview(data)[::2])


if __name__ == "__main__":
    unittest.main()
