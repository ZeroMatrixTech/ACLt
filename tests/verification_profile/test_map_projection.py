# SPDX-License-Identifier: Apache-2.0
"""Isolated MAP-6 projection, crash recovery and interface tests for EF-7 / SV-100."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
import json
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.verification_profile import codec as c, map_projection as projection

ROOT = Path(__file__).resolve().parents[2]
LOG = runpy.run_path(str(Path(__file__).with_name('test_map_log.py')))
SCRIPT = ROOT / 'scripts/replay-map-log.py'


def fixture(count=3, version_revoked=True):
    case = LOG['fixture'](version_revoked=version_revoked)
    if count == 3:
        return case
    basis = case['basis']
    current, previous, now = {1: ('first-cut', 'empty', '4'), 2: ('earlier', 'first-cut', '6')}[count]
    for scope in (case['context'], case['policy'], basis['scope']):
        scope.update(checkpoint=current, evaluation_instant=now)
    if count == 1:
        case['policy']['rotation'] = None
    basis['covered_through'] = now
    entries = basis['current']['entries'][:count]
    basis['current'] = dict(id=current, entries=entries)
    basis['previous'] = dict(id=previous, entries=copy.deepcopy(entries[:-1]))
    f = case['frontier']
    f['frontier_event_ref'] = entries[-1]['event']['event_ref']
    binding = f['log_binding']
    LOG['change_payload'](binding['finalized_checkpoint'], checkpoint=current, previous=previous, count=count)
    pairs = []
    for row, proof in zip(f['event_records'], binding['event_inclusion_proofs'], strict=True):
        if c.decode(proof['canonical_bytes'])['position'] < count:
            LOG['change_payload'](proof, checkpoint=current)
            pairs.append((row, proof))
    f['event_records'], binding['event_inclusion_proofs'] = map(list, zip(*pairs))
    return case


def inputs(case):
    return dict(context=json.dumps(case['context']), policy=json.dumps(case['policy']),
                registration=c.encode(case['data']), assurance=c.encode(case['assurance']),
                basis=c.encode(case['basis']), frontier=c.encode(case['frontier']))


def snapshot(path):
    with closing(sqlite3.connect(path)) as db:
        return (db.execute('SELECT pos,body FROM map_events ORDER BY pos').fetchall(),
                db.execute('SELECT * FROM map_cuts ORDER BY rowid').fetchall(),
                db.execute('SELECT * FROM map_head').fetchall())


def cli(path, case, create=False, crash=None):
    command = [sys.executable, '-B']
    if crash:
        # Simulate actual process loss without running rollback handlers or returning a response.
        command.extend(['-c', """import os, runpy, sys
