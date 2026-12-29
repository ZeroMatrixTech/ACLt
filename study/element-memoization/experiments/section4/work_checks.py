# SPDX-License-Identifier: Apache-2.0
"""PR 258 regressions. Run with the section4 native modules and assertions enabled."""

from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import _tail_source
import action_cpu
from action_compare import HERE, downstream, quote, read_blocks
from action_work import replay
from batch import SharedWhole
import count_cpu
from count_inputs import Job, plain
from discovery import WORD
import entry_cpu
import handoff_cpu
from prep_compare import Source, charges, plain as reference, recipe
import prep_cpu
import prep_held
import prep_report
from prep_streams import ALT, SHAPES, binding, streams
import quote_cpu
from retain import Retain
from retain_inputs import sources
import root_compare
import root_tail
from static_cpu import execute


def read(b, blocks, old=None):
    ref, _, _ = quote(b)
    return downstream(b, ref, blocks, old, ref.costs.total(), charges(b.shape, ref))


def plain_steps(b):
    source = Source()
    total = 0
    for i in range(b.first, b.first + b.count):
        t, x, _ = recipe(i, b.shape, source, None)
        total += reference(t, x, b.bits)[2]
    return total


class WorkRecords(unittest.TestCase):
    def test_published_block(self):
        b = next(next(sources(1)))
        archived = HERE / "retain-work-single.log"
        blocks = read_blocks(archived, sources(1))
        self.assertEqual(read(b, blocks)["plain"], 73463)
        self.assertEqual(plain_steps(b), 73463)
        # Compare actual generation with the published row, not just its reader.
        with redirect_stdout(StringIO()) as out:
            replay([[b]])
        self.assertEqual(out.getvalue().splitlines(), archived.read_text().splitlines()[:2])
        longer = b._replace(bits=b.bits + [False])
        changed = b._replace(shape=(3, 2, False))
        self.assertEqual(plain_steps(longer), 73975)
        self.assertEqual(plain_steps(changed), 104651)
        for job in (longer, changed, b._replace(bits=b.bits[::-1]), b._replace(shape=(3, 3, True))):
            with self.subTest(shape=job.shape, length=len(job.bits)):
                plan, floor, _ = quote(job)
                self.assertEqual((sum(job.bits), plan.path, floor), (50, "dispatch", 6))
                groups = [list(group) for group in sources(1)]
                groups[0][0] = job
                with self.assertRaisesRegex(ValueError, "incompatible"):
                    read_blocks(archived, groups)
                with self.assertRaisesRegex(ValueError, "incompatible"):
                    read(job, blocks)

    def test_mutation_actions_and_missing_evidence(self):
        b = next(next(sources(1)))
        header, row = (HERE / "retain-work-single.log").read_text().splitlines()[:2]
        with TemporaryDirectory() as tmp:
            log = Path(tmp) / "one.log"
            log.write_text(f"{header}\n{row}\n")
            blocks = read_blocks(log, [[b]])
            b.bits.reverse()  # in-place, same length and hits
            with self.assertRaises(ValueError):
                read(b, blocks)
            b.bits.reverse()
            with self.assertRaises(ValueError):
                read(b._replace(count=127), blocks)
            plan, _, _ = quote(b)
            plan.gate.one += 1
            with self.assertRaises(ValueError):
                downstream(b, plan, blocks, None, plan.costs.total(), charges(b.shape, plan))
            prefix = row.rsplit(" ", 1)[0]
            log.write_text(f"{header}\n{prefix} {binding(b, plan)}\n")
            with self.assertRaises(ValueError):
                read_blocks(log, [[b]])
            log.write_text(header.removesuffix(" binding") + "\n" + prefix + "\n")
            with self.assertRaisesRegex(ValueError, "regenerate"):
                read_blocks(log, [[b]])

    def test_repartition(self):
        b = next(next(sources(1)))
        blocks = read_blocks(HERE / "retain-work-single.log", sources(1))
        pair = b._replace(count=256)
        self.assertEqual(read(pair, blocks)["plain"], plain_steps(pair))
        with self.assertRaises(ValueError):
            read(pair._replace(count=255), blocks)
        # A matching prefix cannot cover a changed second block.
        second = b.first + 128
        blocks[second] = blocks[b.first]
        with self.assertRaises(ValueError):
            read(pair, blocks)

    def test_preparation_archive(self):
        b = dict(streams(1))["old128"][0]
        old = next(prep_report.records("work-single"))
        self.assertEqual(read(b, {}, old)["plain"], plain_steps(b))
        with self.assertRaises(ValueError):
            read(b._replace(bits=b.bits[::-1]), {}, old)
        del old["binding"]
        with self.assertRaises(ValueError):
            read(b, {}, old)

    def test_long_repricing(self):
        # The 20,000-item control formerly selected rows by width and hits.
        b, row, total = next(prep_report.long_records(1))
        self.assertEqual((b.first, b.count, total), (1320000, 20000, -5928))
        altered = b._replace(bits=b.bits[::-1])
        row["binding"] = binding(altered, quote(altered)[0])
        with patch.object(prep_report, "records", return_value=[row]):
            with self.assertRaisesRegex(ValueError, "incompatible"):
                next(prep_report.long_records(1))


