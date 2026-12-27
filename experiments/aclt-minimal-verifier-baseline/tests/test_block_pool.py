# SPDX-License-Identifier: Apache-2.0
"""Concurrent #122 batches: shared bytes, private questions and prefix evidence."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import gc
from pathlib import Path
import random
import sys
from threading import Barrier, Event
import unittest
from unittest.mock import patch
import weakref

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
from cases import encode
from dualhost import fixture
import meter_blocks
from meter_blocks import BLOCK, compact_column, first_above, value_at
from recorded_resources import DecodedBlockPool, record_execution
from runtime import Runner


class ByteChecks(unittest.TestCase):
    def check_bytes(self, pool):
        # Inspect actual buffers independently of the aggregate counter.
        with pool._lock:
            seen = set()
            resident = 0
            for bucket in (*pool._active, pool._released):
                total = 0
                for key, values in bucket._recent.items():
                    self.assertNotIn(key, seen)
                    seen.add(key)
                    self.assertIs(pool._owners[key], bucket)
                    total += memoryview(values).nbytes
                self.assertEqual(bucket.resident_bytes, total)
                resident += total
            self.assertEqual(seen, set(pool._owners))
            self.assertEqual(resident, pool._resident)
            self.assertLessEqual(resident, pool.limit)


class PoolChecks(ByteChecks):
    def test_equal_ends_short_tails_raw_and_oversized_blocks(self):
        full = compact_column(range(BLOCK))
        tail = compact_column(range(BLOCK + 880))
        other = compact_column([0] * (BLOCK + 879) + [BLOCK + 879])
        raw_end = compact_column(range(BLOCK + 1))
        for budget in (0, 3519, 3520, 4095, 4096, 7040, 8192):
            pool = DecodedBlockPool(budget)
            a, b = pool._reader(), pool._reader()
            for _ in range(3):
                self.assertEqual(value_at(tail, BLOCK, a), BLOCK)
                self.assertEqual(value_at(other, BLOCK, b), 0)
                self.check_bytes(pool)
                self.assertEqual(first_above(full, 40, b), (41, 40))
                self.assertEqual(value_at(raw_end, BLOCK, a), BLOCK)
                self.check_bytes(pool)
            a.clear()
            self.check_bytes(pool)
            b.clear()
            self.check_bytes(pool)
            self.assertEqual(pool.resident_bytes, 0)

    def test_offer_reclaims_before_a_live_holder_and_a_hit_reassigns_once(self):
        pool = DecodedBlockPool(8192)
        handle = pool.batch()
        a, b = handle._reader(), pool._reader()
        pages = compact_column(range(4 * BLOCK))
        with patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate:
            value_at(pages, 0, a)
            value_at(pages, BLOCK, b)
            handle.yield_space()
            handle.yield_space()
            self.assertEqual(pool.resident_bytes, 8192)
            value_at(pages, 2 * BLOCK, b)
            value_at(pages, BLOCK, b)
            self.assertEqual(inflate.call_count, 3)
            b.clear()
            self.assertEqual(value_at(pages, BLOCK, a), BLOCK)
            self.assertEqual(inflate.call_count, 3)
            self.check_bytes(pool)
        a.clear()
        handle.yield_space()
        self.assertEqual(pool.resident_bytes, 0)


class PooledQueries(ByteChecks):
    @classmethod
    def setUpClass(cls):
        cls.artifact = fixture()[0]
        cls.data = encode(1, [0] * 1000)
        cls.full = dict(gas_limit=50000000, output_limit=48000, call_depth_limit=1, memory_pages_limit=2)
        cls.raw = record_execution(cls.artifact, cls.data, cls.full, compact=False)
        cls.saved = cls.raw.compact()

    def gas(self, page):
        return dict(self.full, gas_limit=self.raw._meter.charges[page * BLOCK + 42])

    def batch(self, targets, pool):
        return self.saved.predict_many(self.artifact, self.data, targets, block_pool=pool)

    @unittest.skipUnless(sys.implementation.name == "cpython", "observes CPython reference release")
    def test_module_tree_does_not_wait_for_cyclic_gc_at_a_batch_yield(self):
        seen = []
        validate = baseline.validate_artifact

        def observe(artifact):
            parsed = validate(artifact)
            seen.append(weakref.ref(parsed))
            return parsed

        pool = DecodedBlockPool(4096)
        enabled = gc.isenabled()
        gc.disable()
        try:
            with patch.object(baseline, "validate_artifact", observe):
                streams = [self.batch([self.gas(0)], pool) for _ in range(8)]
                for stream in streams:
                    next(stream)
                self.assertEqual(len(seen), 8)
                self.assertTrue(all(ref() is None for ref in seen))
                for stream in streams:
                    stream.close()
        finally:
            if enabled:
                gc.enable()

    def test_configuration_rejected_before_consuming_rows(self):
        for bad in (True, 1.0, -1, "4096"):
            with self.assertRaises(ValueError):
                DecodedBlockPool(bad)
        pool = DecodedBlockPool(4096)
        targets = iter([self.full])
        with self.assertRaises(TypeError):
            next(self.batch(targets, object()))
        with self.assertRaises(ValueError):
            next(self.saved.predict_many(self.artifact, self.data, targets, block_pool=pool,
                                         decoded_cache_bytes=0))
        handle = pool.batch()
        first = self.batch([self.gas(0)], handle)
        next(first)
        with self.assertRaises(ValueError):
            next(self.batch(targets, handle))
        first.close()
        self.assertEqual(next(self.batch(targets, handle)).outcome, self.raw.outcome)
        self.assertEqual(pool.resident_bytes, 0)

    def test_sparse_revisits_survive_a_scan_and_borrow_unused_capacity(self):
        pool = DecodedBlockPool(6 * 4096)
        hot = self.batch([self.gas(i % 3) for i in range(16)], pool)
        scan = self.batch([self.gas(i) for i in range(3, 131)], pool)
        with (closing(hot), closing(scan),
              patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate):
            for _ in range(16):
                next(hot)
                for _ in range(8):
                    next(scan)
                    self.check_bytes(pool)
                self.assertEqual(pool.resident_bytes, pool.limit)
            self.assertEqual(inflate.call_count, 3 + 128)
        self.assertEqual(pool.resident_bytes, 0)

    def test_pause_resume_releases_space_without_advancing_the_query(self):
        pool = DecodedBlockPool(6 * 4096)
        for offer, count in ((False, 131), (True, 12)):
            handle = pool.batch()
            rows = [self.gas(i) for i in (0, 1, 2, 0, 1, 2)]
            paused = self.batch(iter(rows), handle)
            cycle = self.batch([self.gas(3 + i % 6) for i in range(128)], pool)
            expected = list(self.raw.predict_many(self.artifact, self.data, rows))
            with (closing(paused), closing(cycle),
                  patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate):
                self.assertEqual([next(paused) for _ in range(3)], expected[:3])
                if offer:
                    handle.yield_space()
                for _ in range(128):
                    next(cycle)
                self.check_bytes(pool)
                self.assertEqual(list(paused), expected[3:])
                self.assertEqual(inflate.call_count, count)
            self.assertEqual(pool.resident_bytes, 0)

    def test_four_threads_one_decode_per_block_and_no_cross_pool_reuse(self):
        rows = [dict(self.full, output_limit=n) for n in range(0, 48000, 375)]
        random.Random(122).shuffle(rows)
        expected = list(self.raw.predict_many(self.artifact, self.data, rows))
        pool = DecodedBlockPool(48000)
        barrier = Barrier(4, timeout=20)

        def consume(offset):
            targets = rows[offset:] + rows[:offset]
            with closing(self.batch(iter(targets), pool)) as stream:
                # Overlap all lifetimes, regardless of thread scheduling.
                results = [next(stream)]
                barrier.wait()
                for _ in range(1, len(targets)):
                    results.append(next(stream))
                    self.check_bytes(pool)
                barrier.wait()
                return results

        with (ThreadPoolExecutor(max_workers=4) as threads,
              patch.object(Runner, "run", side_effect=AssertionError("unexpected solve")),
              patch.object(baseline, "validate_artifact", wraps=baseline.validate_artifact) as checked,
              patch.object(meter_blocks, "_deltas", wraps=meter_blocks._deltas) as inflate):
            runs = [threads.submit(consume, offset) for offset in range(4)]
            for i, run in enumerate(runs):
                self.assertEqual(run.result(), expected[i:] + expected[:i])
            self.assertEqual(checked.call_count, 4)
            self.assertEqual(inflate.call_count, 12)
            self.assertEqual(pool.resident_bytes, 0)
            for batch_pool in (pool, DecodedBlockPool(pool.limit)):
                self.assertEqual(list(self.batch(rows, batch_pool)), expected)
                self.assertEqual(batch_pool.resident_bytes, 0)
            self.assertEqual(inflate.call_count, 36)

    def test_threads_mix_different_inputs_incomplete_prefix_and_evictions(self):
        other_data = encode(1, [1, -1] * 80)
        partial = record_execution(self.artifact, other_data, dict(self.full, output_limit=1024),
                                   compact=False)
        pool = DecodedBlockPool(8192)
        barrier = Barrier(4, timeout=20)
        rows = [self.full, {}, dict(self.full, output_limit=128), self.gas(0)]
        rows += [dict(self.gas(i), output_limit=(i * 839) % 48000) for i in range(60)]
        cases = []
        for i, (raw, data) in enumerate(((self.raw, self.data), (partial, other_data)) * 2):
            targets = rows[i:] + rows[:i]
            expected = list(raw.predict_many(self.artifact, data, targets))
            self.assertEqual(expected[-i].status, "CANDIDATE" if raw is self.raw else "UNKNOWN")
            cases.append((raw.compact(), data, targets, expected))

        def consume(record, data, targets, expected):
            handle = pool.batch()
            with closing(record.predict_many(self.artifact, data, targets, block_pool=handle)) as batch:
                for i, answer in enumerate(expected):
                    if i % 8 == 0:
                        barrier.wait()
                    self.assertEqual(next(batch), answer)
                    if i % 13 == 0:
                        handle.yield_space()
                    self.check_bytes(pool)

        with ThreadPoolExecutor(max_workers=4) as threads:
            runs = [threads.submit(consume, *case) for case in cases]
            for run in runs:
                run.result()
        self.assertEqual(pool.resident_bytes, 0)
        self.check_bytes(pool)

    def test_waiting_input_and_exception_do_not_block_other_readers(self):
        pool = DecodedBlockPool(4096)
        waiting, resume = Event(), Event()

        def blocked():
            yield self.gas(0)
            waiting.set()
            if not resume.wait(20):
                raise TimeoutError("peer did not run")
            raise OSError("source stopped")

        rows = [self.gas(i) for i in range(1, 21)]
        expected = list(self.raw.predict_many(self.artifact, self.data, rows))
        with ThreadPoolExecutor(max_workers=2) as threads:
            stalled = threads.submit(list, self.batch(blocked(), pool))
            try:
                self.assertTrue(waiting.wait(20))
                peer = threads.submit(list, self.batch(rows, pool))
                self.assertEqual(peer.result(timeout=10), expected)
            finally:
                resume.set()
            with self.assertRaisesRegex(OSError, "source stopped"):
                stalled.result()
        self.assertEqual(pool.resident_bytes, 0)

    def test_bookkeeping_failure_discards_only_rebuildable_data(self):
        pool = DecodedBlockPool(8192)
        rows = [self.gas(i) for i in (0, 1, 0, 2)]
        expected = list(self.raw.predict_many(self.artifact, self.data, rows))
        original = meter_blocks.BlockCache._store

        def interrupted(cache, key, values):
            original(cache, key, values)
            raise MemoryError("interrupted transfer")

        for fault in ("insert", "offer", "release", "reclaim"):
            with self.subTest(fault=fault), closing(self.batch(rows, pool)) as peer:
                handle = pool.batch()
                other = self.batch([self.gas(3)], handle)
                with closing(other):
                    self.assertEqual(next(peer), expected[0])
                    if fault != "insert":
                        next(other)
                    if fault == "reclaim":
                        handle.yield_space()
                    with (patch.object(meter_blocks.BlockCache, "_store", interrupted),
                          self.assertRaisesRegex(MemoryError, "interrupted transfer")):
                        if fault == "insert":
                            next(other)
                        elif fault == "offer":
                            handle.yield_space()
                        elif fault == "release":
                            other.close()
                        else:
                            next(self.batch([self.gas(3)], pool))
                    self.check_bytes(pool)
                    self.assertEqual(pool.resident_bytes, 0)
                    self.assertEqual(list(peer), expected[1:])
            self.assertEqual(pool.resident_bytes, 0)

    def test_expansion_failure_and_bad_questions_leave_the_peer_usable(self):
        pool = DecodedBlockPool(4096)
        target = self.gas(1)
        with closing(self.batch([target, target], pool)) as peer:
            first = next(peer)
            with patch.object(meter_blocks, "_expand", side_effect=MemoryError):
                with self.assertRaises(MemoryError):
                    next(self.batch([target], pool))
            with patch.object(meter_blocks, "_deltas", side_effect=AssertionError("unexpected miss")):
                mismatched = self.saved.predict_many(self.artifact, self.data + b"x", [{}, target],
                                                     block_pool=pool)
                self.assertEqual([x.status for x in mismatched], ["REJECTED", "UNKNOWN"])
                self.assertEqual(first, next(peer))
            self.check_bytes(pool)
        self.assertEqual(pool.resident_bytes, 0)


if __name__ == "__main__":
    unittest.main()
