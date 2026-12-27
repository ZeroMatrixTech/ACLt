# SPDX-License-Identifier: Apache-2.0
"""Bounded host hex decoding with bytes.fromhex syntax and original errors (#122)."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline import RULE
from general_vm import artifact_module, program
import recorded_resources as records
from runtime import load_candidate
from tools.verification_profile import codec


class ObservedText(str):
    """Record which parts of the source receive bulk character counts."""

    def __init__(self, value):
        self.counts = []

    def count(self, sub, start=0, end=None):
        self.counts.append((sub, start, len(self) if end is None else end))
        return super().count(sub, start, end)

    def counts_at(self, position):
        return [c for c, start, end in self.counts if start <= position < end]


class HostHex(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = bytes(range(256)) * 512
        n = len(cls.data)
        read = [(0x41, 0), (0x42, 0), (0x41, 0), (0x41, n), (0x10, 2)]
        write = [(0x41, 0), (0x41, n), (0x10, 3)]
        cls.raw = program(artifact_module(), read + write)
        cls.limits = dict(gas_limit=50000000, output_limit=n, call_depth_limit=1, memory_pages_limit=2)
        runner = load_candidate(cls.raw, [cls.data], **cls.limits)
        cls.result = runner.run()
        cls.trace = runner.host.trace
        cls.outcome = records.record_execution(cls.raw, cls.data, cls.limits).outcome

    def test_fromhex_syntax_at_every_short_split(self):
        symbols = [chr(i) for i in range(128)] + ["\x85", "\xa0", "\u2003", "Ｆ", "\ud800", "🙂"]
        texts = ["", " ", " \t\r\n\v\f", "a", "aB", "aBc", "0 f", " 00\tFF \n11\r22\v33\f44 "]
        for c in symbols:
            texts.extend((c + "ab", "a" + c + "b", "ab" + c + "01", "ab" + c))
        for width in range(1, 9):
            with patch.object(records, "_HEX_CHARS", width):
                for text in texts:
                    try:
                        expected = bytes.fromhex(text)
                    except ValueError:
                        for tail_first in (False, True):
                            with self.assertRaisesRegex(codec.CodecError, "^invalid output hex$", msg=(width, text)):
                                list(records._hex_chunks(text, tail_first=tail_first))
                    else:
                        for tail_first in (False, True):
                            actual = b"".join(records._hex_chunks(text, tail_first=tail_first))
                            self.assertEqual(actual, expected, (width, text))
                        size = len(expected)
                        for cap in {0, max(0, size - 1), size, size + 1}:
                            upper = records._hex_size_bound(text, cap)
                            self.assertLessEqual(size, upper)
                            self.assertLessEqual(upper, max(size, cap))

    def test_actual_report_with_offset_pairs_and_long_whitespace(self):
        text = self.result["output_hex"]
        self.assertEqual(bytes.fromhex(text), self.data)
        for spaced in (" " + text.upper(), self.data.hex(" "), " " * (records._HEX_CHARS + 1) + text,
                       " \t" + text[:4] + "\v\f\r\n" + text[4:] + " "):
            report = dict(status="TASK_OUTCOME", result=dict(self.result, output_hex=spaced),
                          host_trace=self.trace)
            saved = records.from_trusted_host_report(self.raw, self.data, self.limits, report, rule=RULE)
            self.assertEqual(saved.outcome, self.outcome)
            tight = dict(self.limits, output_limit=len(self.data) - 1)
            self.assertEqual(saved.predict(self.raw, self.data, tight),
                             codec.encode(dict(outcome=records.OUTPUT, gas_used=self.trace[-1]["gas_used"])))

    def test_bad_hex_at_or_after_cut_precedes_bad_gas_output_and_trace(self):
        text = self.result["output_hex"]
        cut = records._HEX_CHARS
        caps = dict(self.limits, output_limit=1)
        for broken in (text[:cut - 1] + " " + text[cut - 1:], text[:cut] + "g" + text[cut + 1:],
                       text[:-1], text[:-1] + "z", text + "\xa0"):
            result = dict(self.result, output_hex=broken, gas_used=True)
            report = dict(status="TASK_OUTCOME", result=result, host_trace=None)
            with self.assertRaisesRegex(codec.CodecError, "^invalid output hex$"):
                records.from_trusted_host_report(self.raw, self.data, caps, report, rule=RULE)
        for used, reason in ((True, "uint64"), (8191, "invalid recorded gas"),
                             (self.result["gas_used"], "invalid output")):
            report = dict(status="TASK_OUTCOME", result=dict(self.result, gas_used=used), host_trace=None)
            with self.assertRaisesRegex(codec.CodecError, reason):
                records.from_trusted_host_report(self.raw, self.data, caps, report, rule=RULE)

    def test_preflight_stops_when_the_remaining_text_must_fit(self):
        text = self.result["output_hex"]
        cap = len(self.data)
        padded = " \t\n" + text
        with patch.object(records, "_hex_chunk", wraps=records._hex_chunk) as decode:
            self.assertEqual(records._hex_size_bound(text, cap), cap)
            decode.assert_not_called()
            self.assertEqual(records._hex_size_bound(padded, cap), cap)
            decode.assert_called_once_with(padded, 0)
        # A suffix skipped by the preflight is still checked during the write.
        result = dict(self.result, output_hex=padded[:-1] + "z", gas_used=True)
        with self.assertRaisesRegex(codec.CodecError, "^invalid output hex$"):
            records._reported_outcome(result, self.limits)

    def assert_single_decode(self, text, data):
        caps = dict(self.limits, output_limit=len(data))
        expected = codec.encode(dict(outcome="OK", gas_used=8192, output=data))
        decode = records._hex_chunk
        consumed = 0

        def observe(source, start, *args):
            nonlocal consumed
            end, chunk = decode(source, start, *args)
            consumed += end - start
            return end, chunk

        value = dict(outcome="OK", gas_used=8192, output_hex=text)
        with patch.object(records, "_hex_chunk", observe):
            self.assertEqual(records._reported_outcome(value, caps), (expected, len(data)))
        self.assertEqual(consumed, len(text))

    def test_dense_separators_decode_each_pair_only_once(self):
        group = bytes.fromhex("00 11 22 33 44 55")
        data = group * 21846
        for label, text in (("single", data.hex(" ")), ("groups", data.hex("\t", 2)),
                            ("mixed", "00 11\t22\n33\r44\v55\f" * 21846)):
            with self.subTest(case=label):
                self.assert_single_decode(text, data)

    def test_line_layouts_decode_once_with_short_last_rows(self):
        for width, sep, newline, suffix in (
            (16, " ", "\r\n", True), (7, "\t", "\r\n", False),
            (31, " ", "\n", True), (5, "", "\r\n", True), (13, "\t", "\r", False),
        ):
            with self.subTest(width=width, sep=sep, newline=newline, suffix=suffix):
                data = self.data if width == 16 else self.data[:-1]
                text = newline.join(data[i:i + width].hex(sep) if sep else data[i:i + width].hex()
                                    for i in range(0, len(data), width))
                self.assert_single_decode(text + (newline if suffix else ""), data)

    def test_alternating_rows_skip_interior_counts_when_over(self):
        # The digits change from row to row. Only the separators repeat.
        data = self.data
        lines = []
        for i in range(0, len(data) - 47, 48):
            lines.extend((data[i:i + 12].hex(" ") + "\r\n",
                          data[i + 12:i + 32].hex(" ") + "\n",
                          data[i + 32:i + 48].hex(" ") + "\r\n"))
        text = "".join(lines) + data[len(data) // 48 * 48:].hex(" ") + "\n"
        self.assertEqual(bytes.fromhex(text), data)
        self.assert_single_decode(text, data)
        observed = ObservedText(text)
        self.assertEqual(records._hex_size_bound(observed, len(data) - 1, trace=self.trace), len(data))
        self.assertEqual(observed.counts_at(len(text) // 2), [])
        self.assertEqual(records._hex_size_bound(observed, len(data) - 1), len(data))
        counts = observed.counts_at(len(text) // 2)
        self.assertEqual(counts.count(" "), 1)
        self.assertEqual(len(counts), len(set(counts)))

    def test_change_keeps_the_checked_prefix_and_counts_the_actual_tail(self):
        group = "00 11\r\n22 33 44\n55\r\n"
        prefix = group * 8192
        tail = group * 4096
        # Keep the number of spaces but move the CRLF. A mismatch in a
        # later block must not trigger another count in the first block.
        text = prefix + "00 11\n22 33 44\r\n55\r\n" + tail
        data = bytes.fromhex(text)
        observed = ObservedText(text)
        self.assertEqual(records._hex_size_bound(observed, len(data)), len(data))
        self.assertEqual(observed.counts_at(records._HEX_CHARS // 2).count(" "), 1)
        self.assert_single_decode(text, data)
        shorter = prefix + tail + group.replace("44", "  ")
        self.assert_single_decode(shorter, bytes.fromhex(shorter))

    def test_repeated_group_cannot_hide_a_late_change(self):
        group = "00 11\r\n22 33 44\n55\r\n"
        prefix = group * 8192
        tail = group * 4096
        cap = len(bytes.fromhex(prefix + group + tail))
        limits = dict(self.limits, output_limit=cap)
        for changed in ("00 11ff22 33 44\n55\r\n", "00 11\r\n22a33b44\n55\r\n"):
            text = prefix + changed + tail
            self.assertEqual(len(changed), len(group))
            self.assertEqual(len(bytes.fromhex(text)), cap + 1)
            with (patch.object(records, "BytesIO") as buffer,
                  self.assertRaisesRegex(codec.CodecError, "^invalid output$")):
                records._reported_outcome(dict(self.result, output_hex=text), limits)
            buffer.return_value.__enter__.return_value.write.assert_not_called()
        # The same estimate can also be too high. It cannot reject a fit.
        less = prefix + group.replace("44", "  ") + tail
        data = bytes.fromhex(less)
        actual = records._reported_outcome(dict(self.result, output_hex=less),
                                           dict(limits, output_limit=cap - 1))
        expected = codec.encode(dict(outcome="OK", gas_used=self.result["gas_used"], output=data))
        self.assertEqual(actual, (expected, cap - 1))
        bad = prefix + group + tail[:-3] + "z\r\n"
        with self.assertRaisesRegex(codec.CodecError, "^invalid output hex$"):
            records._reported_outcome(dict(self.result, output_hex=bad, gas_used=True),
                                      dict(limits, output_limit=cap - 1))

    def test_extra_inline_spaces_count_once_and_resume_after_a_changed_block(self):
        for sep in (" ", "\t"):
            group = f"00{sep}11\r\n22{sep}33{sep}44\n55\r\n"
            prefix, tail = group * 8192, group * 8192
            # The middle has more separators than either end, without any
            # change in text length. Include a separate change to the CRLF.
            gap = group.replace("44", sep * 2)
            moved = group.replace("\r\n22", "\n22").replace("\n55", "\r\n55")
            for mid in (gap, gap + moved, gap + moved + gap):
                with self.subTest(sep=sep, mid=mid):
                    text = prefix + mid + tail
                    data = bytes.fromhex(text)
                    self.assert_single_decode(text, data)
                    observed = ObservedText(text)
                    self.assertEqual(records._hex_size_bound(observed, len(data)), len(data))
                    for pos in (records._HEX_CHARS // 2, len(text) - 2 * records._HEX_CHARS):
                        self.assertEqual(observed.counts_at(pos), [sep])
                    self.assertEqual(observed.counts_at(len(prefix)).count(sep), 1)
                    if moved in mid:
                        self.assertIn("\r", observed.counts_at(len(prefix)))

    def test_inserted_spaces_move_later_columns_without_rescanning_the_suffix(self):
        group = "00 11\r\n22 33 44\n55\r\n"
        prefix, suffix = group * 8192, group * 12288
        for n in (1, 2, 7, len(group) + 1):
            with self.subTest(extra=n):
                text = prefix + " " * n + suffix
                data = bytes.fromhex(text)
                self.assert_single_decode(text, data)
                observed = ObservedText(text)
                self.assertEqual(records._hex_size_bound(observed, len(data)), len(data))
                self.assertIn("\n", observed.counts_at(len(prefix)))
                self.assertEqual(observed.counts_at(len(text) - 2 * records._HEX_CHARS), [" "])

    def test_new_kinds_of_space_do_not_repeat_already_counted_gaps(self):
        for sep in (" ", "\t"):
            group = f"00{sep}11\r\n22{sep}33{sep}44\n55\r\n"
            for extra in ("  ", "\t\t", "\r\n", " \t", "\v\f"):
                for mid in (group.replace("44", extra), extra + group):
                    with self.subTest(sep=sep, mid=mid):
                        text = group * 8192 + mid + group * 12288
                        data = bytes.fromhex(text)
                        self.assert_single_decode(text, data)
                        seen = ObservedText(text)
                        self.assertEqual(records._hex_size_bound(seen, len(data)), len(data))
                        self.assertEqual(seen.counts_at(len(text) // 2).count(sep), 1)
                        self.assertEqual(records._hex_size_bound(text, len(data) - 1), len(data))

    def test_trace_lengths_only_select_preflight(self):
        group = "00 11\r\n22 33 44\n55\r\n"
        text = group * 8192 + group.replace("44", "  ") + group * 8192
        data = bytes.fromhex(text)
        limits = dict(self.limits, output_limit=len(data))
        value = dict(self.result, output_hex=text)
        expected = codec.encode(dict(outcome="OK", gas_used=value["gas_used"], output=data))
        # A trace claiming a larger write cannot reject a valid result early.
        self.assertEqual(records._reported_outcome(value, limits, trace=self.trace),
                         (expected, len(data)))
        report = dict(status="TASK_OUTCOME", result=value, host_trace=self.trace)
        with self.assertRaisesRegex(codec.CodecError, "^trace and output sizes disagree$"):
            records.from_trusted_host_report(self.raw, self.data, limits, report, rule=RULE)
        # A smaller write, missing trace or malformed row cannot let an
        # oversized body enter the buffer or change error precedence.
        tight = dict(limits, output_limit=len(data) - 1)
        small = [dict(name="output_write", args=[0, 1], gas_used=8211)]
        for trace in (small, None, [None], [dict(name="output_write", args=[0, True])], self.trace):
            with (self.subTest(trace=trace), patch.object(records, "BytesIO") as buffer,
                  self.assertRaisesRegex(codec.CodecError, "^invalid output$")):
                records._reported_outcome(value, tight, trace=trace)
            buffer.return_value.__enter__.return_value.write.assert_not_called()
            for body, error in ((text, "uint64"), (text + "z", "invalid output hex")):
                with self.assertRaisesRegex(codec.CodecError, f"^{error}$"):
                    records._reported_outcome(dict(value, output_hex=body, gas_used=True), tight, trace=trace)

    def test_line_endings_split_across_blocks(self):
        unit = "00 11 22 33\r\n"
        data = bytes.fromhex(unit) * 17
        for width in range(1, 2 * len(unit) + 1):
            with self.subTest(width=width), patch.object(records, "_HEX_CHARS", width):
                self.assert_single_decode(unit * 17, data)
                self.assertEqual(records._hex_size_bound(unit * 17, len(data) - 1), len(data))

    def test_missing_interior_crlf_adds_a_byte_without_changing_text_length(self):
        row = "00 11 22 33\r\n"
        text = row * 8192
        offset = len(row) * 4096 - 2
        changed = text[:offset] + "ff" + text[offset + 2:]
        cap = len(bytes.fromhex(text))
        self.assertEqual(len(bytes.fromhex(changed)), cap + 1)
        self.assertEqual(records._hex_size_bound(changed, cap), cap + 1)
        caps = dict(self.limits, output_limit=cap)
        with (patch.object(records, "BytesIO") as buffer,
              self.assertRaisesRegex(codec.CodecError, "^invalid output$")):
            records._reported_outcome(dict(self.result, output_hex=changed), caps)
        buffer.return_value.__enter__.return_value.write.assert_not_called()
        bad = dict(self.result, output_hex=changed[:-3] + "z\r\n", gas_used=True)
        with self.assertRaisesRegex(codec.CodecError, "^invalid output hex$"):
            records._reported_outcome(bad, caps)

    def test_guessed_line_width_cannot_decide_fit_or_rejection(self):
        prefix = "aa bb cc\r\n" * 3
        # The same text length can hide fewer or more output bytes per line.
        for suffix in ("0a    0b\r\n", "aabbccdd\r\n", "11 22\n33\t44\r\n"):
            text = prefix + suffix * 100
            data = bytes.fromhex(text)
            caps = dict(self.limits, output_limit=len(data))
            result = dict(self.result, output_hex=text)
            expected = codec.encode(dict(outcome="OK", gas_used=self.result["gas_used"], output=data))
            self.assertEqual(records._reported_outcome(result, caps), (expected, len(data)))
            with self.assertRaisesRegex(codec.CodecError, "^invalid output$"):
                records._reported_outcome(result, dict(caps, output_limit=len(data) - 1))

    def test_spaced_content_and_late_changes_are_still_checked(self):
        unit = "00 11\t22\n33\r44\v55\f"
        text = unit * 8192
        cap = dict(self.limits, output_limit=len(bytes.fromhex(text)))
        # Two expected gaps disappear in the final group, adding one byte.
        changed = text[:-len(unit)] + "00aa11" + unit[6:]
        self.assertEqual(len(bytes.fromhex(changed)), cap["output_limit"] + 1)
        self.assertEqual(records._hex_size_bound(changed, cap["output_limit"]), cap["output_limit"] + 1)
        with self.assertRaisesRegex(codec.CodecError, "^invalid output$"):
            records._reported_outcome(dict(self.result, output_hex=changed), cap)
        for bad in (text[:-1] + "\x1c", text[:-1] + "\u2003", text[:-2] + "z\f",
                    text[:-2] + " \f", text[:-1] + "\ud800"):
            value = dict(self.result, output_hex=bad, gas_used=True)
            with self.assertRaisesRegex(codec.CodecError, "^invalid output hex$"):
                records._reported_outcome(value, cap)

    def test_fit_does_not_buffer_the_prefix_before_checking_the_last_block(self):
        value = self.data.hex(" ")
        for distance in (1, 2, records._HEX_CHARS // 2):
            pos = len(value) - distance
            bad = value[:pos] + "z" + value[pos + 1:]
            result = dict(self.result, output_hex=bad)
            with (self.subTest(pos=pos), patch.object(records, "BytesIO") as buffer,
                  self.assertRaisesRegex(codec.CodecError, "^invalid output hex$")):
                records._reported_outcome(result, self.limits)
            buffer.return_value.__enter__.return_value.write.assert_not_called()

    def test_irregular_gaps_can_still_fit_the_exact_budget(self):
        text = self.result["output_hex"]
        # The first gap is much wider than later gaps. A fixed-spacing
        # shortcut cannot establish a fit, but the complete text is valid.
        lines = [text[i:i + 32] for i in range(0, len(text), 32)]
        for spaced in (text[:2] + " " + text[2:66] + " " + self.data[33:].hex(" "),
                       "\r\n".join(lines), " \t".join(lines)):
            report = dict(status="TASK_OUTCOME", result=dict(self.result, output_hex=spaced),
                          host_trace=self.trace)
            saved = records.from_trusted_host_report(self.raw, self.data, self.limits, report, rule=RULE)
            self.assertEqual(saved.outcome, self.outcome)

    def test_over_limit_never_buffers_a_spaced_prefix(self):
        class NoOutput(records.BytesIO):
            def write(self, data):
                if data:
                    raise AssertionError("buffered bytes from an oversized report")
                return super().write(data)

        text = self.result["output_hex"]
        tight = dict(self.limits, output_limit=len(self.data) - 1)
        spaces = " \t\n\r\v\f"
        samples = [c + text for c in spaces]
        samples.extend((text + "\f", self.data.hex(" "), spaces * records._HEX_CHARS + text,
                        text[:2] + spaces + text[2:] + "\r\n"))
        lines = [self.data[i:i + 16].hex(" ") for i in range(0, len(self.data), 16)]
        samples.extend(("\r\n".join(lines) + "\r\n", "\n".join(lines),
                        "\r\n".join(lines[:-1]) + "\n" + lines[-1]))
        for index, value in enumerate(samples):
            with self.subTest(sample=index):
                report = dict(status="TASK_OUTCOME", result=dict(self.result, output_hex=value),
                              host_trace=self.trace)
                saved = records.from_trusted_host_report(self.raw, self.data, self.limits, report, rule=RULE)
                self.assertEqual(saved.outcome, self.outcome)
                with patch.object(records, "BytesIO", NoOutput), self.assertRaisesRegex(
                        codec.CodecError, "^invalid output$"):
                    records.from_trusted_host_report(self.raw, self.data, tight, report, rule=RULE)

    def test_spaced_overflow_still_checks_the_tail_and_gas_before_output(self):
        text = " \t" + self.data.hex(" ") + "\r\n"
        tight = dict(self.limits, output_limit=len(self.data) - 1)
        for value, gas, reason in (
            (text + "0", True, "invalid output hex"),
            (text + "0 f", True, "invalid output hex"),
            (text + "\xa0", True, "invalid output hex"),
            (text, True, "uint64"),
            (text, 8191, "invalid recorded gas"),
            (text, self.result["gas_used"], "invalid output"),
        ):
            result = dict(self.result, output_hex=value, gas_used=gas)
            report = dict(status="TASK_OUTCOME", result=result, host_trace=None)
            with self.assertRaisesRegex(codec.CodecError, reason):
                records.from_trusted_host_report(self.raw, self.data, tight, report, rule=RULE)

    def test_whitespace_shortens_the_reserved_cbor_header(self):
        for size in (0, 23, 255, 65535):
            with self.subTest(size=size):
                data = (bytes(range(256)) * (size // 256 + 1))[:size]
                text = " " * 48 + data.hex()
                result = dict(self.result, output_hex=text)
                raw, count = records._reported_outcome(result, self.limits)
                expected = codec.encode(dict(outcome="OK", output=data, gas_used=self.result["gas_used"]))
                self.assertEqual((raw, count), (expected, size))

    def test_chunks_are_bounded_and_lazy(self):
        cut = records._HEX_CHARS
        prefix = " " + "af" * (cut // 2)
        chunks = records._hex_chunks(prefix + "01" * cut + "z")
        self.assertEqual(next(chunks), bytes.fromhex(prefix))
        self.assertEqual(next(chunks), b"\x01" * (cut // 2))
        self.assertEqual(next(chunks), b"\x01" * (cut // 2))
        with self.assertRaisesRegex(codec.CodecError, "^invalid output hex$"):
            next(chunks)

    def test_empty_and_whitespace_only_output_have_the_same_wire(self):
        caps = dict(self.limits, output_limit=0)
        expected = codec.encode(dict(outcome="OK", gas_used=8192, output=b""))
        for text in ("", " \t\r\n\v\f" * records._HEX_CHARS):
            value = dict(outcome="OK", gas_used=8192, output_hex=text)
            self.assertEqual(records._reported_outcome(value, caps), (expected, 0))


if __name__ == "__main__":
    unittest.main()