class WholeRoute(unittest.TestCase):
    def test_ledger_and_tail(self):
        first, n, shape = 1320000, 64, SHAPES[1]
        c = root_compare.run(None, None, range(first, first + n), shape, ALT)
        self.assertEqual((c["starts"], c["other"], c["reject"]), (12, 991, 703))
        self.assertEqual(c["fused"], 1606)
        for name, loop in (("root", "control"), ("fused", "shared")):
            self.assertEqual(c[name], c["setup"] + c["other"] + c["after"] + c[loop])
        with redirect_stdout(StringIO()) as out:
            root_tail.replay(None, first, shape, ALT, n)
        tail = dict(field.split("=") for field in out.getvalue().split()[6:])
        self.assertEqual((int(tail["starts"]), int(tail["other"])), (12, 991))
        self.assertEqual(int(tail["tail_calls"]), 0)

    def test_whole_sizes(self):
        reference = execute(None, "recursive", range(6533000, 6533113), SHAPES[1], ALT)
        jobs = [Job(6533000, n, SHAPES[1]) for n in range(59, 114)]
        self.assertEqual(entry_cpu.timed(jobs, Retain, None, False),
                         [v for job in jobs for v in reference[:job.count]])

    def test_whole_without_adoption(self):
        # Exercise the executor in isolation. Admission would skip this record.
        bits = [False] * 100
        numbers = range(6533000, 6533064)
        with patch.object(prep_cpu, "baseline_run", wraps=prep_cpu.baseline_run) as base:
            values = prep_cpu.fallback("whole", SharedWhole((100, 0)), numbers, SHAPES[1], bits)
        self.assertEqual(values, execute(None, "recursive", numbers, SHAPES[1], bits))
        self.assertEqual(base.call_count, 11)

    def test_timing_routes(self):
        jobs = [Job(6533000, n, SHAPES[1]) for n in (114, 59, 64, 113, 58, 128)]
        batches = list(plain(jobs))
        expected = execute(None, "recursive", range(6533000, 6533128), SHAPES[1], ALT)
        outputs = [v for job in jobs for v in expected[:job.count]]
        runners = (
            (prep_cpu.run, (batches, "fresh", None, _tail_source)),
            (prep_held.timed, (batches, None, False)),
            (action_cpu.action_run, (batches, "inline", None, None, False)),
            (quote_cpu.timed, (batches, "inline_scalar", None)),
            (count_cpu.run, (jobs, "count", None, False)),
            (handoff_cpu.timed, (jobs, "fused", None, False)),
            (entry_cpu.timed, (jobs, Retain, None, False)),
        )
        original = SharedWhole.run

        def observe(gate, *args, **kwargs):
            self.assertTrue(gate.clean)
            self.assertEqual(gate.costs, Counter(init=WORD, dispatch=1))
            result = original(gate, *args, **kwargs)
            events["observed"] += 1
            events["started"] += not isinstance(result[1], dict)
            return result

        for runner, args in runners:
            with self.subTest(runner=runner.__module__), patch.object(SharedWhole, "run", observe):
                events = Counter()
                with patch.object(prep_cpu, "replay", wraps=prep_cpu.replay) as apply:
                    self.assertEqual(runner(*args), outputs)
                self.assertEqual(events, Counter(observed=59+64+113, started=9+11+20))
                self.assertEqual(apply.call_count, events["started"])
        # First-only timing must use the original batch size for admission.
        for runner, arm in ((entry_cpu.timed, Retain), (handoff_cpu.timed, "fused")):
            with self.subTest(first_only=runner.__module__), patch.object(SharedWhole, "run", observe):
                events = Counter()
                self.assertEqual(runner(jobs, arm, None, True), [expected[0]] * len(jobs))
                self.assertEqual(events["observed"], 3)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with assertions enabled")
    unittest.main()