from tools.verification_profile import map_projection
point = sys.argv.pop(1)
map_projection._fault = lambda stage: os._exit(73) if stage == point else None
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name='__main__')""", crash])
    command.extend([str(SCRIPT), '--database', str(path)])
    if create:
        command.append('--create')
    names = dict(context='authorization-context', assurance='assurance-profile', policy='map-policy',
                 registration='registration', basis='map-log-basis', frontier='map-frontier')
    with tempfile.TemporaryDirectory() as output:
        for key, raw in inputs(case).items():
            file = Path(output) / key
            file.write_bytes(raw if isinstance(raw, bytes) else raw.encode())
            command.extend(['--' + names[key], str(file)])
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, check=False)
    if crash:
        if proc.returncode != 73:
            raise AssertionError((proc.returncode, proc.stdout, proc.stderr))
        return
    if proc.returncode not in (0, 1) or not proc.stdout:
        raise AssertionError((proc.returncode, proc.stderr))
    report = json.loads(proc.stdout)
    assert (proc.returncode == 0) == (report['status'] in ('COMMITTED', 'REPLAY'))
    return report


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'local.sqlite'

    def apply(self, case, status='COMMITTED', create=False):
        result = projection.apply_checkpoint(self.path, create=create, **inputs(case))
        self.assertEqual(result['status'], status, result)
        self.assertFalse(result['authorization_granted'] or result['production_admission'] or result['registry_write'])
        if status in ('BLOCKED', 'RECHECK_REQUIRED'):
            self.assertNotIn('state', result)
            self.assertNotIn('publication_for_new_use', result)
        return result

    def test_confirmed_revocation_applies_despite_new_use_rejection(self):
        first = self.apply(fixture(1), create=True)
        self.assertEqual(first['state']['published'], dict(actor='first', at='4'))
        self.assertNotIn('rotation', first['state'])
        second = self.apply(fixture(2))
        self.assertEqual(second['state']['rotation']['new'], 'next')
        self.assertFalse(second['state']['version_revoked'])
        third = self.apply(fixture())
        self.assertEqual(third['publication_for_new_use'], 'REJECT')
        self.assertTrue(third['state']['version_revoked'])
        self.assertEqual([x['appended'] for x in (first, second, third)], [1, 1, 1])
        self.assertEqual(self.apply(fixture(), 'REPLAY')['appended'], 0)
        self.assertEqual(len(snapshot(self.path)[0]), 3)

    def test_unknown_impact_and_prospective_key_revocation(self):
        case = fixture(version_revoked=False)
        row = case['basis']['current']['entries'][-1]['record']
        row['impact'] = 'UNKNOWN'
        result = self.apply(case, create=True)
        self.assertEqual(result['state']['key_revocations'], [row])
        self.assertFalse(result['state']['version_revoked'])
        self.assertEqual(result['publication_for_new_use'], 'UNVERIFIED')
        other = self.path.with_name('prospective.sqlite')
        self.assertEqual(cli(other, fixture(version_revoked=False), create=True)['publication_for_new_use'], 'MATCH')

    def test_no_write_without_authority_or_finality(self):
        self.apply(fixture(2), create=True)
        before = snapshot(self.path)
        for fault in ('finality', 'coverage', 'unknown', 'scope', 'proof', 'revoke_permission',
                      'grant', 'withdrawn_key', 'policy', 'backend', 'source'):
            with self.subTest(fault=fault):
                case = fixture(version_revoked=fault != 'withdrawn_key')
                basis = case['basis']
                if fault == 'finality':
                    basis['test_finalized'] = False
                elif fault == 'coverage':
                    basis['covered_through'] = '9'
                elif fault == 'unknown':
                    del basis['test_finalized']
                elif fault == 'scope':
                    case['context']['map']['version'][2] = '1'
                elif fault == 'proof':
                    case['frontier']['log_binding']['event_inclusion_proofs'].reverse()
                elif fault == 'revoke_permission':
                    basis['current']['entries'][-1]['record']['actor'] = 'first'
                elif fault == 'grant':
                    case['policy']['grants'].pop()
                elif fault == 'withdrawn_key':
                    basis['current']['entries'][-1]['record']['at'] = '4'
                elif fault == 'policy':
                    del case['policy']['history_complete']
                elif fault == 'backend':
                    case['assurance']['log_backend_ref']['version'][0] = 2
                else:
                    case['context']['source']['id'] = 'other'
                result = self.apply(case, 'BLOCKED')
                if fault == 'revoke_permission':
                    self.assertEqual(result['checks']['log'], 'MATCH')
                    self.assertEqual(result['checks']['revocation_evidence'], 'REJECT')
                self.assertEqual(snapshot(self.path), before)

    def test_no_cached_success_on_unconfirmed_retry(self):
        case = fixture()
        self.apply(case, create=True)
        before = snapshot(self.path)
        case['basis']['test_finalized'] = False
        self.apply(case, 'BLOCKED')
        self.assertEqual(snapshot(self.path), before)

    def test_rollback_fork_and_wrong_previous(self):
        self.apply(fixture(2), create=True)
        before = snapshot(self.path)
        self.assertIn('rollback', self.apply(fixture(1), 'BLOCKED')['reason'])
        case = fixture()
        for cut in ('current', 'previous'):
            case['basis'][cut]['entries'][0]['record']['at'] = '3'
        self.assertIn('prefix', self.apply(case, 'BLOCKED')['reason'])
        case = fixture()
        case['basis']['previous']['id'] = 'other'
        LOG['change_payload'](case['frontier']['log_binding']['finalized_checkpoint'], previous='other')
        self.assertIn('tip', self.apply(case, 'BLOCKED')['reason'])
        self.assertEqual(snapshot(self.path), before)
        self.apply(fixture())
        self.assertIn('prefix', self.apply(fixture(version_revoked=False), 'BLOCKED')['reason'])

    def test_sqlite_write_failure_is_atomic(self):
        self.apply(fixture(2), create=True)
        before = snapshot(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TRIGGER stop_write BEFORE UPDATE ON map_head BEGIN SELECT RAISE(ABORT,'write failure'); END")
        result = self.apply(fixture(), 'RECHECK_REQUIRED')
        self.assertIn('write failure', result['reason'])
        self.assertEqual(snapshot(self.path), before)

    def test_silently_skipped_write_is_not_committed(self):
        self.apply(fixture(2), create=True)
        before = snapshot(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TRIGGER skip_write BEFORE INSERT ON map_events BEGIN SELECT RAISE(IGNORE); END")
        self.assertIn('incomplete write', self.apply(fixture(), 'BLOCKED')['reason'])
        self.assertEqual(snapshot(self.path), before)

    def test_interrupted_process_and_lost_ack(self):
        cli(self.path, fixture(2), create=True)
        before = snapshot(self.path)
        for stage in ('AFTER_EVENTS', 'BEFORE_COMMIT'):
            cli(self.path, fixture(), crash=stage)
            self.assertEqual(snapshot(self.path), before)
            self.assertEqual(cli(self.path, fixture(2))['status'], 'REPLAY')
        cli(self.path, fixture(), crash='AFTER_COMMIT')
        result = cli(self.path, fixture())
        self.assertEqual((result['status'], result['appended']), ('REPLAY', 0))
        self.assertTrue(result['state']['version_revoked'])
        self.assertEqual(len(snapshot(self.path)[0]), 3)

    def test_uncertain_reply_does_not_report_rollback(self):
        self.apply(fixture(2), create=True)
        def lost(stage):
            if stage == 'AFTER_COMMIT':
                raise OSError('reply lost')
        with patch.object(projection, '_fault', lost):
            self.apply(fixture(), 'RECHECK_REQUIRED')
        self.assertEqual(self.apply(fixture(), 'REPLAY')['appended'], 0)

    def test_corruption_stops_replay_rebuild_preserves_old_file(self):
        case = fixture()
        original = self.apply(case, create=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('UPDATE map_head SET state=?', (c.encode(dict(original['state'], version_revoked=False)),))
            db.commit()
        bad = snapshot(self.path)
        self.assertIn('state', self.apply(case, 'BLOCKED')['reason'])
        self.apply(case, 'RECHECK_REQUIRED', create=True)
        self.assertEqual(snapshot(self.path), bad)
        repaired = self.path.with_name('recovered.sqlite')
        self.assertEqual(cli(repaired, case, create=True)['state'], original['state'])
        self.assertEqual(snapshot(self.path), bad)

    def test_corrupt_position(self):
        case = fixture()
        self.apply(case, create=True)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('UPDATE map_cuts SET processed=2')
            db.commit()
        self.assertIn('position', self.apply(case, 'BLOCKED')['reason'])

    def test_concurrent_retry_only_appends_once(self):
        self.apply(fixture(2), create=True)
        raw = inputs(fixture())
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: projection.apply_checkpoint(self.path, **raw), range(2)))
        self.assertEqual(sorted(r['status'] for r in results), ['COMMITTED', 'REPLAY'])
        self.assertEqual(sum(r['appended'] for r in results), 1)
        self.assertEqual(len(snapshot(self.path)[0]), 3)

    def test_unconfirmed_cut_never_opens_storage(self):
        case = fixture()
        case['basis']['test_finalized'] = False
        with patch.object(projection.sqlite3, 'connect', side_effect=AssertionError('unexpected database access')):
            self.apply(case, 'BLOCKED', create=True)
        self.assertFalse(self.path.exists())
        self.assertFalse(hasattr(projection, 'commit_verified'))
        self.assertFalse(hasattr(projection, '_transaction'))

    def test_new_path_and_existing_path_are_distinct(self):
        case = fixture()
        self.apply(case, 'BLOCKED')
        self.assertFalse(self.path.exists())
        case['basis']['test_finalized'] = False
        self.apply(case, 'BLOCKED', create=True)
        self.assertFalse(self.path.exists())
        case['basis']['test_finalized'] = True
        case['basis']['current']['entries'][-1]['record']['actor'] = 'first'
        self.apply(case, 'BLOCKED', create=True)
        self.assertFalse(self.path.exists())
        with self.assertRaises(TypeError):
            projection.apply_checkpoint(self.path, **inputs(fixture()), verified=True)


if __name__ == '__main__':
    unittest.main()
