# SPDX-License-Identifier: Apache-2.0
"""Two retention positions, an external fixture, one ordered test backend."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from tools.formal_migration import s2_evidence
from tools.verification_profile import codec as c


HERE = Path(__file__).resolve().parent
OrderedLog = runpy.run_path(str(HERE/'ordered_entry_trial.py'))['OrderedLog']
module = runpy.run_path(str(HERE/'retention_trial.py'))
Pair, base = module['Pair'], module['base']
RecoveryTrial, Evidence, prefix, rebuild, activate = (
    base[name] for name in ('RecoveryTrial', 'Evidence', 'prefix', 'rebuild', 'activate'))


class Witness:
    """Test oracle recording inputs before either replica is written. Never rebuilt from replicas."""
    def __init__(self, path, layout=None):
        self.path = Path(path)
        if layout is not None:
            with self.path.open('xb') as f:
                f.write(c.encode(dict(layout=layout, rows=[])))

    def inventory(self, layout):
        data = c.decode(self.path.read_bytes())
        c.need(data['layout'] == layout, 'wrong witness scope')
        return tuple(data['rows'])

    def observe(self, layout, generation, proposal):
        prior = self.inventory(layout)
        c.need(generation == len(prior)+1, 'witness generation')
        self.path.write_bytes(c.encode(dict(layout=layout, rows=[*prior, proposal])))


def worker():
    data = c.decode(sys.stdin.buffer.read())
    root = Path(data['root'])
    log = OrderedLog(root/'ordered', data['manifest'])
    trial = RecoveryTrial(root/'old', log, data['config'], data['initial'])

    def interrupt(point):
        if point == data['stop']:
            os._exit(73)

    trial.archive = Pair(trial.origin, trial.path, [root/'a', root/'b'],
                         witness=Witness(root/'witness'), hook=interrupt)
    trial.submit(data['initial'], data['request'], data['when'], 'alice', 'query')


class RetentionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        authority = runpy.run_path(str(HERE/'test_s3_authority.py'))['AuthorityTests']
        authority.setUpClass()
        cls.addClassCleanup(authority.doClassCleanups)
        fm = authority()
        fm.setUp()
        cls.addClassCleanup(fm.doCleanups)
        cls.cfg, cls.rid, cls.when = fm.cfg, fm.rid.hex(), fm.now
        cls.initial = s2_evidence.export(fm.ledger)
        cls.request = fm.request('requester', 'QUERY', dict(receipt=fm.rid))
        cls.other = fm.request('requester', 'QUERY', dict(receipt=fm.rid))
        cls.deadline = fm.now = fm.deadline
        cls.final = fm.request('requester', 'S3_FINALIZE', dict(receipt=fm.rid))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = dict(stream='retention-trial', routes={
            self.rid: dict(slots=['worker'], funds=['account'], writers=['alice'])})
        self.log = OrderedLog(self.root/'ordered', self.manifest, create=True)
        self.old = RecoveryTrial(self.root/'old', self.log, self.cfg, self.initial, create=True)
        self.files = [self.root/'a', self.root/'b']
        self.pair = Pair(self.old.origin, self.old.path, self.files, create=True)
        self.witness = Witness(self.root/'witness', self.pair.original_layout)
        self.pair.witness = self.witness
        self.old.archive = self.pair
        self.log.configure_retention(self.pair.layout)

    def cut(self, pair=None):
        pair = pair or self.pair
        with self.log._transaction() as (state, _):
            self.current = Evidence(self.old.origin, tuple(state.records), prefix(self.initial),
                                    self.initial['state'], self.witness.inventory(self.pair.original_layout),
                                    pair.layout)
            return self.current

    def crash(self, stop):
        data = dict(root=str(self.root), manifest=self.manifest, config=self.cfg,
                    initial=self.initial, request=self.request, when=self.when, stop=stop)
        result = subprocess.run([sys.executable, '-B', '-c',
                                 'import runpy,sys; runpy.run_path(sys.argv[1])["worker"]()', str(Path(__file__).resolve())],
                                cwd=HERE.parents[1], input=c.encode(data), capture_output=True)
        self.assertEqual(result.returncode, 73, result.stderr.decode())
        self.assertEqual(result.stdout, b'')
        with closing(sqlite3.connect(self.old.path)) as db:
            self.assertEqual(db.execute('SELECT * FROM intents').fetchall(), [])
        with self.log._transaction() as (state, _):
            self.assertFalse(state.proposals)

    def submit(self, entry=None, request=None):
        return (entry or self.old).submit(self.initial, request or self.request, self.when, 'alice', 'query')

    def exclude(self):
        proposal = c.decode(self.witness.inventory(self.pair.original_layout)[-1])
        self.log.exclude_before_registration(c.encode(dict(stream=self.manifest['stream'], proposal=proposal)))

    def repair(self, cut, folder='fresh'):
        return self.pair.repair(self.root/folder, self.log, self.cfg, self.initial, self.initial, cut,
                                current=lambda: self.current)

    def build(self, cut, pair):
        path = self.root/'candidate'
        rebuild(path, self.log, self.cfg, self.initial, self.initial, cut)
        return RecoveryTrial(path, self.log, self.cfg, self.initial, archive=pair)

    def enable(self, entry, cut, pair):
        return activate(entry, self.initial, cut, pair, current=lambda: self.current)

    def test_single_archive_lost_local_commit_regression(self):
        backend = OrderedLog(self.root/'legacy-log', self.manifest, create=True)
        local = self.root/'legacy-entry'
        entry = RecoveryTrial(local, backend, self.cfg, self.initial, create=True)
        saved = base['Archive'](self.root/'legacy-copy', create_for=entry.origin)
        entry.archive = saved

        def stop(point):
            if point == 'RETAINED':
                raise OSError('local staging interrupted')

        entry.hook = stop
        with self.assertRaisesRegex(OSError, 'local staging interrupted'):
            self.submit(entry)
        with saved.locked(entry.origin) as (_, rows):
            self.assertEqual(len(rows), 1)
        with closing(sqlite3.connect(local)) as db:
            self.assertEqual(db.execute('SELECT staged,done FROM projection').fetchone(), (0, 0))
        reopened = RecoveryTrial(local, backend, self.cfg, self.initial, archive=saved)
        report = reopened.recover(self.initial)
        self.assertEqual((report['status'], report['pending']), ('WAIT', True))
        with backend._transaction() as (log, _):
            self.assertEqual(log.records, [])
        with closing(sqlite3.connect(local)) as db:
            self.assertEqual(db.execute('SELECT generation,proposal,fact FROM intents').fetchall(),
                             [(1, rows[0], None)])

    def test_one_copy_survives_local_rollback(self):
        self.crash('COPY_1')
        for _ in range(2):
            report = self.old.recover(self.initial)
            self.assertEqual(report['status'], 'WAIT')
            self.assertTrue(report['pending'])
        with self.assertRaises(c.CodecError):
            self.submit(request=self.other)
        self.log.retire_original()
        cut = self.cut()
        self.assertEqual(self.pair.review(cut).missing, ((2, (1,)),))
        originals = [p.read_bytes() for p in self.files]
        restored = self.repair(cut)
        self.assertEqual(originals, [p.read_bytes() for p in self.files])
        approved = self.cut(restored)
        entry = self.build(approved, restored)
        with self.assertRaisesRegex(c.CodecError, 'unresolved'):
            self.enable(entry, approved, restored)
        self.exclude()
        self.assertEqual(entry.recover(self.initial)['last']['outcome'], 'EXCLUDED')
        self.assertEqual(self.enable(entry, self.cut(restored), restored), 'ENABLED')
        self.assertEqual(c.decode(self.submit(entry, self.other))['proposal']['generation'], 2)

    def test_both_copies_precede_local_commit(self):
        self.crash('COPY_2')
        trial = RecoveryTrial(self.old.path, self.log, self.cfg, self.initial)
        with self.assertRaisesRegex(c.CodecError, 'wrong retention layout'):
            self.submit(trial)
        with self.assertRaisesRegex(c.CodecError, 'reconcile retained'):
            self.submit(request=self.other)
        self.assertEqual(self.old.recover(self.initial)['status'], 'WAIT')
        self.assertEqual(self.pair.review(self.cut()).status, 'MATCH')
        self.exclude()
        report = self.old.recover(self.initial)
        self.assertEqual((report['last']['outcome'], report['last']['generation']), ('EXCLUDED', 1))
        self.assertEqual(c.decode(self.submit(request=self.other))['proposal']['generation'], 2)

    def test_delivery_rechecks_after_local_commit(self):
        def remove_copy(point):
            if point == 'STAGED':
                self.files[1].unlink()
        self.old.hook = remove_copy
        with self.assertRaisesRegex(c.CodecError, 'missing retention location'):
            self.submit()
        with self.log._transaction() as (state, _):
            self.assertFalse(state.proposals)
        self.assertEqual(self.old.recover(self.initial)['status'], 'WAIT')
        self.log.retire_original()
        self.assertEqual(self.pair.review(self.cut()).status, 'MISSING')

    def test_conflict_blocks_repair_and_takeover(self):
        self.crash('COPY_2')
        self.log.retire_original()
        self.exclude()
        cut = self.cut()
        entry = self.build(cut, self.pair)
        wrong = c.encode(dict(c.decode(cut.inventory[0]), key='different'))
        with closing(sqlite3.connect(self.files[1])) as db:
            db.execute('UPDATE proposals SET proposal=? WHERE g=1', (wrong,))
            db.commit()
        self.assertEqual(self.pair.review(cut).conflicts, (1,))
        with self.assertRaisesRegex(c.CodecError, 'CONFLICT'):
            self.repair(cut)
        with self.assertRaisesRegex(c.CodecError, 'retention mismatch'):
            self.enable(entry, cut, self.pair)
        with self.log._transaction() as (log, _):
            self.assertIsNone(log.active_entry)
        self.assertFalse((self.root/'fresh').exists())

    def test_joint_rollback_requires_independent_current_inventory(self):
        self.crash('COPY_2')
        self.log.retire_original()
        cut = self.cut()
        for path in self.files:
            with closing(sqlite3.connect(path)) as db:
                db.execute('DELETE FROM proposals')
                db.commit()
        self.assertEqual(self.pair.review(cut).missing, ((1, (1,)), (2, (1,))))
        self.assertEqual(self.pair.review(replace(cut, inventory=None)).status, 'UNVERIFIED')
        with self.assertRaisesRegex(c.CodecError, 'coverage required'):
            self.repair(replace(cut, inventory=None))
        self.current = replace(cut, inventory=())
        stale = self.build(self.current, self.pair)
        with self.assertRaisesRegex(c.CodecError, 'retention mismatch'):
            self.enable(stale, self.current, self.pair)
        with self.log._transaction() as (state, _):
            self.assertIsNone(state.active_entry)
        with self.assertRaisesRegex(c.CodecError, 'no independent current'):
            self.repair(cut)
        self.current = cut
        restored = self.repair(cut)
        self.assertEqual(restored.review(self.cut(restored)).status, 'MATCH')
        self.assertEqual(self.old.recover(self.initial)['status'], 'WAIT')

    def test_gap_is_filled_only_in_new_files(self):
        for _ in range(3):
            token = self.submit()
            self.log.finalize_proposal(token, 'EXCLUDED')
            self.old.recover(self.initial)
        self.log.retire_original()
        cut = self.cut()
        with closing(sqlite3.connect(self.files[0])) as db:
            db.execute('DELETE FROM proposals WHERE g=2')
            db.commit()
        self.assertEqual(self.pair.review(cut).missing, ((1, (2,)),))
        restored = self.repair(cut)
        self.assertEqual(self.pair.review(cut).missing, ((1, (2,)),))
        approved = self.cut(restored)
        entry = self.build(approved, restored)
        with self.assertRaisesRegex(c.CodecError, 'approved layout'):
            self.enable(entry, cut, restored)
        self.current = cut
        with self.assertRaisesRegex(c.CodecError, 'no matching current'):
            self.enable(entry, approved, restored)
        self.current = approved
        self.assertEqual(self.enable(entry, approved, restored), 'ENABLED')

    def test_wrong_local_entry_and_missing_configuration(self):
        duplicate = RecoveryTrial(self.root/'different', self.log, self.cfg, self.initial,
                                  create=True, archive=self.pair)
        with self.assertRaisesRegex(c.CodecError, 'wrong original entry'):
            self.submit(duplicate)
        with closing(sqlite3.connect(self.log.path)) as db:
            db.execute('DELETE FROM journal')
            db.execute('UPDATE control SET last=0')
            db.commit()
        with self.assertRaisesRegex(c.CodecError, 'wrong retention layout'):
            self.submit()

    def test_two_matching_but_wrong_copies_do_not_win(self):
        self.crash('COPY_2')
        self.log.retire_original()
        cut = self.cut()
        other = c.encode(dict(c.decode(cut.inventory[0]), key='different'))
        for path in self.files:
            with closing(sqlite3.connect(path)) as db:
                db.execute('UPDATE proposals SET proposal=? WHERE g=1', (other,))
                db.commit()
        self.assertEqual(self.pair.review(cut).conflicts, (1,))
        with self.assertRaisesRegex(c.CodecError, 'CONFLICT'):
            self.repair(cut)

    def test_terminal_delivery_rechecks_retention(self):
        self.log.seal(self.rid, 'FINALIZE', 'alice', self.deadline)
        def change_second(point):
            if point == 'STAGED':
                with closing(sqlite3.connect(self.files[1])) as db:
                    db.execute('DELETE FROM proposals')
                    db.commit()
        self.old.hook = change_second
        with self.assertRaisesRegex(c.CodecError, 'retention mismatch'):
            self.old.submit(self.initial, self.final, self.deadline, 'alice', 'final')
        with self.log._transaction() as (state, _):
            self.assertFalse(state.committed)

    def test_same_file_and_wrong_owner(self):
        self.files[1].unlink()
        os.link(self.files[0], self.files[1])
        with self.assertRaisesRegex(c.CodecError, 'same retention file'):
            self.submit()
        self.files[1].unlink()
        wrong = Pair(self.old.origin, self.root/'elsewhere', self.files, witness=self.witness)
        with self.assertRaisesRegex(c.CodecError, 'wrong retention evidence'):
            wrong.review(self.cut())


if __name__ == '__main__':
    unittest.main()
