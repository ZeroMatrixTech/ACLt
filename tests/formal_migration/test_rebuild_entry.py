# SPDX-License-Identifier: Apache-2.0
"""Local reconstruction and single replacement entry. Use only disposable test databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import runpy
import sqlite3
import tempfile
from threading import Barrier
import unittest

from tools.formal_migration import s2_evidence
from tools.verification_profile import codec as c


HERE = Path(__file__).resolve().parent
OrderedLog = runpy.run_path(str(HERE / 'ordered_entry_trial.py'))['OrderedLog']
module = runpy.run_path(str(HERE / 'rebuild_entry_trial.py'))
Archive, Evidence, RecoveryTrial, prefix, rebuild, activate = (
    module[k] for k in ('Archive', 'Evidence', 'RecoveryTrial', 'prefix', 'rebuild', 'activate'))


def stop_at(target):
    def hook(point):
        if point == target:
            raise OSError(target)
    return hook


class RebuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        authority = runpy.run_path(str(HERE / 'test_s3_authority.py'))['AuthorityTests']
        authority.setUpClass()
        cls.addClassCleanup(authority.doClassCleanups)
        fm = authority()
        fm.setUp()
        cls.addClassCleanup(fm.doCleanups)
        cls.cfg, cls.rid = fm.cfg, fm.rid.hex()
        cls.initial = s2_evidence.export(fm.ledger)
        cls.steps = []
        for op in ('QUERY', 'S3_FINALIZE', 'S3_SETTLE'):
            if op == 'S3_FINALIZE':
                fm.now = fm.deadline
            request = fm.request('requester', op, dict(receipt=fm.rid))
            fm.send(request)
            cls.steps.append((request, fm.now, s2_evidence.export(fm.ledger)))
            fm.now += 1

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'original.db'
        self.manifest = dict(stream='test-rebuild', routes={
            self.rid: dict(slots=['worker'], funds=['account'], writers=['alice', 'bob'])})
        self.log = OrderedLog(self.root / 'journal', self.manifest, create=True)
        self.old = RecoveryTrial(self.path, self.log, self.cfg, self.initial, create=True)
        self.archive = Archive(self.root / 'separate', create_for=self.old.origin)
        self.old.archive = self.archive
        self.reference = self.initial

    def cut(self, complete=True):
        # The fixture certifies the exact selected records at this moment, before injecting losses.
        with self.log._transaction() as (log, _), self.archive.locked(self.old.origin) as (_, rows):
            self.recognized = Evidence(self.old.origin, tuple(log.records), prefix(self.reference),
                                       self.reference['state'], rows if complete else None)
            return self.recognized

    def enable(self, *args, **kwargs):
        return activate(*args, current=lambda: self.recognized, **kwargs)

    def build(self, evidence, name='candidate', **kwargs):
        path = self.root / name
        report = rebuild(path, self.log, self.cfg, self.initial, self.reference, evidence, **kwargs)
        self.assertFalse(report['writable'])
        return RecoveryTrial(path, self.log, self.cfg, self.initial), report

    def submit(self, entry=None):
        request, when, _ = self.steps[0]
        return (entry or self.old).submit(self.reference, request, when, 'alice', 'query')

    def advance(self, step):
        request, when, self.reference = self.steps[step]
        previous = self.initial if step == 0 else self.steps[step-1][2]
        if step:
            for writer in ('alice', 'bob'):
                self.log.seal(self.rid, request['op'][3:], writer, when)
        token = self.old.submit(previous, request, when, 'alice', 'query')
        if not step:
            self.log.finalize_proposal(token, 'APPLIED')
        self.old.recover(self.reference)

    def contents(self, path):
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
            return (db.execute('SELECT seq,state,staged,done FROM projection').fetchone(),
                    db.execute('SELECT * FROM intents ORDER BY generation').fetchall())

    def test_loss_after_settlement_and_stale_pair(self):
        self.advance(0)
        self.advance(1)
        old_reference, old_cut = self.reference, self.cut()
        self.advance(2)
        expected = self.contents(self.path)
        self.log.retire_original()
        final = self.cut()
        self.path.unlink()
        self.reference = old_reference
        old, report = self.build(old_cut, 'historical')
        self.assertEqual(report['status'], 'HISTORICAL')
        self.assertGreater(c.decode(self.contents(old.path)[0][1])['held'], 0)
        with self.assertRaisesRegex(c.CodecError, 'changed journal position'):
            self.enable(old, old_reference, old_cut, self.archive)
        with self.assertRaisesRegex(c.CodecError, 'wrong FM position'):
            self.build(final)
        self.reference = self.steps[2][2]
        fresh, report = self.build(final)
        self.assertEqual(report['checkpoint'], len(self.reference['events']))
        self.assertEqual(self.contents(fresh.path), expected)
        self.assertEqual(c.decode(expected[0][1])['held'], 0)
        self.assertEqual(fresh.recover(self.reference)['status'], 'REPLAY')
        self.assertFalse(self.path.exists())

    def test_corrupt_source_is_not_needed_or_overwritten(self):
        self.advance(0)
        expected = self.contents(self.path)
        self.log.retire_original()
        cut = self.cut()
        self.path.write_bytes(b'broken local database')
        with self.assertRaises(sqlite3.DatabaseError):
            self.old.recover(self.reference)
        with self.assertRaisesRegex(c.CodecError, 'already exists'):
            self.build(cut, self.path.name)
        fresh, _ = self.build(cut)
        self.assertEqual(self.contents(fresh.path), expected)
        self.assertEqual(self.path.read_bytes(), b'broken local database')
        with closing(sqlite3.connect(fresh.path)) as db:
            db.execute('UPDATE projection SET state=?', (c.encode({}),))
            db.commit()
        with self.assertRaisesRegex(c.CodecError, 'projection conflict'):
            self.enable(fresh, self.reference, cut, self.archive)

    def test_staged_only_is_indistinguishable_without_inventory(self):
        before = self.cut(complete=False)
        self.old.hook = stop_at('STAGED')
        with self.assertRaises(OSError):
            self.submit()
        self.assertEqual(before, self.cut(complete=False))
        self.path.unlink()
        self.log.retire_original()
        partial = self.cut(complete=False)
        historical, report = self.build(partial, 'partial')
        self.assertEqual((report['known_pending'], report['inventory_supplied']), (0, False))
        with self.assertRaisesRegex(c.CodecError, 'coverage required'):
            self.enable(historical, self.reference, partial, self.archive)
        cut = self.cut()
        fresh, report = self.build(cut)
        self.assertEqual(report['known_pending'], 1)
        with self.assertRaisesRegex(c.CodecError, 'unresolved'):
            self.enable(fresh, self.reference, cut, self.archive)
        proposal = c.decode(cut.inventory[0])
        self.log.exclude_before_registration(c.encode(dict(stream=self.manifest['stream'], proposal=proposal)))
        self.assertEqual(fresh.recover(self.reference)['last']['outcome'], 'EXCLUDED')
        current = self.cut()
        self.assertEqual(self.enable(fresh, self.reference, current, self.archive), 'ENABLED')
        self.assertEqual(c.decode(self.submit(fresh))['proposal']['generation'], 2)

    def test_registered_pending_reconciles_before_activation(self):
        token = self.submit()
        self.log.retire_original()
        cut = self.cut()
        self.path.unlink()
        fresh, report = self.build(cut)
        self.assertEqual(report['known_pending'], 1)
        with self.assertRaisesRegex(c.CodecError, 'unresolved'):
            self.enable(fresh, self.reference, cut, self.archive)
        self.log.finalize_proposal(token, 'APPLIED')
        with self.assertRaisesRegex(c.CodecError, 'changed journal position'):
            self.enable(fresh, self.reference, cut, self.archive)
        self.assertEqual(fresh.recover(self.reference)['status'], 'WAIT')
        self.reference = self.steps[0][2]
        self.assertEqual(fresh.recover(self.reference)['status'], 'RECOVERED')
        self.assertEqual(self.enable(fresh, self.reference, self.cut(), self.archive), 'ENABLED')
        task = c.decode(self.contents(fresh.path)[0][1])['tasks'][self.rid]
        self.assertEqual(list(task['queries'].values()), [1])

    def test_archive_loss_and_same_position_conflict(self):
        token = self.submit()
        self.log.finalize_proposal(token, 'EXCLUDED')
        self.log.retire_original()
        cut = self.cut()
        fresh, _ = self.build(cut)
        with closing(sqlite3.connect(self.archive.path)) as db:
            db.execute('DELETE FROM proposals')
            db.commit()
        with self.assertRaisesRegex(c.CodecError, 'archive changed'):
            self.enable(fresh, self.reference, cut, self.archive)
        with self.assertRaisesRegex(c.CodecError, 'unmatched backend'):
            self.build(replace(cut, inventory=()), 'bad')
        with self.assertRaisesRegex(c.CodecError, 'different registered'):
            other = c.encode(dict(c.decode(cut.inventory[0]), writer='bob'))
            self.build(replace(cut, inventory=(other,)), 'bad')
        with closing(sqlite3.connect(self.log.path)) as db:
            db.execute('UPDATE journal SET entry=? WHERE pos=2',
                       (c.encode(dict(c.decode(cut.journal[1]), op='APPLIED')),))
            db.commit()
        with self.assertRaisesRegex(c.CodecError, 'journal rollback or conflict'):
            self.build(cut, 'bad')
        self.assertFalse((self.root / 'bad').exists())

    def test_atomic_takeover_and_late_old_dispatch(self):
        early = self.cut()
        old_copy, _ = self.build(early, 'early')
        with self.assertRaisesRegex(c.CodecError, 'not retired'):
            self.enable(old_copy, self.reference, early, self.archive)
        self.log.retire_original()
        cut = self.cut()
        entries = [self.build(cut, name)[0] for name in ('one', 'two')]
        for entry in entries:
            with self.assertRaisesRegex(c.CodecError, 'inactive'):
                self.submit(entry)
        start = Barrier(2)

        def compete(entry):
            start.wait()
            try:
                return self.enable(entry, self.reference, cut, self.archive)
            except c.CodecError as error:
                self.assertIn('already replaced', str(error))
                return 'BLOCKED'

        with ThreadPoolExecutor(2) as pool:
            result = list(pool.map(compete, entries))
        self.assertCountEqual(result, ['ENABLED', 'BLOCKED'])
        for entry in (self.old, entries[result.index('BLOCKED')]):
            with self.assertRaisesRegex(c.CodecError, 'inactive'):
                self.submit(entry)
        with self.assertRaisesRegex(c.CodecError, 'inactive'):
            self.log.register(self.rid, 'bob', 'delayed', 1, b'late', 1)
        token = self.submit(entries[result.index('ENABLED')])
        self.assertEqual(self.log.resolve(token), 'PENDING')

    def test_cut_changed_between_rebuild_and_activation(self):
        self.log.retire_original()
        cut = self.cut()
        entry, _ = self.build(cut)
        self.log.change_writers(self.rid, ['bob'])
        with self.assertRaisesRegex(c.CodecError, 'changed journal position'):
            self.enable(entry, self.reference, cut, self.archive)
        with self.assertRaisesRegex(c.CodecError, 'inactive'):
            self.submit(entry)
        with self.assertRaisesRegex(c.CodecError, 'wrong reconstruction scope'):
            self.build(replace(cut, origin=b'other'), 'wrong')

    def test_matched_historical_stores_are_not_current_evidence(self):
        self.log.retire_original()
        prior = self.cut()
        self.log.change_writers(self.rid, ['bob'])
        latest = self.cut()
        # Simulate both the data and the backend control position reverting to an old cut.
        with closing(sqlite3.connect(self.log.path)) as db:
            db.execute('DELETE FROM journal WHERE pos>?', (len(prior.journal),))
            db.execute('UPDATE control SET last=?', (len(prior.journal),))
            db.commit()
        with self.assertRaisesRegex(c.CodecError, 'journal rollback or conflict'):
            self.build(latest)
        entry, report = self.build(prior)
        self.assertEqual(report['log_position'], len(prior.journal))
        with self.assertRaisesRegex(c.CodecError, 'no matching current'):
            activate(entry, self.reference, prior, self.archive)
        with self.assertRaisesRegex(c.CodecError, 'no matching current'):
            self.enable(entry, self.reference, prior, self.archive)
        with self.assertRaisesRegex(c.CodecError, 'inactive'):
            self.submit(entry)

    def test_interrupted_rebuild_and_lost_enable_reply(self):
        self.advance(0)
        self.log.retire_original()
        cut = self.cut()
        for point in ('AFTER_INTENTS', 'BEFORE_PUBLICATION'):
            with self.assertRaisesRegex(OSError, point):
                self.build(cut, hook=stop_at(point))
            self.assertFalse((self.root / 'candidate').exists())
        entry, _ = self.build(cut)
        for point in ('BEFORE_ENABLE_COMMIT', 'AFTER_ENABLE_COMMIT'):
            with self.assertRaisesRegex(OSError, point):
                self.enable(entry, self.reference, cut, self.archive, hook=stop_at(point))
        self.assertEqual(self.enable(entry, self.reference, cut, self.archive), 'REPLAY')
        with self.log._transaction() as (log, _):
            self.assertEqual(len(log.records), len(cut.journal)+1)


if __name__ == '__main__':
    unittest.main()
