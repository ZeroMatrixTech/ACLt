# SPDX-License-Identifier: Apache-2.0
"""Bounded reuse of decoded meter readings in one #122 iterator."""

from array import array
from bisect import bisect_right
from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dualhost import fixture
from cases import encode
import meter_blocks
from meter_blocks import BLOCK, BlockCache, compact_column, first_above, value_at
import recorded_resources
from recorded_resources import record_execution
from runtime import Runner


class CacheChecks(unittest.TestCase):
    def check_bytes(self, cache):
        actual = sum(memoryview(v).nbytes for v in cache._recent.values())
        self.assertEqual(cache.resident_bytes, actual)
        self.assertLessEqual(actual, cache.limit)

    def test_hits_refresh_recency_and_only_revisits_expand(self):
        pages = compact_column(range(3 * BLOCK))
        for budget, misses, expansions in ((8191, 6, 0), (8192, 4, 1), (12288, 3, 2)):
            cache = BlockCache(budget)
            with (patch.object(meter_blocks, "_expand", wraps=meter_blocks._expand) as expand,
                  patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate):
                for block in (0, 1, 0, 2, 0, 1):
                    index = block * BLOCK + 17
                    self.assertEqual(value_at(pages, index, cache), index)
                    self.check_bytes(cache)
                self.assertEqual(inflate.call_count, misses)
                self.assertEqual(expand.call_count, expansions)

    def test_short_tail_survives_oversized_and_raw_pages(self):
        pages = compact_column(range(BLOCK + 880))
        raw_tail = compact_column(range(BLOCK + 1))
        self.assertIsInstance(raw_tail[-1], array)
        for budget, expected in ((0, 3), (3519, 3), (3520, 2)):
            cache = BlockCache(budget)
            with patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate:
                for source, i in ((pages, BLOCK + 879), (pages, 0), (raw_tail, BLOCK), (pages, BLOCK)):
                    self.assertEqual(value_at(source, i, cache), i)
                    self.check_bytes(cache)
                self.assertEqual(inflate.call_count, expected)
                self.assertEqual(cache.resident_bytes, 3520 if budget == 3520 else 0)

    def test_one_full_block_can_displace_several_partial_blocks(self):
        cache = BlockCache(4096)
        for start in range(0, BLOCK, 128):
            short = compact_column(range(start, start + 128))
            self.assertEqual(value_at(short, 19, cache), start + 19)
            self.check_bytes(cache)
        self.assertEqual(len(cache._recent), 8)
        full = compact_column(range(BLOCK))
        self.assertEqual(first_above(full, 17, cache), (18, 17))
        self.assertEqual(len(cache._recent), 1)
        self.assertEqual(cache.resident_bytes, 4096)
        self.check_bytes(cache)

    def test_equal_ends_do_not_alias_and_repeated_values_cross_blocks(self):
        columns = [array("I", [n] * (BLOCK - 1) + [8] * (2 * BLOCK + 1) + [536879122])
                   for n in (0, 1)]
        pages = [compact_column(c) for c in columns]
        for budget in (0, 4095, 4096, 8192, 24576):
            cache = BlockCache(budget)
            for cap in (8, 0, 1, 7, 536879121, 536879122):
                for raw, packed in zip(columns, pages, strict=True):
                    i = bisect_right(raw, cap)
                    expected = None if i == len(raw) else (i, raw[i - 1] if i else 0)
                    self.assertEqual(first_above(packed, cap, cache), expected)
                    self.assertEqual(value_at(packed, 0, cache), raw[0])
                    self.assertEqual(value_at(packed, BLOCK, cache), 8)
                    self.check_bytes(cache)


class BatchCacheChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.artifact = fixture()[0]
        cls.data = encode(1, [0] * 1000)
        cls.full = dict(gas_limit=50000000, output_limit=48000, call_depth_limit=1, memory_pages_limit=2)
        cls.raw = record_execution(cls.artifact, cls.data, cls.full, compact=False)
        cls.saved = cls.raw.compact()

    def batch(self, targets, budget):
        return self.saved.predict_many(self.artifact, self.data, targets, decoded_cache_bytes=budget)

    def test_invalid_budget_precedes_consumption_and_never_becomes_a_task_error(self):
        for bad in (-1, True, False, 1.0, "0"):
            rows = iter([self.full])
            with self.assertRaisesRegex(ValueError, "decoded_cache_bytes"):
                next(self.batch(rows, bad))
            self.assertIs(next(rows), self.full)
        self.assertEqual(list(self.batch([], 0)), [])
        self.assertEqual(next(self.batch([self.full], 2**64)).outcome, self.raw.outcome)

    def test_three_columns_share_one_limit_and_recover_after_eviction(self):
        # Gas runs out before the selected write. Each query visits three columns.
        targets = [dict(self.full, gas_limit=self.raw._meter.charges[i * BLOCK + 42],
                        output_limit=8192 * i + 4096) for i in (0, 0, 1, 0, 1, 2, 0)]
        expected = list(self.raw.predict_many(self.artifact, self.data, targets))
        for budget, count in ((12287, 21), (12288, 18), (24576, 12), (36864, 9)):
            with patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate:
                self.assertEqual(list(self.batch(targets, budget)), expected)
                self.assertEqual(inflate.call_count, count, budget)

    def test_all_charge_blocks_forward_and_back_under_pressure(self):
        charges = self.raw._meter.charges
        targets = [dict(self.full, gas_limit=charges[i]) for i in range(0, len(charges) - 1, BLOCK)]
        targets.extend(reversed(targets.copy()))
        expected = list(self.raw.predict_many(self.artifact, self.data, targets))
        for budget in (0, 4095, 4096, 12288):
            self.assertEqual(list(self.batch(iter(targets), budget)), expected)

    def test_working_set_boundary_preserves_order_and_rejections(self):
        targets = [dict(self.full, output_limit=n) for n in range(0, 48000, 375)]
        random.Random(122).shuffle(targets)
        targets.insert(4, {})
        targets.append(dict(self.full, gas_limit=0))
        expected = list(self.raw.predict_many(self.artifact, self.data, targets))
        with patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")):
            for budget in (0, 4096, 8192, 16384, 32768, 47999, 48000):
                with patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate:
                    self.assertEqual(list(self.batch(iter(targets), budget)), expected)
                    if budget == 48000:
                        self.assertEqual(inflate.call_count, 12)
                    else:
                        self.assertGreater(inflate.call_count, 12)
            with patch.object(meter_blocks, "_deltas", side_effect=AssertionError("unexpected read")):
                batch = self.saved.predict_many(self.artifact, self.data + b"x", targets,
                                                decoded_cache_bytes=48000)
                self.assertEqual({row.status for row in batch}, {"UNKNOWN", "REJECTED"})

    def test_batch_isolation_and_release_even_on_early_exit(self):
        active = []

        def observe(budget):
            cache = BlockCache(budget)
            active.append(cache)
            return cache

        target = dict(self.full, output_limit=143)

        def interrupted():
            yield target
            raise OSError("source stopped")

        with patch.object(recorded_resources, "BlockCache", observe):
            a = self.batch([target, target], 8192)
            b = self.batch([target, target], 8192)
            self.assertEqual(next(a), next(b))
            self.assertEqual([c.resident_bytes for c in active], [8192, 8192])
            a.close()
            self.assertEqual([c.resident_bytes for c in active], [0, 8192])
            self.assertEqual(len(list(b)), 1)
            with self.assertRaisesRegex(OSError, "source stopped"):
                list(self.batch(interrupted(), 8192))
            failed = self.batch([target, target], 8192)
            next(failed)
            with patch.object(meter_blocks, "_expand", side_effect=MemoryError):
                with self.assertRaises(MemoryError):
                    next(failed)
            self.assertEqual([c.resident_bytes for c in active], [0, 0, 0, 0])
            self.assertTrue(all(not c._recent for c in active))


if __name__ == "__main__":
    unittest.main()
