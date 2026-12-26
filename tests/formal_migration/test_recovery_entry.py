# SPDX-License-Identifier: Apache-2.0
"""Terminate disposable workers with os._exit. No RPC, mainnet, execution or real payment."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import unittest

from tools.formal_migration import s2_evidence
from tools.verification_profile import codec as c


HERE = Path(__file__).resolve().parent
OrderedLog = runpy.run_path(str(HERE / 'ordered_entry_trial.py'))['OrderedLog']
RecoveryTrial = runpy.run_path(str(HERE / 'recovery_entry_trial.py'))['RecoveryTrial']

WORKER = """
import os, runpy, sys
from tools.verification_profile import codec as c
h = runpy.run_path(sys.argv[1])
data = c.decode(sys.stdin.buffer.read())
def fault(point):
    if point == data['stop']:
        os._exit(73)
log = h['OrderedLog'](data['log'], data['manifest'])
if data['action'] == 'finish':
    log.finalize_proposal(**data['args'])
    fault('FINAL')
else:
    trial = h['RecoveryTrial'](data['path'], log, data['config'], data['initial'], hook=fault)
    result = getattr(trial, data['action'])(**data['args'])
    sys.stdout.buffer.write(c.encode(result))
"""


class RestartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.authority = runpy.run_path(str(HERE / 'test_s3_authority.py'))['AuthorityTests']
        cls.authority.setUpClass()
        cls.addClassCleanup(cls.authority.doClassCleanups)

    def setUp(self):
        self.fm = self.authority()
        self.fm.setUp()
        self.addCleanup(self.fm.doCleanups)
        self.rid = self.fm.rid.hex()
        self.path = self.fm.ledger.path.with_name('projection.sqlite')
        self.manifest = dict(stream='restart-test-v1', routes={
            self.rid: dict(slots=['worker'], funds=['account'], writers=['alice', 'bob'])})
        self.log = OrderedLog(self.path.with_name('ordered.sqlite'), self.manifest, create=True)

    def begin(self):
        self.initial = self.export()
        self.entry = RecoveryTrial(self.path, self.log, self.fm.cfg, self.initial, create=True)

    def export(self):
        return s2_evidence.export(self.fm.ledger)

    def ask(self, op='QUERY'):
        return self.fm.request('requester', op, dict(receipt=self.fm.rid))

    def worker(self, action, stop='', **args):
        data = dict(path=str(self.path), log=str(self.log.path), manifest=self.manifest,
                    config=self.fm.cfg, initial=self.initial, stop=stop, action=action, args=args)
        result = subprocess.run([sys.executable, '-B', '-c', WORKER, str(Path(__file__).resolve())],
                                input=c.encode(data), capture_output=True, cwd=HERE.parents[1])
        self.assertEqual(result.returncode, 73 if stop else 0, result.stderr.decode())
        if stop:
            self.assertEqual(result.stdout, b'')
            return
        response = c.decode(result.stdout)
        self.assertFalse(response['authorization_granted'] or response['production_admission'])
        return response

    def snapshot(self):
        with closing(sqlite3.connect(self.path)) as db:
            return (db.execute('SELECT seq,state,seen,staged,done FROM projection').fetchone(),
                    db.execute('SELECT * FROM intents ORDER BY generation').fetchall())

    def confirmed(self):
        return c.decode(self.snapshot()[0][1])

    def identity(self):
        return c.encode(dict(stream=self.manifest['stream'], proposal=c.decode(self.snapshot()[1][-1][1])))

    def registered(self):
        # Independent backend fixture, even if the submitting process never received the handle.
        with self.log._transaction() as (log, _):
            pos = max(log.proposals)
            return c.encode(dict(stream=log.stream, position=pos, proposal=log.proposals[pos]))

    def test_dispatch_lost_handle_and_final_exclusion(self):
        self.begin()
        req = self.ask()
        self.worker('submit', 'DISPATCHED', reference=self.initial, request=req,
                    now=self.fm.now, writer='alice', key='query')
        token = self.registered()
        self.assertEqual(self.worker('recover', reference=self.initial)['status'], 'WAIT')
        self.assertEqual(self.log.resolve(token), 'PENDING')
        with self.assertRaisesRegex(c.CodecError, 'already registered'):
            self.log.exclude_before_registration(self.identity())
        with self.assertRaisesRegex(c.CodecError, 'outstanding'):
            self.entry.submit(self.initial, req, self.fm.now, 'alice', 'query')
        self.worker('finish', 'FINAL', handle=token, outcome='EXCLUDED')
        report = self.worker('recover', reference=self.initial)
        self.assertEqual(report['last']['outcome'], 'EXCLUDED')
        self.assertFalse(self.confirmed()['tasks'][self.rid]['queries'])
        later = self.entry.submit(self.initial, req, self.fm.now, 'alice', 'query')
        self.assertEqual(c.decode(later)['proposal']['generation'], 2)
        pending = self.entry.recover(self.initial)
        self.assertEqual(pending['status'], 'WAIT')
        self.assertNotIn('last', pending)
        self.assertEqual(self.log.resolve(later), 'PENDING')

    def test_staged_without_registration_never_resends(self):
        self.begin()
        self.worker('submit', 'STAGED', reference=self.initial, request=self.ask(),
                    now=self.fm.now, writer='bob', key='query')
        for _ in range(2):
            self.assertEqual(self.worker('recover', reference=self.initial)['status'], 'WAIT')
        with self.log._transaction() as (log, _):
            self.assertEqual(log.records, [])
        self.assertIsNone(self.snapshot()[1][0][2])
        identity = self.identity()
        with self.assertRaisesRegex(c.CodecError, 'wrong exclusion stream'):
            self.log.exclude_before_registration(c.encode(dict(c.decode(identity), stream='elsewhere')))
        for _ in range(2):
            self.assertEqual(self.log.exclude_before_registration(identity), 'EXCLUDED')
        late = c.decode(identity)['proposal']
        del late['op']
        with self.assertRaisesRegex(c.CodecError, 'excluded before registration'):
            self.log.register(**late)
        report = self.worker('recover', reference=self.initial)
        self.assertEqual(report['last']['outcome'], 'EXCLUDED')
        self.assertEqual(report['last']['generation'], 1)
        self.assertFalse(self.confirmed()['tasks'][self.rid]['queries'])
        later = self.entry.submit(self.initial, self.ask(), self.fm.now, 'bob', 'query')
        self.assertEqual(c.decode(later)['proposal']['generation'], 2)

    def test_registration_races_pre_exclusion(self):
        self.begin()
        self.worker('submit', 'STAGED', reference=self.initial, request=self.ask(),
                    now=self.fm.now, writer='alice', key='query')
        token = self.identity()
        proposal = c.decode(token)['proposal']
        del proposal['op']
        start = Barrier(2)

        def compete(register):
            backend = OrderedLog(self.log.path, self.manifest)
            start.wait()
            try:
                if register:
                    backend.register(**proposal)
                    return 'REGISTERED'
                return backend.exclude_before_registration(token)
            except c.CodecError as error:
                self.assertIn(str(error), ('already registered', 'excluded before registration'))
                return 'BLOCKED'

        with ThreadPoolExecutor(2) as pool:
            result = list(pool.map(compete, (True, False)))
        self.assertIn(result, [['REGISTERED', 'BLOCKED'], ['BLOCKED', 'EXCLUDED']])
        report = self.worker('recover', reference=self.initial)
        if result[0] == 'REGISTERED':
            self.assertEqual(report['status'], 'WAIT')
            self.assertEqual(self.log.resolve(self.registered()), 'PENDING')
        else:
            self.assertEqual(report['last']['outcome'], 'EXCLUDED')
        with self.log._transaction() as (log, _):
            self.assertEqual(len(log.records), 1)

    def test_pre_exclusion_of_unconfirmed_boundary(self):
        self.begin()
        self.fm.now = self.fm.deadline
        for writer in ('alice', 'bob'):
            self.log.seal(self.rid, 'FINALIZE', writer, self.fm.now)
        req = self.ask('S3_FINALIZE')
        self.worker('submit', 'STAGED', reference=self.initial, request=req, now=self.fm.now,
                    writer='bob', key='final')
        identity = self.identity()
        self.log.exclude_before_registration(identity)
        with self.assertRaisesRegex(c.CodecError, 'excluded before boundary'):
            self.log.commit(c.decode(identity)['proposal']['ticket'])
        self.assertEqual(self.worker('recover', reference=self.initial)['last']['outcome'], 'EXCLUDED')
        self.assertGreater(self.confirmed()['held'], 0)
        self.assertFalse(self.confirmed()['tasks'][self.rid]['audit']['decision'])
        self.entry.submit(self.initial, req, self.fm.now, 'bob', 'final')
        self.fm.send(req)
        report = self.worker('recover', reference=self.export())
        self.assertEqual(report['last']['generation'], 2)
        self.assertEqual(report['last']['outcome'], 'APPLIED')

    def test_mismatched_exclusion_cannot_clear_intent(self):
        self.begin()
        self.worker('submit', 'STAGED', reference=self.initial, request=self.ask(),
                    now=self.fm.now, writer='alice', key='query')
        other = c.decode(self.identity())
        other['proposal']['request'] = b'different'
        self.log.exclude_before_registration(c.encode(other))
        before = self.snapshot()
        with self.assertRaisesRegex(c.CodecError, 'different registered proposal'):
            self.entry.recover(self.initial)
        self.assertEqual(self.snapshot(), before)

    def test_query_commit_crash_and_receipt_replay(self):
        self.begin()
        req = self.ask()
        token = self.entry.submit(self.initial, req, self.fm.now, 'alice', 'query')
        self.fm.send(req)
        final = self.export()
        self.worker('finish', 'FINAL', handle=token, outcome='APPLIED')
        self.assertEqual(self.worker('recover', reference=self.initial)['status'], 'WAIT')
        before = self.snapshot()
        for stop in ('PROJECTION_WRITTEN', 'BEFORE_COMMIT'):
            self.worker('recover', stop, reference=final)
            self.assertEqual(self.snapshot(), before)
        self.worker('recover', 'AFTER_COMMIT', reference=final)
        committed = self.snapshot()
        self.assertEqual(committed[0][0], len(final['events']))
        self.assertEqual(list(self.confirmed()['tasks'][self.rid]['queries'].values()), [1])
        for _ in range(2):
            result = self.worker('recover', reference=final)
            self.assertEqual(result['status'], 'REPLAY')
            self.assertEqual(c.encode(result['last']), committed[1][0][2])
            self.assertEqual(self.snapshot(), committed)
        with self.log._transaction() as (log, _):
            self.assertEqual(len(log.records), 2)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('UPDATE intents SET fact=NULL')
            db.commit()
        with self.assertRaisesRegex(c.CodecError, 'missing intent or receipt'):
            self.entry.recover(final)

    def test_late_result_recovery_preserves_time_and_cost(self):
        fm = self.fm
        start = fm.start('AUDITOR')
        self.begin()
        fm.now = fm.deadline - 1
        req = fm.request('auditor', 'S3_RESULT', fm.result_body('AUDITOR', start))
        token = self.entry.submit(self.initial, req, fm.now, 'alice', 'result')
        fm.send(req)
        fm.now = fm.deadline + 1
        self.worker('finish', 'FINAL', handle=token, outcome='APPLIED')
        self.assertEqual(self.confirmed()['tasks'][self.rid]['audit']['accepted_cost'], 0)
        final = self.export()
        report = self.worker('recover', reference=final)
        self.assertEqual(report['status'], 'RECOVERED')
        self.assertEqual(report['last']['validated_at'], fm.deadline - 1)
        replay = self.worker('recover', reference=final)
        self.assertEqual(replay['last'], report['last'])
        audit = self.confirmed()['tasks'][self.rid]['audit']
        slot = audit['slots']['AUDITOR']
        self.assertEqual(slot['received_at'], fm.deadline - 1)
        self.assertGreater(slot['cost'], 0)
        self.assertEqual(slot['cost'], audit['accepted_cost'])

    def test_terminal_then_settlement_ack_loss(self):
        self.begin()
        self.fm.now = self.fm.deadline
        reference = self.initial
        for phase in ('FINALIZE', 'SETTLE'):
            req = self.ask('S3_' + phase)
            for writer in ('alice', 'bob'):
                self.log.seal(self.rid, phase, writer, self.fm.now)
            self.worker('submit', 'DISPATCHED', reference=reference, request=req,
                        now=self.fm.now, writer='alice', key=phase)
            self.fm.send(req)
            reference = self.export()
            self.assertGreater(self.confirmed()['held'], 0)
            self.worker('recover', 'AFTER_COMMIT', reference=reference)
            saved = self.snapshot()
            self.assertEqual(self.worker('recover', reference=reference)['status'], 'REPLAY')
            self.assertEqual(saved, self.snapshot())
            self.fm.now += 1
        self.assertEqual(self.confirmed()['held'], 0)
        self.assertEqual(len(self.snapshot()[1]), 2)
        self.assertEqual(len(reference['events']), len(self.initial['events']) + 2)
        with self.log._transaction() as (log, _):
            self.assertEqual(len(log.committed), 2)

    def test_wrong_trace_backend_and_local_conflict_stop(self):
        self.begin()
        req = self.ask()
        token = self.entry.submit(self.initial, req, self.fm.now, 'alice', 'query')
        self.log.finalize_proposal(token, 'APPLIED')
        self.fm.send(self.ask())
        before = self.snapshot()
        with self.assertRaisesRegex(c.CodecError, 'wrong FM confirmation'):
            self.entry.recover(self.export())
        alternate = OrderedLog(self.path.with_name('alternate.sqlite'), self.manifest, create=True)
        with self.assertRaisesRegex(c.CodecError, 'different recovery context'):
            RecoveryTrial(self.path, alternate, self.fm.cfg, self.initial).recover(self.initial)
        self.assertEqual(self.snapshot(), before)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('UPDATE projection SET state=?', (c.encode({}),))
            db.commit()
        bad = self.snapshot()
        with self.assertRaisesRegex(c.CodecError, 'local projection conflict'):
            self.entry.recover(self.initial)
        self.assertEqual(self.snapshot(), bad)

    def test_backend_cannot_forget_observed_registration(self):
        self.begin()
        self.entry.submit(self.initial, self.ask(), self.fm.now, 'bob', 'query')
        self.assertTrue(self.entry.recover(self.initial)['pending'])
        before = self.snapshot()
        with closing(sqlite3.connect(self.log.path)) as db:
            db.execute('DELETE FROM journal')
            db.execute('UPDATE control SET last=0')
            db.commit()
        with self.assertRaisesRegex(c.CodecError, 'backend rollback'):
            self.entry.recover(self.initial)
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
