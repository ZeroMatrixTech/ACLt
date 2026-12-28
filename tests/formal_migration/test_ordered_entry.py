# SPDX-License-Identifier: Apache-2.0
"""Multiple writers, one ordered test journal. No real money, execution or mainnet."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
from pathlib import Path
import runpy
import sqlite3
import tempfile
from threading import Barrier
import unittest

from tools.verification_profile import codec as c

HERE = Path(__file__).parent
OrderedLog = runpy.run_path(str(HERE / 'ordered_entry_trial.py'))['OrderedLog']
MANIFEST = dict(stream='test-network/backend/v1/run-1', routes={
    'A': dict(slots=['worker-a'], funds=['shared'], writers=['alice', 'bob']),
    'B': dict(slots=['worker-b'], funds=['shared'], writers=['carol']),
    'C': dict(slots=['worker-a'], funds=['other'], writers=['dave']),
    'D': dict(slots=['worker-d'], funds=['independent'], writers=['eve'])})
WRITERS = ('alice', 'bob', 'carol', 'dave')


def seal(log, phase='FINALIZE', through=10, writers=WRITERS):
    for writer in writers:
        log.seal('A', phase, writer, through)


class OrderedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'trial.sqlite'
        self.log = OrderedLog(self.path, MANIFEST, create=True)

    def register(self, generation=1, at=5):
        return self.log.register('A', 'alice', 'request-1', generation, b'body', at)

    def check(self, expected=(), through=10):
        return self.log.check('A', 'FINALIZE', through, expected)

    def test_old_silence_reopen_and_late_application(self):
        token = self.register()
        self.assertEqual(self.log.resolve(token), 'PENDING')
        self.assertEqual(self.register(), token)
        with self.assertRaises(c.CodecError):
            self.register(generation=2)
        restarted = OrderedLog(self.path, MANIFEST)
        self.assertEqual(restarted.resolve(token), 'PENDING')
        self.assertEqual(restarted.finalize_proposal(token, 'EXCLUDED'), 'EXCLUDED')
        self.assertEqual(self.log.finalize_proposal(token, 'EXCLUDED'), 'EXCLUDED')
        with self.assertRaisesRegex(c.CodecError, 'conflicting'):
            self.log.finalize_proposal(token, 'APPLIED')
        next_token = self.register(generation=2, at=6)
        self.assertNotEqual(token, next_token)
        self.assertEqual(self.log.resolve(token), 'EXCLUDED')
        self.assertEqual(self.log.resolve(next_token), 'PENDING')
        self.log.finalize_proposal(next_token, 'APPLIED')
        with self.assertRaises(c.CodecError):
            self.register(generation=3)

    def test_applied_first_cannot_be_cancelled(self):
        token = self.register()
        self.log.finalize_proposal(token, 'APPLIED')
        with self.assertRaisesRegex(c.CodecError, 'conflicting'):
            self.log.finalize_proposal(token, 'EXCLUDED')
        self.assertEqual(self.log.resolve(token), 'APPLIED')

    def test_exact_identity_and_scope(self):
        token = self.register()
        self.log.finalize_proposal(token, 'EXCLUDED')
        for field in ('stream', 'position', 'writer', 'receipt', 'key', 'request', 'generation', 'at'):
            data = c.decode(token)
            target = data if field in data else data['proposal']
            target[field] = {str: 'different', int: 9, bytes: b'other'}[type(target[field])]
            self.assertEqual(self.log.resolve(c.encode(data)), 'UNKNOWN')
        with self.assertRaises(c.CodecError):
            self.log.register('A', 'alice', 'request-1', True, b'body', 5)
        wrong = copy.deepcopy(MANIFEST)
        wrong['routes']['A']['writers'].remove('bob')
        with self.assertRaisesRegex(c.CodecError, 'different scope'):
            OrderedLog(self.path, wrong).resolve(token)

    def test_concurrent_exclusion_and_application(self):
        token = self.register()
        start = Barrier(2)
        def run(outcome):
            db = OrderedLog(self.path, MANIFEST)
            start.wait()
            try:
                return db.finalize_proposal(token, outcome)
            except c.CodecError as error:
                self.assertIn('conflicting', str(error))
                return 'CONFLICT'
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(run, ('EXCLUDED', 'APPLIED')))
        self.assertEqual(outcomes.count('CONFLICT'), 1)
        self.assertIn(OrderedLog(self.path, MANIFEST).resolve(token), outcomes)

    def test_missing_writer_and_high_water(self):
        seal(self.log, writers=('alice', 'bob'))
        self.assertEqual(self.check().missing, ('carol', 'dave'))
        seal(self.log, through=9, writers=('carol', 'dave'))
        self.assertEqual(self.check().status, 'WAIT')
        seal(self.log, writers=('carol', 'dave'))
        self.assertEqual(self.check().status, 'COVERED')
        for receipt, writer in [('A', 'alice'), ('B', 'carol'), ('C', 'dave')]:
            with self.assertRaisesRegex(c.CodecError, 'seal'):
                self.log.register(receipt, writer, 'late', 1, b'late', 10)

    def test_shared_funds_slots_and_effect_replay(self):
        b = self.log.register('B', 'carol', 'fund', 1, b'cost', 7)
        other = self.log.register('C', 'dave', 'slot', 1, b'slot', 8)
        seal(self.log)
        self.assertEqual(len(self.check().pending), 2)
        self.log.finalize_proposal(b, 'APPLIED')
        self.assertEqual(len(self.check().pending), 1)
        self.log.finalize_proposal(other, 'EXCLUDED')
        view = self.check()
        self.assertEqual(view.status, 'REPLAY_REQUIRED')
        self.assertEqual(len(view.effects), 1)
        self.assertEqual(self.check(view.effects).status, 'COVERED')

    def test_unrelated_progress_does_not_invalidate_ticket(self):
        seal(self.log)
        ticket = self.check().ticket
        self.log.register('D', 'eve', 'unrelated', 1, b'x', 1)
        self.log.change_writers('D', ['dan'])
        self.assertEqual(self.log.commit(ticket), 'COMMITTED')
        self.assertEqual(self.log.commit(ticket), 'REPLAY')
        with self.assertRaises(c.CodecError):
            self.log.register('A', 'alice', 'after', 1, b'late', 15)

    def test_related_change_even_if_later_cancelled(self):
        seal(self.log)
        old = self.check()
        token = self.log.register('B', 'carol', 'payment', 1, b'x', 11)
        with self.assertRaisesRegex(c.CodecError, 'recheck'):
            self.log.commit(old.ticket)
        self.log.finalize_proposal(token, 'EXCLUDED')
        with self.assertRaisesRegex(c.CodecError, 'recheck'):
            self.log.commit(old.ticket)
        self.assertEqual(self.log.commit(self.check().ticket), 'COMMITTED')

    def test_roster_change_cannot_hide_pending(self):
        token = self.log.register('B', 'carol', 'fund', 1, b'fund', 2)
        seal(self.log)
        self.log.change_writers('B', ['new'])
        self.assertIn('new', self.check().missing)
        seal(self.log, writers=('alice', 'bob', 'dave', 'new'))
        self.assertEqual(len(self.check().pending), 1)
        with self.assertRaises(c.CodecError):
            self.log.finalize_proposal(token, 'APPLIED')
        self.log.finalize_proposal(token, 'EXCLUDED')
        old = self.check()
        self.log.change_writers('B', ['carol'])
        with self.assertRaisesRegex(c.CodecError, 'recheck'):
            self.log.commit(old.ticket)
        self.assertEqual(self.check().status, 'WAIT')

    def test_settlement_needs_new_seals_and_terminal(self):
        with self.assertRaisesRegex(c.CodecError, 'terminal'):
            self.log.check('A', 'SETTLE', 11, ())
        seal(self.log)
        self.log.commit(self.check().ticket)
        before = self.log.check('A', 'SETTLE', 11, ())
        self.assertEqual(before.status, 'WAIT')
        self.assertEqual(len(before.effects), 1)
        seal(self.log, 'SETTLE', 11)
        self.assertEqual(self.log.check('A', 'SETTLE', 11, ()).status, 'REPLAY_REQUIRED')
        settlement = self.log.check('A', 'SETTLE', 11, before.effects)
        self.assertEqual(self.log.commit(settlement.ticket), 'COMMITTED')
        self.assertEqual(self.log.commit(settlement.ticket), 'REPLAY')

    def test_concurrent_commit_rechecks_at_write_time(self):
        seal(self.log)
        ticket = self.check().ticket
        start = Barrier(2)
        def run(write):
            db = OrderedLog(self.path, MANIFEST)
            start.wait()
            try:
                if write:
                    db.register('A', 'alice', 'other', 1, b'change', 11)
                    return 'REGISTERED'
                return db.commit(ticket)
            except c.CodecError:
                return 'BLOCKED'
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(run, (True, False)))
        self.assertIn(results, [['BLOCKED', 'COMMITTED'], ['REGISTERED', 'BLOCKED']])

    def test_rejected_late_seal_and_silent_storage_failure(self):
        with self.assertRaisesRegex(c.CodecError, 'terminal'):
            seal(self.log, 'SETTLE')
        token = self.register()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TRIGGER skip BEFORE INSERT ON journal BEGIN SELECT RAISE(IGNORE); END")
        with self.assertRaisesRegex(c.CodecError, 'incomplete write'):
            self.log.finalize_proposal(token, 'EXCLUDED')
        self.assertEqual(self.log.resolve(token), 'PENDING')

    def test_incomplete_log_cannot_support_either_claim(self):
        token = self.register()
        self.log.finalize_proposal(token, 'EXCLUDED')
        seal(self.log)
        ticket = self.check().ticket
        # Simulate lost storage rows in this test's disposable file.
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('DELETE FROM journal WHERE pos=2')
            db.commit()
        for call in (lambda: self.log.resolve(token), self.check, lambda: self.log.commit(ticket)):
            with self.assertRaisesRegex(c.CodecError, 'missing log records'):
                call()


class EntryIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.authority = runpy.run_path(str(HERE / 'test_s3_authority.py'))['AuthorityTests']
        cls.authority.setUpClass()
        cls.addClassCleanup(cls.authority.doClassCleanups)

    def setUp(self):
        self.fm = self.authority()
        self.fm.setUp()
        self.addCleanup(self.fm.doCleanups)
        trial = runpy.run_path(str(HERE / 'transition_entry_trial.py'))
        self.export = trial['s2_evidence'].export
        manifest = copy.deepcopy(MANIFEST)
        self.rid = self.fm.rid.hex()
        manifest['routes'][self.rid] = manifest['routes'].pop('A')
        self.log = OrderedLog(self.fm.ledger.path.with_name('ordered.sqlite'), manifest, create=True)
        self.entry = trial['EntryTrial'](self.fm.cfg, self.export(self.fm.ledger), backend=self.log)

    def request(self, op):
        return self.fm.request('requester', op, dict(receipt=self.fm.rid))

    def test_cancellation_requires_matching_final_record(self):
        request = self.request('QUERY')
        self.entry.propose(request, self.fm.now)
        token = self.entry.register_pending(self.log, 'alice', 'query')
        self.assertEqual(self.entry.register_pending(self.log, 'alice', 'query'), token)
        with self.assertRaisesRegex(c.CodecError, 'different registration'):
            self.entry.register_pending(self.log, 'bob', 'other')
        alternate = OrderedLog(self.log.path.with_name('other.sqlite'), c.decode(self.log.manifest), create=True)
        row = c.decode(token)['proposal']
        del row['op']
        self.assertEqual(alternate.register(**row), token)
        alternate.finalize_proposal(token, 'EXCLUDED')
        with self.assertRaisesRegex(c.CodecError, 'different test backend'):
            self.entry.exclude_from_log(alternate, 'alice', 'query', token)

        def check(handle):
            return self.entry.exclude_from_log(self.log, 'alice', 'query', handle)['status']
        self.assertEqual(check(token), 'WAIT_FOR_RECONCILIATION')
        self.log.finalize_proposal(token, 'EXCLUDED')
        self.assertEqual(check(token), 'NOT_APPLIED')
        self.entry.propose(request, self.fm.now)
        new = self.entry.register_pending(self.log, 'alice', 'query')
        self.assertEqual(check(token), 'WAIT_FOR_RECONCILIATION')
        self.assertEqual(self.log.resolve(new), 'PENDING')
        self.assertFalse(self.entry.confirmed()['tasks'][self.rid]['queries'])

    def test_finalization_and_settlement_use_distinct_cuts(self):
        self.fm.now = now = self.fm.deadline
        log, entry = self.log, self.entry
        earlier = log.register('B', 'carol', 'fund', 1, b'earlier', now-1)
        final = self.request('S3_FINALIZE')
        for writer in WRITERS:
            log.seal(self.rid, 'FINALIZE', writer, now)
        self.assertEqual(entry.prepare_boundary(log, final, now, ())[0]['status'], 'WAIT')
        log.finalize_proposal(earlier, 'EXCLUDED')
        _, ticket = entry.prepare_boundary(log, final, now, ())
        self.fm.send(final)
        reference = self.export(self.fm.ledger)
        concurrent = log.register('C', 'dave', 'slot', 1, b'concurrent', now+1)
        with self.assertRaisesRegex(c.CodecError, 'recheck'):
            entry.commit_boundary(log, ticket, reference, now+1)
        self.assertFalse(entry.confirmed()['tasks'][self.rid]['audit']['decision'])
        log.finalize_proposal(concurrent, 'EXCLUDED')
        _, fresh = entry.prepare_boundary(log, final, now, ())
        self.assertNotEqual(ticket, fresh)
        self.assertEqual(entry.commit_boundary(log, fresh, reference, now+2)['status'], 'APPLIED')
        self.assertGreater(entry.confirmed()['held'], 0)
        self.fm.now = now + 3
        settle = self.request('S3_SETTLE')
        coverage = log.check(self.rid, 'SETTLE', self.fm.now, ())
        self.assertEqual(coverage.status, 'WAIT')
        for writer in WRITERS:
            log.seal(self.rid, 'SETTLE', writer, self.fm.now)
        self.assertEqual(entry.prepare_boundary(log, settle, self.fm.now, ())[0]['status'], 'REPLAY_REQUIRED')
        _, ticket = entry.prepare_boundary(log, settle, self.fm.now, coverage.effects)
        self.fm.send(settle)
        entry.commit_boundary(log, ticket, self.export(self.fm.ledger), self.fm.now)
        self.assertEqual(entry.confirmed()['held'], 0)
        self.assertEqual(log.commit(ticket), 'REPLAY')


if __name__ == '__main__':
    unittest.main()
