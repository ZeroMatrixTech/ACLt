# SPDX-License-Identifier: Apache-2.0
"""Streamed envelope admission, rejection ordering and borrowed body lifetime (#122)."""

from contextlib import closing
import gc
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import weakref

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
import independent
from independent import ENC, INV, LIM, UNS, check_artifact, validate_artifact
from measure_cbor_check import LIMITS, materialized
from measure_function_parse import make_artifact, workload
from test_baseline import VECTORS, fixture
from test_function_parse import verdict
from tools.verification_profile import codec
import wasm


def samples():
    for name in VECTORS:
        yield name, fixture(name)[0]
    raw = make_artifact(b"\x01")
    for pos in range(len(raw)):
        yield f"prefix-{pos}", raw[:pos]
        yield f"change-{pos}", raw[:pos] + bytes([raw[pos] ^ 1]) + raw[pos + 1:]
    yield "extended", raw + b"\x00"


class EnvelopeChecks(unittest.TestCase):
    def test_artifacts_match_materialized_roundtrip(self):
        def original(raw, *, view_key=None):
            self.assertIsNone(view_key)
            return materialized(raw)

        for name, raw in samples():
            with self.subTest(case=name):
                with patch.object(codec, "decode_checked", original):
                    expected = verdict(validate_artifact, raw)
                self.assertEqual(verdict(validate_artifact, raw), expected)
                self.assertEqual(verdict(check_artifact, raw), expected)

    def test_outer_encoding_fields_wasm_arity_and_gas_priority(self):
        good = make_artifact(b"\x01")
        invalid = codec.decode(make_artifact(b"\x1a"))
        arity = dict(invalid, input_arity=2**32)
        fields = codec.encode(dict(arity, entry="other"))
        low = dict(LIMITS, gas_limit=0)
        for raw, code in (
            (fields[:-1], ENC), (fields + b"\x00", ENC), (fields, UNS),
            (codec.encode(dict(invalid, body=[b"x"])), UNS),
            (codec.encode(dict(invalid, body="text")), UNS),
            (codec.encode(arity), INV),
            (codec.encode(dict(codec.decode(good), input_arity=2**32)), LIM),
        ):
            with self.subTest(code=code, size=len(raw)):
                self.assertEqual(list(baseline.query_limits(raw, b"", [{}, low, LIMITS])),
                                 ["INVALID_LIMITS", code, code])
                for ask in (baseline.ask, baseline.describe_reuse):
                    with self.assertRaisesRegex(baseline.QuestionRejected, code):
                        ask(raw, b"", low)
        self.assertEqual(list(baseline.query_limits(good, b"", [low, LIMITS])), [LIM, LIMITS])
        self.assertEqual(codec.decode(baseline.describe_reuse(good, b"", low))["limits"], low)

    def test_mismatch_precedes_body_validation(self):
        raw = make_artifact(b"\x01")
        changed = codec.decode(make_artifact(b"\x1a"))
        with (patch.object(codec, "_decode", return_value=changed),
              patch.object(independent, "ModuleCheck", side_effect=AssertionError("unexpected check")),
              patch.object(independent, "Module", side_effect=AssertionError("unexpected tree"))):
            for read in (check_artifact, validate_artifact):
                self.assertEqual(verdict(read, raw)[0], ENC)

    def test_executable_owns_bytes_and_only_scalars_reach_full_encoder(self):
        raw = workload("one")
        body = codec.decode(raw)["body"]
        encode = codec.encode

        def scalar(value, *args, **kwargs):
            self.assertIn(type(value), (str, bool, int))
            return encode(value, *args, **kwargs)

        with patch.object(codec, "encode", scalar):
            check_artifact(raw)
            executable = validate_artifact(raw)
        self.assertIs(type(executable.raw), bytes)
        self.assertEqual(executable.raw, body)
        self.assertEqual(executable.canonical(), body)

    @unittest.skipUnless(sys.implementation.name == "cpython", "observes immediate reference release")
    def test_body_section_and_function_share_input_and_release_before_yield(self):
        init, check, decode = wasm.ModuleCheck.__init__, wasm.ModuleCheck._check_body, wasm.decode_seq
        seen = []

        def observe(view, kind):
            self.assertIs(type(view), memoryview)
            self.assertIs(view.obj, raw)
            self.assertTrue(view.readonly)
            seen.append((kind, weakref.ref(view)))

        def header(module, view):
            observe(view, "body")
            init(module, view)

        def function(module, reader, index):
            observe(reader.raw, "code")
            return check(module, reader, index)

        def instructions(reader, *args, **kwargs):
            observe(reader.raw, "instructions")
            return decode(reader, *args, **kwargs)

        valid = workload("thirty-two")
        invalid = make_artifact(b"\x43")
        enabled = gc.isenabled()
        gc.disable()
        try:
            with (patch.object(wasm.ModuleCheck, "__init__", header),
                  patch.object(wasm.ModuleCheck, "_check_body", function),
                  patch.object(wasm, "decode_seq", instructions)):
                for raw, result, count in ((valid, LIMITS, 32), (invalid, UNS, 1)):
                    seen.clear()
                    with closing(baseline.query_limits(raw, b"", [LIMITS, LIMITS])) as rows:
                        self.assertEqual(next(rows), result)
                        self.assertEqual([kind for kind, _ in seen], ["body"] + ["code", "instructions"] * count)
                        self.assertTrue(all(ref() is None for _, ref in seen))
        finally:
            if enabled:
                gc.enable()

    def test_host_exception_preserves_slot_and_is_not_a_rejection(self):
        raw = make_artifact(b"\x01")
        limiter = baseline.ArtifactParseLimiter(1)
        with patch.object(codec, "_emit_decoded", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                next(baseline.query_limits(raw, b"", [LIMITS], parse_limiter=limiter))
        self.assertTrue(limiter._slots.acquire(blocking=False))
        limiter._slots.release()


if __name__ == "__main__":
    unittest.main()
