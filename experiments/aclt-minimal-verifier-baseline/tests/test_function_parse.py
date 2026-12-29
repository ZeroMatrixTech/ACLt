# SPDX-License-Identifier: Apache-2.0
"""Check-only Wasm admission, including error ordering across bodies (#122)."""

import gc
from itertools import product
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import weakref

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
from general_vm import artifact_module, program
from independent import ENC, INV, LIM, UNS, CoreReject, check_artifact, validate_artifact
from measure_function_parse import make_artifact, module_header, workload
from test_baseline import VECTORS, fixture
from tools.verification_profile import codec
import wasm
from wasm import artifact, section, text, u

I32 = b"\x41\x01"
DROP = b"\x1a"
LIMITS = dict(gas_limit=8192, output_limit=0, call_depth_limit=1, memory_pages_limit=2)


def verdict(read, raw):
    try:
        info = read(raw)
    except CoreReject as error:
        return error.code, str(error.__cause__)
    return "OK", info.max_stack


def code_section(*bodies, suffix=b""):
    return section(10, u(len(bodies)) + b"".join(u(len(body)) + body for body in bodies) + suffix)


def module_variants():
    """Fixed Wasm bodies for comparing both paths and the previous parser."""
    header = module_header(1)

    def wrap(ops):
        return header + code_section(b"\x00" + ops + b"\x0b")

    for op in range(256):
        # The same bytes can create a syntax, encoding, or type error.
        for prefix in (b"", DROP, b"\x41\x81\x00" + DROP):
            yield wrap(prefix + bytes([op]) + b"\x00\x00")
    arms = (b"\x01", DROP, I32, I32 + DROP, b"\x00" + DROP, b"\x0c\x01",
            b"\x02\x40\x0c\x02\x0b", b"\x03\x40\x0c\x03\x0b")
    for before, then, other, after in product((b"", I32, b"\x00", b"\x42\x00"), arms, arms, (b"", DROP)):
        yield wrap(before + I32 + b"\x04\x40" + then + b"\x05" + other + b"\x0b" + after)


