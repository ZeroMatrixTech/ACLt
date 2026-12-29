# SPDX-License-Identifier: Apache-2.0
"""Differential checks for #122 in-memory meter compression."""

from array import array
from bisect import bisect_right
from itertools import accumulate
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from baseline import RULE, ask, solve
from cases import encode
from dualhost import fixture
from job import analyze_stats_root
import meter_blocks
from meter_blocks import BLOCK, compact_column, first_above, storage_bytes, value_at
from recorded_resources import from_trusted_outcome, record_execution
from runtime import Runner
from test_baseline import fixture as vector
from tools.verification_profile import codec


class BlockChecks(unittest.TestCase):
    def compare(self, values):
        raw = array("I", values)
        pages = compact_column(raw)
        self.assertLessEqual(storage_bytes(pages), raw.itemsize * len(raw))
        self.assertEqual([value_at(pages, i) for i in range(len(raw))], list(raw))
        for cap in {0, 50000000, *raw, *(value - 1 for value in raw if value)}:
            pos = bisect_right(raw, cap)
            expected = (pos, raw[pos - 1] if pos else 0) if pos < len(raw) else None
            self.assertEqual(first_above(pages, cap), expected, cap)

    def test_partial_exact_and_mixed_blocks(self):
        rng = random.Random(122)
        for length in (0, 1, 5, BLOCK - 1, BLOCK, BLOCK + 1, 2 * BLOCK, 3 * BLOCK + 1):
            with self.subTest(length=length):
                self.compare(accumulate(rng.choice((1, 2, 3, 4, 8, 17)) for _ in range(length)))

    def test_repeated_sizes_and_huge_unpaid_attempt(self):
        self.compare([0] * BLOCK + [8] * (2 * BLOCK) + [16])
        # u32 maximum write length, attempted after instantiation and two constants.
        self.compare([8192, 8193, 8194, 536879122])

    def test_query_only_inflates_the_selected_block(self):
        pages = compact_column(range(8192, 8192 + 12 * BLOCK))
        with patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate:
            self.assertIsNone(first_above(pages, 50000000))
            self.assertEqual(inflate.call_count, 0)
            cap = 8192 + 10 * BLOCK - 1
            self.assertEqual(first_above(pages, cap), (10 * BLOCK, cap))
            self.assertEqual(inflate.call_count, 1)
            self.assertEqual(value_at(pages, 10 * BLOCK), cap + 1)
            self.assertEqual(inflate.call_count, 2)


class RecordChecks(unittest.TestCase):
    def test_convert_without_replay_or_supplementing_a_terminal_record(self):
        args = fixture()
        raw = record_execution(*args, compact=False)
        brief = from_trusted_outcome(*args, raw.outcome, rule=RULE)
        original = raw.meter_bytes()
        with patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")):
            saved = raw.compact()
            self.assertIs(saved.compact(), saved)
            self.assertEqual(raw.meter_bytes(), original)
            self.assertLess(saved.meter_bytes(), original)
            self.assertEqual(saved.outcome, raw.outcome)
            self.assertIsNone(brief.meter_bytes())
            self.assertIs(brief.compact(), brief)
            artifact, data, limits = args
            target = dict(limits, gas_limit=9409, output_limit=143)
            self.assertIsNone(brief.predict(artifact, data, target))
            self.assertEqual(saved.predict(artifact, data, target),
                             raw.predict(artifact, data, target))

    def test_tiny_records_keep_raw_storage_if_compression_would_expand(self):
        for name in ("empty", "multiply", "divzero"):
            with self.subTest(name=name):
                args = vector(name)
                raw = record_execution(*args, compact=False)
                saved = record_execution(*args)
                self.assertEqual(raw.outcome, saved.outcome)
                self.assertLessEqual(saved.meter_bytes(), raw.meter_bytes())
                self.assertEqual(saved.predict(*args), raw.outcome)

    def test_metered_solves_do_not_duplicate_the_host_log(self):
        artifact, data, limits = fixture()
        observed = []
        run = Runner.run

        def inspect(runner):
            result = run(runner)
            observed.append(runner.host.trace)
            return result

        with patch.object(Runner, "run", inspect):
            reference = solve(ask(artifact, data, limits), artifact, data)
            for compact in (False, True):
                saved = record_execution(artifact, data, limits, compact=compact)
                self.assertEqual(saved.outcome, reference.outcome)
        self.assertEqual(sum(call["name"] == "output_write" for call in observed[0]), 18)
        self.assertEqual(observed[1:], [None, None])

    def test_long_stats_output_and_meter_boundaries(self):
        artifact, _, limits = fixture()
        data = encode(1, [0] * 1000)
        raw = record_execution(artifact, data, limits, compact=False)
        full = record_execution(artifact, data, limits)
        copied = raw.compact()
        self.assertEqual(full.outcome, raw.outcome)
        self.assertEqual(copied.meter_bytes(), full.meter_bytes())
        self.assertLess(full.meter_bytes(), raw.meter_bytes())
        source = raw._meter
        self.assertEqual(len(source.output_sizes), 6000)
        self.assertGreater(len(source.charges), 100 * BLOCK)
        targets = set()
        for start in range(BLOCK, len(source.output_sizes), BLOCK):
            for i in (start - 1, start):
                for gas in (source.output_gas[i] - 1, source.output_gas[i]):
                    for size in (source.output_sizes[i] - 1, source.output_sizes[i]):
                        targets.add((gas, size))
        # Also exercise a complete block early, in the middle and near the end.
        for start in (BLOCK, 80 * BLOCK, 157 * BLOCK):
            for gas in (source.charges[start] - 1, source.charges[start]):
                targets.add((gas, limits["output_limit"]))
        with patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")):
            for gas, size in sorted(targets):
                with self.subTest(gas=gas, size=size):
                    args = artifact, data, dict(limits, gas_limit=gas, output_limit=size)
                    reference = analyze_stats_root(*args).candidate()
                    self.assertIsNotNone(reference)
                    for item in raw, copied, full:
                        self.assertEqual(item.predict(*args), reference)


if __name__ == "__main__":
    unittest.main()
