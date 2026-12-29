# SPDX-License-Identifier: Apache-2.0
"""Canonical fragment comparison against the materialized CBOR encoder."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tools.verification_profile import codec as c


class CheckedDecoding(unittest.TestCase):
    def compare(self, raw):
        try:
            expected = c.decode(raw)
            c.need(c.encode(expected) == raw)
        except c.CodecError:
            with self.assertRaises(c.CodecError):
                c.decode_checked(raw)
            return
        actual = c.decode_checked(raw)
        self.assertEqual(c.encode(actual), raw)
        self.assertEqual(actual, expected)

    def test_existing_wire_vectors_without_schema_interpretation(self):
        path = Path(__file__).parent / "codec/vectors.json"
        for row in json.loads(path.read_text())["vectors"]:
            with self.subTest(case=row["id"]):
                self.compare(bytes.fromhex(row["cbor_hex"]))

    def test_headers_scalars_and_nested_values(self):
        for size in (0, 1, 23, 24, 255, 256, 65535, 65536, 2**20 + 1):
            with self.subTest(size=size):
                self.compare(c.encode([size, -size - 1, b"x" * size, "x" * size]))
        self.compare(c.encode({-1: [False, True], 0: -(2**63), 24: 2**64 - 1,
                               "aa": "中", "z": "é", "": [[], {}, b"", ""]}))
        value = [2**32 - 1, 2**32]
        for _ in range(64):
            value = [value]
        self.compare(c.encode(value))
        self.compare(c.encode({i: [i, b"x"] for i in range(256)}))

    def test_reader_rejections_remain_in_force(self):
        for raw in (
            b"", b"\x18\x01", b"\x58\x01x", b"\x78\x01x", b"\x98\x00", b"\xb8\x00",
            b"\x9f\xff", b"\x5f\xff", b"\xc0\x00", b"\xf6", b"\xf9\x00\x00",
            b"\x62\xc0\xaf", b"\x63e\xcc\x81", b"\x3b\x80" + bytes(7),
            b"\xa2\x00\x00\x00\x01", b"\xa2\x62aa\x00\x61z\x01",
            b"\xa1\xf5\x00", b"\xa1\x41x\x00", b"\x00\x00", b"\x5a\xff\xff\xff\xff",
            bytearray(b"\x40"), memoryview(b"\x40"),
        ):
            with self.subTest(raw=raw), self.assertRaises(c.CodecError):
                c.decode_checked(raw, view_key="body")

    def test_view_targets_only_the_selected_top_level_byte_string(self):
        value = {"body": b"\x00\xff", "other": b"", "nested": [{"body": b"x"}]}
        raw = c.encode(value)
        self.assertIs(type(c.decode(raw)["body"]), bytes)
        self.assertIs(type(c.decode_checked(raw)["body"]), bytes)
        checked = c.decode_checked(raw, view_key="body")
        view = checked["body"]
        self.assertIs(type(view), memoryview)
        self.assertIs(view.obj, raw)
        self.assertTrue(view.readonly)
        self.assertEqual(view, value["body"])
        self.assertIs(type(checked["other"]), bytes)
        self.assertIs(type(checked["nested"][0]["body"]), bytes)
        self.assertIs(type(c.decode_checked(c.encode({0: b""}), view_key=0)[0]), memoryview)
        for different in ("text", [b"x"], {"body": b"x"}, 23, False):
            embedded = c.encode({"body": different})
            self.assertEqual(c.encode(c.decode_checked(embedded, view_key="body")), embedded)
        with self.assertRaises(c.CodecError):
            c.decode_checked(raw, view_key=True)

    def test_byte_string_header_and_payload_are_separate_fragments(self):
        raw = c.encode({"body": b"x" * 65536})
        pieces = []
        decoded = c.decode_checked(raw, view_key="body")
        c._emit_decoded(decoded, pieces.append)
        self.assertEqual(pieces[:3], [b"\xa1", b"\x64body", b"\x5a\x00\x01\x00\x00"])
        self.assertIs(pieces[3], decoded["body"])
        self.assertEqual(len(pieces), 4)

    def test_mismatch_and_unconsumed_suffix_even_if_decoding_returned_a_value(self):
        body = b"x" * 65537
        raw = c.encode({"body": body, "tail": [False, 1]})
        for i in (0, len(body) // 2, len(body) - 1):
            other = body[:i] + b"y" + body[i + 1:]
            decoded = {"body": memoryview(other), "tail": [False, 1]}
            with self.subTest(i=i), patch.object(c, "_decode", return_value=decoded):
                with self.assertRaisesRegex(c.CodecError, "encoding mismatch"):
                    c.decode_checked(raw, view_key="body")
        with patch.object(c, "_decode", return_value=c.decode(raw)):
            for bad in (raw[:-1], raw[:-1] + b"\x02", raw + b"\x00"):
                with self.subTest(size=len(bad)), self.assertRaises(c.CodecError):
                    c.decode_checked(bad)


if __name__ == "__main__":
    unittest.main()