class FunctionChecks(unittest.TestCase):
    def test_instruction_and_control_variants(self):
        for index, body in enumerate(module_variants()):
            raw = artifact(body)
            self.assertEqual(verdict(check_artifact, raw), verdict(validate_artifact, raw), index)

    def compare(self, raw, expected, message=None):
        full = verdict(validate_artifact, raw)
        self.assertEqual(full[0], expected)
        if message is not None:
            self.assertEqual(full[1], message)
        self.assertEqual(verdict(check_artifact, raw), full)
        rows = list(baseline.query_limits(raw, b"", [{}, LIMITS, LIMITS]))
        answer = LIMITS if expected == "OK" else expected
        self.assertEqual(rows, ["INVALID_LIMITS", answer, answer])

    def test_existing_envelopes(self):
        for name in VECTORS:
            with self.subTest(name=name):
                raw = fixture(name)[0]
                self.assertEqual(verdict(check_artifact, raw), verdict(validate_artifact, raw))

    def test_noncanonical_lengths_locals_and_immediates(self):
        header = module_header(1)
        empty = b"\x00\x0b"
        for code in (
            b"\x0a\x84\x00\x01\x02" + empty,             # section size
            section(10, b"\x81\x00\x02" + empty),       # function count
            section(10, b"\x01\x82\x00" + empty),       # body size
            code_section(b"\x80\x00\x0b"),               # local group count
            code_section(b"\x01\x00\x7f\x0b"),           # no actual locals
            code_section(b"\x02\x01\x7e\x01\x7e\x0b"),   # adjacent groups
        ):
            with self.subTest(code=code):
                self.compare(artifact(header + code), ENC, "noncanonical module encoding")
        for ops in (
            b"\x41\x80\x00" + DROP, b"\x42\xff\x7f" + DROP,
            b"\x10\x85\x00", I32 + b"\x28\x00\x80\x00" + DROP,
            I32 + b"\x04\x40\x01\x05\x0b",
        ):
            with self.subTest(ops=ops):
                self.compare(make_artifact(ops), ENC, "noncanonical module encoding")

    def test_syntax_precedes_encoding_then_first_type_then_arity_and_gas(self):
        bad_encoding = b"\x41\x80\x00" + DROP
        bad_types = I32 * 4097
        for seqs, code, message in (
            ((DROP, bad_types), INV, "operand underflow"),
            ((bad_types, DROP), LIM, "operand stack cap"),
            ((DROP, bad_encoding), ENC, "noncanonical module encoding"),
            ((DROP + bad_encoding,), ENC, "noncanonical module encoding"),
            ((DROP, bad_encoding, b"\x43"), UNS, "opcode outside stats slice: 0x43"),
            ((bad_encoding, b"\x28\x04\x00"), INV, "alignment"),
            ((DROP + b"\x43",), UNS, "opcode outside stats slice: 0x43"),
        ):
            with self.subTest(lengths=list(map(len, seqs)), reason=message):
                raw = make_artifact(*seqs)
                self.compare(raw, code, message)
                invalid_arity = codec.encode(dict(codec.decode(raw), input_arity=2**32))
                self.assertEqual(list(baseline.query_limits(invalid_arity, b"", [dict(LIMITS, gas_limit=0)])),
                                 [code])
        self.compare(artifact(module_header(2) + code_section(b"\x00\x1a\x0b", b"\x00\x41")), ENC, "truncated")
        self.compare(artifact(module_header(1) + code_section(b"\x00\x1a\x0b", suffix=b"x")), ENC, "trailing bytes")
        custom = section(0, text("name"))
        self.compare(artifact(module_header(1) + code_section(b"\x00\x43\x0b") + custom), UNS)

    def test_control_frames_local_types_and_forward_calls(self):
        for ops, expected, height in (
            (I32 + b"\x04\x40\x00\x1a\x05\x01\x0b", "OK", 1),
            (I32 + b"\x04\x40\x00\x05\x1a\x0b", INV, "operand underflow"),
            (I32 + b"\x02\x40\x1a\x0b", INV, "operand underflow"),
            (b"\x00\x02\x40\x01\x0b" + DROP, "OK", 0),
            (b"\x02\x40\x03\x40\x0c\x02\x0b\x0b", "OK", 0),
            (b"\x02\x40\x03\x40\x0c\x03\x0b\x0b", INV, "branch depth"),
            (b"\x02\x40" * 129 + b"\x0b" * 129, LIM, "slice control nesting"),
        ):
            with self.subTest(ops=ops[:16]):
                self.compare(make_artifact(ops), expected, height)
        m = artifact_module()
        # The second function takes i32 and calls itself. Only check its types.
        m.code[1] = ([], [dict(op=0x20, args=[0]), dict(op=0x10, args=[m.run + 1])])
        self.compare(program(m, [(0x41, 12), (0x10, m.run + 1)]), "OK", 1)
        self.compare(program(m, [(0x42, 12), (0x10, m.run + 1)]), INV, "operand type")
        self.compare(make_artifact(b"", b"\x20\x00"), INV, "local index")
        self.compare(make_artifact(b"", b"\x10\x07"), INV, "call index")

    def test_check_only_entry_points_visit_each_body_once_including_nested_sequences(self):
        raw = workload("nested")
        original = wasm.decode_seq
        depths = []

        def observe(reader, depth=0, *, visit=None):
            self.assertIsNotNone(visit)
            depths.append(depth)
            nodes, end = original(reader, depth, visit=visit)
            self.assertIsNone(nodes)
            return nodes, end

        with (patch.object(wasm, "decode_seq", observe),
              patch.object(wasm.Module, "__init__", side_effect=AssertionError("unexpected tree"))):
            baseline.ask(raw, b"", LIMITS)
            low = dict(LIMITS, gas_limit=0)
            self.assertEqual(codec.decode(baseline.describe_reuse(raw, b"", low))["limits"], low)
            self.assertEqual(list(baseline.query_limits(raw, b"", [LIMITS] * 4)), [LIMITS] * 4)
        self.assertEqual(depths, list(range(129)) * 3)

    @unittest.skipUnless(sys.implementation.name == "cpython", "observes immediate reference release")
    def test_previous_function_is_released_even_after_deferred_type_failure(self):
        original, create = wasm.ModuleCheck._check_body, wasm._FunctionTypes
        seen = []

        def observe(module, code, index):
            self.assertTrue(all(ref() is None for ref in seen))
            return original(module, code, index)

        def remember(*args):
            types = create(*args)
            seen.append(weakref.ref(types))
            return types

        many = workload("thirty-two")
        failure = make_artifact(DROP, b"\x01")
        enabled = gc.isenabled()
        gc.disable()
        try:
            with (patch.object(wasm, "_FunctionTypes", remember),
                  patch.object(wasm.ModuleCheck, "_check_body", observe)):
                checked = check_artifact(many)
                self.assertFalse(hasattr(checked, "code"))
                self.assertEqual(len(seen), 32)
                self.assertTrue(all(ref() is None for ref in seen))
                seen.clear()
                self.assertEqual(verdict(check_artifact, failure), (INV, "operand underflow"))
                self.assertEqual(len(seen), 1)
                self.assertIsNone(seen[0]())
        finally:
            if enabled:
                gc.enable()

    def test_maximum_locals_and_one_extra(self):
        for case in ("locals", "alternating"):
            raw = workload(case)
            self.compare(raw, "OK", 1)
            self.assertEqual(validate_artifact(raw).canonical(), codec.decode(raw)["body"])
        too_many = b"\x01" + u(baseline.SUPPORT["locals_max"] + 1) + b"\x7f\x0b"
        self.compare(artifact(module_header(1) + code_section(too_many)), LIM, "slice count limit")

    def test_function_and_artifact_byte_limits(self):
        maximum = baseline.SUPPORT["function_bytes_max"]
        self.assertEqual(list(baseline.query_limits(workload("function-limit"), b"", [LIMITS])), [LIMITS])
        above = make_artifact(b"\x01" * (maximum - 1))
        self.compare(above, LIM, "slice count limit")
        largest = workload("artifact-limit")
        self.assertEqual(len(largest), baseline.SUPPORT["artifact_bytes_max"])
        self.assertEqual(list(baseline.query_limits(largest, b"", [LIMITS])), [LIMITS])
        self.assertEqual(list(baseline.query_limits(largest + b"x", b"", [LIMITS])), [LIM])

    def test_host_exception_inside_types_is_not_a_protocol_rejection(self):
        raw = make_artifact(b"\x01")
        with patch.object(wasm._FunctionTypes, "accept", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                next(baseline.query_limits(raw, b"", [LIMITS]))


if __name__ == "__main__":
    unittest.main()
