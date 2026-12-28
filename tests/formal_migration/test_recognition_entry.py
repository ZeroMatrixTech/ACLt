# SPDX-License-Identifier: Apache-2.0
"""Conditional authority trials. No production service or live credentials."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import runpy
import sqlite3
import tempfile
import unittest

from tools.verification_profile import codec as c


HERE = Path(__file__).resolve().parent
recognition = runpy.run_path(str(HERE/'recognition_trial.py'))
Scope, Grant, Record, Confirmation, Recognition, compare = (
    recognition[name] for name in ('Scope', 'Grant', 'Record', 'Confirmation', 'Recognition', 'compare'))
retention = runpy.run_path(str(HERE/'test_retention_entry.py'))
Evidence, OrderedLog, Witness, Pair, RecoveryTrial, prefix, rebuild, activate = (
    retention[k] for k in ('Evidence', 'OrderedLog', 'Witness', 'Pair', 'RecoveryTrial',
                           'prefix', 'rebuild', 'activate'))
SOURCES = ('north', 'south', 'west')


class Fixture:
    """Independent harness inputs, frozen until explicitly updated by the test."""
    def __init__(self):
        self.now = 12
        self.grants, self.records, self.latest = {}, {}, None
        self.gate = Recognition('offline', SOURCES, lambda: self.now, lambda _: self.grants,
                                lambda _: self.records, lambda _: self.latest)

    def publish(self, purpose, cut, *prior):
        self.scope = Scope('offline', cut.origin, cut.layout, purpose)
        self.grants = {s: Grant(s, self.scope, 10, 20) for s in SOURCES}
        self.records = {s: (Record(s, self.scope, self.now, cut),) for s in SOURCES}
        self.latest = Confirmation(self.scope, self.now, (*prior, cut))

    def assess(self, cut):
        return compare(self.scope, cut, self.now, SOURCES, self.grants, self.records, self.latest)


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.old = Evidence(b'scope', (b'first',), (), b'state', (), b'locations')
        self.cut = replace(self.old, journal=(b'first', b'next'), inventory=(b'proposal',))
        self.f.publish('ENABLE', self.cut, self.old)

    def test_explicit_grant_and_operation(self):
        f = self.f
        self.assertEqual(f.assess(self.cut).status, 'MATCH')
        grant = f.grants.pop('west')
        self.assertEqual(f.assess(self.cut).status, 'UNVERIFIED')
        for field in (dict(purpose='PUBLISH'), dict(purpose='REPAIR'), dict(deployment='different'),
                      dict(origin=b'elsewhere'), dict(layout=b'other')):
            f.grants['west'] = replace(grant, scope=replace(f.scope, **field))
            self.assertNotEqual(f.assess(self.cut).status, 'MATCH')
        f.grants['west'] = grant
        f.records['west'] = f.records['north']
        self.assertEqual(f.assess(self.cut).status, 'CONFLICT')

    def test_clock_revocation_and_expiry(self):
        f = self.f
        grant = f.grants['north']
        for fields, ok in ((dict(start=12), True), (dict(end=12), False), (dict(start=13), False),
                           (dict(revoked_at=12), False), (dict(revoked_at=13), True)):
            f.grants['north'] = replace(grant, **fields)
            self.assertEqual(f.assess(self.cut).status == 'MATCH', ok)
        f.grants['north'] = grant
        f.now += 1
        self.assertEqual(f.assess(self.cut).status, 'UNVERIFIED')
        f.now -= 1
        f.latest = replace(f.latest, at=11)
        self.assertEqual(f.assess(self.cut).status, 'UNVERIFIED')

    def test_history_does_not_replace_required_source(self):
        f = self.f
        current = f.records['west']
        past = Record('west', f.scope, 11, self.old, current=False)
        f.records['west'] = (past,)
        self.assertEqual(f.assess(self.cut).status, 'UNVERIFIED')
        f.records['west'] = (*current, past)
        result = f.assess(self.cut)
        self.assertEqual(result.status, 'MATCH')
        self.assertIn('west historical', result.details)
        f.records['west'] = (replace(past, at=f.now, current=True), *current)
        self.assertEqual(f.assess(self.cut).status, 'CONFLICT')

    def test_no_majority_or_longest_history(self):
        f = self.f
        west, = f.records['west']
        for other in (replace(self.cut, state=b'other'), replace(self.cut, inventory=(b'other',)),
                      replace(self.cut, journal=(b'first', b'fork')),
                      replace(self.cut, journal=self.cut.journal + (b'newest',))):
            f.records['west'] = (replace(west, evidence=other),)
            self.assertEqual(f.assess(self.cut).status, 'CONFLICT')
        f.records.pop('west')
        f.records['north'] *= 3
        self.assertEqual(f.assess(self.cut).status, 'UNVERIFIED')

    def test_unavailable_inputs_do_not_reuse_an_old_match(self):
        def offline(_):
            raise FileNotFoundError('confirmation unavailable')
        for field, read in (('confirmation', offline), ('clock', lambda: None),
                            ('grants', lambda _: None), ('records', lambda _: None)):
            f = Fixture()
            f.publish('ENABLE', self.cut)
            with f.gate.guard('ENABLE', self.cut):
                pass
            setattr(f.gate, field, read)
            with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
                with f.gate.guard('ENABLE', self.cut):
                    self.fail('unexpected approval')

    def test_visible_fork_remains_a_conflict_without_latest(self):
        f = self.f
        f.latest = None
        f.records['west'] = (Record('west', f.scope, 11,
                                    replace(self.old, journal=(b'fork',)), current=False),)
        verdict = f.assess(self.cut)
        self.assertEqual(verdict.status, 'CONFLICT')
        self.assertIn('incompatible source histories', verdict.details)
        self.assertIn('no independent confirmation', verdict.details)

    def test_fork_and_joint_rollback(self):
        f = self.f
        latest = f.latest
        for wrong in (replace(self.old, journal=(b'fork',)), replace(self.old, state=b'changed'),
                      replace(self.old, inventory=(b'not-the-same',))):
            f.latest = replace(latest, history=(wrong, self.cut))
            self.assertEqual(f.assess(self.cut).status, 'CONFLICT')
        f.publish('ENABLE', self.old)
        f.latest = latest
        self.assertEqual(f.assess(self.old).status, 'CONFLICT')
        f.latest = None
        self.assertEqual(f.assess(self.old).status, 'UNVERIFIED')


class EntryRecognitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        inputs = retention['RetentionTests']
        inputs.setUpClass()
        cls.addClassCleanup(inputs.doClassCleanups)
        cls.cfg, cls.rid, cls.initial = inputs.cfg, inputs.rid, inputs.initial
        cls.request, cls.when = inputs.request, inputs.when

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.f = Fixture()
        self.manifest = dict(stream='authority', deployment='offline', routes={
            self.rid: dict(slots=['worker'], funds=['account'], writers=['alice'])})
        self.log = OrderedLog(self.root/'journal', self.manifest, create=True, recognition=self.f.gate)
        self.old = RecoveryTrial(self.root/'old', self.log, self.cfg, self.initial, create=True)
        self.pair = Pair(self.old.origin, self.old.path, [self.root/'a', self.root/'b'], create=True)
        self.pair.witness = Witness(self.root/'witness', self.pair.layout)
        self.old.archive = self.pair
        self.log.configure_retention(self.pair.layout)

    def capture(self):
        with self.log._transaction() as (state, _):
            return Evidence(self.old.origin, tuple(state.records), prefix(self.initial),
                            self.initial['state'], self.pair.witness.inventory(self.pair.original_layout),
                            self.pair.layout)

    def build(self, cut):
        path = self.root/'new'
        report = rebuild(path, self.log, self.cfg, self.initial, self.initial, cut)
        self.assertFalse(report['writable'])
        self.assertEqual(report['log_position'], len(cut.journal))
        return RecoveryTrial(path, self.log, self.cfg, self.initial, archive=self.pair)

    def submit(self, entry=None):
        return (entry or self.old).submit(self.initial, self.request, self.when, 'alice', 'query')

    def test_static_callback_cannot_approve_replacement(self):
        self.log.retire_original()
        cut = self.capture()
        entry = self.build(cut)
        self.f.publish('ENABLE', cut)
        self.f.latest = None
        with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
            activate(entry, self.initial, cut, self.pair, current=lambda: cut)
        self.f.publish('ENABLE', cut)
        self.f.grants.pop('west')
        with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
            activate(entry, self.initial, cut, self.pair, current=lambda: cut)
        self.assertEqual(self.capture(), cut)
        self.f.publish('ENABLE', cut)
        self.assertEqual(activate(entry, self.initial, cut, self.pair), 'ENABLED')

    def test_change_during_handover_rolls_back(self):
        self.log.retire_original()
        cut = self.capture()
        entry = self.build(cut)
        self.f.publish('ENABLE', cut)

        def expire(point):
            if point == 'BEFORE_ENABLE_COMMIT':
                self.f.now += 1

        with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
            activate(entry, self.initial, cut, self.pair, hook=expire)
        self.assertEqual(self.capture(), cut)
        with self.log._transaction() as (log, _):
            self.assertIsNone(log.active_entry)

    def test_missing_before_and_after_staging_preserves_obligation(self):
        before = self.capture()
        self.f.publish('WRITE', before)
        self.f.latest = None
        with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
            self.submit()
        self.assertEqual(self.capture(), before)
        self.f.publish('WRITE', before)

        def lose(point):
            if point == 'STAGED':
                self.f.publish('WRITE', self.capture(), before)
                self.f.latest = None

        self.old.hook = lose
        with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
            self.submit()
        staged = self.capture()
        self.assertEqual(len(staged.inventory), 1)
        self.assertEqual(staged.journal, before.journal)
        self.assertTrue(self.old.recover(self.initial)['pending'])
        self.log.exclude_before_registration(c.encode(dict(stream=self.manifest['stream'],
                                                          proposal=c.decode(staged.inventory[0]))))
        self.f.publish('WRITE', self.capture(), before, staged)
        self.f.latest = None
        with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
            self.old.recover(self.initial)
        with closing(sqlite3.connect(self.old.path)) as db:
            self.assertEqual(db.execute('SELECT fact FROM intents').fetchall(), [(None,)])
        self.f.publish('WRITE', self.capture())
        self.assertEqual(self.old.recover(self.initial)['last']['outcome'], 'EXCLUDED')

    def test_stale_claim_plus_missing_confirmation_stops_dispatch(self):
        before = self.capture()
        self.f.publish('WRITE', before)

        def stale(point):
            if point == 'STAGED':
                self.f.latest = None

        self.old.hook = stale
        with self.assertRaisesRegex(c.CodecError, 'CONFLICT .*no independent confirmation'):
            self.submit()
        self.assertEqual(self.capture().journal, before.journal)
        self.assertTrue(self.old.recover(self.initial)['pending'])

    def test_confirmed_write_and_reopen_without_deployment(self):
        before = self.capture()
        missing = OrderedLog(self.log.path, self.manifest)
        reopened = RecoveryTrial(self.old.path, missing, self.cfg, self.initial, archive=self.pair)
        with self.assertRaisesRegex(c.CodecError, 'recognition deployment'):
            self.submit(reopened)
        self.f.publish('WRITE', before)

        def update(point):
            if point == 'STAGED':
                self.f.publish('WRITE', self.capture(), before)

        self.old.hook = update
        self.assertEqual(self.log.resolve(self.submit()), 'PENDING')

    def test_repair_requires_its_own_scope(self):
        self.f.publish('WRITE', self.capture())

        def stop(point):
            if point == 'STAGED':
                raise OSError('stopped')

        self.old.hook = stop
        with self.assertRaises(OSError):
            self.submit()
        self.log.retire_original()
        cut = self.capture()
        self.pair.paths[1].unlink()

        def run():
            return self.pair.repair(self.root/'repaired', self.log, self.cfg, self.initial,
                                    self.initial, cut, current=lambda: cut)

        self.f.publish('ENABLE', cut)
        with self.assertRaisesRegex(c.CodecError, 'CONFLICT'):
            run()
        self.f.publish('REPAIR', cut)
        self.f.latest = None
        with self.assertRaisesRegex(c.CodecError, 'UNVERIFIED'):
            run()
        self.assertFalse((self.root/'repaired').exists())
        self.f.publish('REPAIR', cut)
        replacement = run()
        self.assertTrue(all(path.is_file() for path in replacement.paths))

    def test_local_rollback_with_all_sources_agreeing(self):
        self.log.retire_original()
        historical = self.capture()
        self.log.change_writers(self.rid, ['bob'])
        latest = self.capture()
        # Independent position is retained outside the simulated local rollback.
        self.f.publish('ENABLE', latest, historical)
        independent = self.f.latest
        with closing(sqlite3.connect(self.log.path)) as db:
            db.execute('DELETE FROM journal WHERE pos>?', (len(historical.journal),))
            db.execute('UPDATE control SET last=?', (len(historical.journal),))
            db.commit()
        self.f.publish('ENABLE', historical)
        self.f.latest = independent
        entry = self.build(historical)
        with self.assertRaisesRegex(c.CodecError, 'differs from latest'):
            activate(entry, self.initial, historical, self.pair, current=lambda: historical)
        self.assertEqual(self.capture(), historical)


if __name__ == '__main__':
    unittest.main()
