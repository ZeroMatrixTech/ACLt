# SPDX-License-Identifier: Apache-2.0
"""Bound concurrent artifact validation without changing #122 batch evidence."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sys
from threading import Event, Lock
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import baseline
from baseline import query_limits
from dualhost import fixture
from general_vm import artifact_module, program
from independent import validate_artifact
from recorded_resources import ArtifactParseLimiter, DecodedBlockPool, record_execution
from runtime import Runner
from test_baseline import fixture as vector
from tools.verification_profile import codec
import wasm
from wasm import artifact, section, text


class ObservedSlots:
    """Signal before a worker can block. No timing assumptions about admission."""

    def __init__(self, slots, expected):
        self.slots = slots
        self.remaining = expected
        self.ready = Event()
        self.lock = Lock()

    def __enter__(self):
        with self.lock:
            self.remaining -= 1
            if self.remaining == 0:
                self.ready.set()
        return self.slots.__enter__()

    def __exit__(self, *exc):
        return self.slots.__exit__(*exc)


class ParseLimitChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.artifact, cls.data, cls.cap = fixture()
        cls.saved = record_execution(cls.artifact, cls.data, cls.cap)

    def setUp(self):
        self.limiter = ArtifactParseLimiter(1)

    def batch(self, targets, **kwargs):
        return self.saved.predict_many(self.artifact, self.data, targets,
                                       parse_limiter=self.limiter, **kwargs)

    def assert_free(self):
        slots = self.limiter._slots
        self.assertTrue(slots.acquire(blocking=False))
        slots.release()

    def test_invalid_configuration_precedes_target_consumption(self):
        for bad in (False, True, 0, -1, 1.0, "2", None):
            with self.assertRaisesRegex(ValueError, "max_concurrent"):
                ArtifactParseLimiter(bad)
        targets = iter([self.cap])
        handle = DecodedBlockPool(4096).batch()
        with self.assertRaises(TypeError):
            next(self.saved.predict_many(self.artifact, self.data, targets, block_pool=handle,
                                         parse_limiter=1))
        self.assertEqual(next(self.batch(targets, block_pool=handle)).outcome, self.saved.outcome)

    def test_no_slot_until_validation_is_needed(self):
        with patch.object(self.limiter, "_slots", None):
            self.assertEqual(list(self.batch([])), [])
            invalid = list(self.batch([{}, None, dict(self.cap, gas_limit=False)]))
            self.assertEqual([x.rejection for x in invalid], ["INVALID_LIMITS"] * 3)
            wrong = self.saved.predict_many(b"x", b"", [self.cap], rule="other",
                                             parse_limiter=self.limiter)
            self.assertEqual(next(wrong).rejection, "UNSUPPORTED_RULE")
            over = bytes(baseline.SUPPORT["artifact_bytes_max"] + 1)
            self.assertEqual(list(query_limits(over, b"", [self.cap], parse_limiter=self.limiter)),
                             ["RIR_REJECT_LIMITS"])

    def test_no_slot_during_input_limits_or_result_suspension(self):
        limits = baseline.validate_limits

        def check(row):
            self.assert_free()
            return limits(row)

        def rows():
            self.assert_free()
            yield {}
            self.assert_free()
            yield self.cap
            self.assert_free()
            yield dict(self.cap, gas_limit=0)
            raise OSError("input interrupted")

        with (patch.object(baseline, "check_artifact", wraps=baseline.check_artifact) as parse,
              patch.object(baseline, "validate_limits", check)):
            stream = self.batch(rows())
            self.assertEqual(next(stream).rejection, "INVALID_LIMITS")
            self.assertEqual(parse.call_count, 0)
            self.assertEqual(next(stream).outcome, self.saved.outcome)
            self.assert_free()
            self.assertEqual(next(stream).rejection, "RIR_REJECT_LIMITS")
            self.assertEqual(parse.call_count, 1)
            with self.assertRaises(OSError):
                next(stream)
        self.assert_free()

    def test_waiting_row_has_its_own_snapshot(self):
        row = dict(self.cap)
        slots = self.limiter._slots
        observed = ObservedSlots(slots, 1)
        with (patch.object(self.limiter, "_slots", observed),
              ThreadPoolExecutor(max_workers=1) as threads):
            with slots:
                result = threads.submit(list, self.batch([row, row]))
                self.assertTrue(observed.ready.wait(20))
                row["gas_limit"] = 0
            first, second = result.result(timeout=20)
        self.assertEqual(first.outcome, self.saved.outcome)
        self.assertEqual(second.rejection, "RIR_REJECT_LIMITS")
        self.assert_free()

    def test_rejection_host_failure_and_early_close_release_slots(self):
        bad = vector("wrong-type")[0]
        rows = [self.cap, {}, self.cap]
        with patch.object(baseline, "check_artifact", wraps=baseline.check_artifact) as checked:
            stream = query_limits(bad, self.data, rows, parse_limiter=self.limiter)
            self.assertEqual(next(stream), "RIR_REJECT_INVALID")
            self.assert_free()
            self.assertEqual(list(stream), ["INVALID_LIMITS", "RIR_REJECT_INVALID"])
            self.assertEqual(checked.call_count, 1)
        handle = DecodedBlockPool(4096).batch()
        for error in (MemoryError, OSError):
            with patch.object(baseline, "check_artifact", side_effect=error):
                with self.assertRaises(error):
                    next(self.batch([self.cap], block_pool=handle))
            self.assert_free()
        with closing(self.batch(rows, block_pool=handle)) as batch:
            self.assertEqual(next(batch).outcome, self.saved.outcome)
        self.assert_free()

    def test_concurrent_checks_share_slots_but_not_answers(self):
        module = artifact_module()
        artifacts = [program(module, [(0x01,)] * i) for i in range(1, 7)]
        cases = [(a, record_execution(a, b"", self.cap)) for a in artifacts]
        pool = DecodedBlockPool(8192)
        limiter = ArtifactParseLimiter(2)
        slots = ObservedSlots(limiter._slots, len(cases))
        full, resume = Event(), Event()
        lock = Lock()
        visits = []
        validate = baseline.check_artifact

        def controlled(raw):
            with lock:
                visits.append(raw)
                if len(visits) == 2:
                    full.set()
            if not resume.wait(20):
                raise TimeoutError("validation paused")
            return validate(raw)

        def consume(raw, record):
            rows = [dict(self.cap, gas_limit=8192), {}, self.cap]
            return list(record.predict_many(raw, b"", rows, block_pool=pool, parse_limiter=limiter))

        with (ThreadPoolExecutor(max_workers=len(cases)) as threads,
              patch.object(limiter, "_slots", slots),
              patch.object(baseline, "check_artifact", controlled),
              patch.object(Runner, "run", side_effect=AssertionError("unexpected solve"))):
            futures = [threads.submit(consume, *case) for case in cases]
            try:
                self.assertTrue(slots.ready.wait(20))
                self.assertTrue(full.wait(20))
                self.assertEqual(len(visits), 2)
                self.assertEqual(pool.resident_bytes, 0)
            finally:
                resume.set()
            for (_, record), future in zip(cases, futures, strict=True):
                trap, invalid, ok = future.result(timeout=20)
                self.assertEqual(codec.decode(trap.outcome)["outcome"], "TRAP_GAS_EXHAUSTED")
                self.assertEqual(invalid.rejection, "INVALID_LIMITS")
                self.assertEqual(ok.outcome, record.outcome)
        self.assertCountEqual(visits, artifacts)
        self.assertEqual(pool.resident_bytes, 0)

    def test_executable_body_is_decoded_once_and_checked_on_the_same_tree(self):
        decode, canonical, validate = wasm.decode_seq, wasm.Module.canonical, wasm.Module.validate_function
        bodies = []
        encoded = []
        typed = []

        def observe_decode(reader, depth=0, *, visit=None):
            self.assertIsNone(visit)
            nodes, end = decode(reader, depth)
            if depth == 0:
                bodies.append(nodes)
            return nodes, end

        def observe_encoding(module):
            encoded.extend(nodes for _, nodes in module.code)
            return canonical(module)

        def observe_types(module, index):
            self.assertTrue(encoded)
            typed.append(module.code[index][1])
            return validate(module, index)

        with (patch.object(wasm, "decode_seq", observe_decode),
              patch.object(wasm.Module, "canonical", observe_encoding),
              patch.object(wasm.Module, "validate_function", observe_types)):
            validate_artifact(self.artifact)
        self.assertTrue(bodies)
        for original, normalized, checked in zip(bodies, encoded, typed, strict=True):
            self.assertIs(original, normalized)
            self.assertIs(original, checked)

    def test_normalization_accepts_input_that_the_independent_entry_rejects(self):
        raw = codec.decode(self.artifact)["body"]
        extra = raw + section(0, text("name"))
        self.assertEqual(wasm.normalize(extra)[0], raw)
        self.assertEqual(list(query_limits(artifact(extra), self.data, [self.cap],
                                           parse_limiter=self.limiter)), ["RIR_REJECT_ENCODING"])

    def test_canonicality_precedes_function_types(self):
        module = artifact_module()
        invalid = program(module, [(0x1a,)])
        extra = section(0, text("name"))
        both = artifact(codec.decode(invalid)["body"] + extra)
        for raw, code in ((invalid, "RIR_REJECT_INVALID"), (both, "RIR_REJECT_ENCODING")):
            rows = [{}, dict(self.cap, gas_limit=0), self.cap]
            self.assertEqual(list(query_limits(raw, b"", rows, parse_limiter=self.limiter)),
                             ["INVALID_LIMITS", code, code])
            self.assert_free()


if __name__ == "__main__":
    unittest.main()
