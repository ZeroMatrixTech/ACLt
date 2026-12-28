# SPDX-License-Identifier: Apache-2.0
"""Finite, synthetic MAP histories. No keys, registration or protocol decisions are created."""
import copy
import json
from pathlib import Path
import runpy
import tempfile
import unittest

base = runpy.run_path(str(Path(__file__).with_name('test_authorization_evidence.py')))
reporter, c, obj = base['reporter'], base['c'], base['obj']
Evidence = reporter['PublicationEvidence']


def fixture(publisher='first', at='4'):
    case = base['fixture']()
    scope = {k: case['context'][k] for k in ('network_hex', 'issuer_hex', 'map', 'snapshot',
                                             'source', 'checkpoint', 'evaluation_instant')}
    grants = [dict(actor=key, operation=op, validity_window=['0', '10'])
              for key, op in [('first', 'PUBLISH'), ('next', 'PUBLISH'),
                              ('manager', 'ROTATE'), ('officer', 'REVOKE')]]
    change = dict(old='first', new='next', at='5')
    case['policy'] = copy.deepcopy(dict(scope, initial_key='first', grants=grants,
                                         rotation=change, history_complete=True))
    event = dict(actor=publisher, at=at, map_cbor_hex=c.encode(case['assurance']).hex())
    case['history'] = copy.deepcopy(dict(scope, publication=event, rotation=dict(change, actor='manager'),
                                          revocations=[]))
    return case


def revoke(case, **subject):
    case['history']['revocations'].append(dict(dict(actor='officer', at='8'), **subject))


def evaluate(case):
    def optional(key):
        return json.dumps(case[key]) if key in case else None
    auth = base['Authorization'](optional('context'), c.encode(case['assurance']), c.encode(case['snapshot']),
                                 optional('records'), Evidence(optional('policy'), optional('history')))
    objects = obj['Objects'](optional('expected'), optional('observed'))
    return reporter['report'](c.encode(case['data']), True, obj['Rules'](optional('rules')),
                              objects=objects, authorization=auth)['new_authorization']


def scenarios():
    yield '旧密钥在切换前登记', fixture(), 'MATERIALS_MATCH'
    yield '旧密钥在切换点登记', fixture(at='5'), 'REJECT'
    yield '新密钥提前登记', fixture('next', '4'), 'REJECT'
    yield '新密钥在切换点登记', fixture('next', '5'), 'MATERIALS_MATCH'
    case = fixture('next', '5')
    case['history']['rotation']['actor'] = 'first'
    yield '仅有发布权却指定继任者', case, 'REJECT'
    case = fixture()
    revoke(case, key='first', impact='PROSPECTIVE')
    yield '发布后正常撤销旧密钥', case, 'MATERIALS_MATCH'
    case = fixture()
    revoke(case, key='first', impact='UNKNOWN')
    yield '旧密钥失陷时段未知', case, 'UNVERIFIED'
    case = fixture()
    revoke(case, map=case['context']['map'])
    yield '撤销已发布版本', case, 'REJECT'
    case = fixture()
    del case['history']['revocations']
    yield '缺撤销材料', case, 'UNVERIFIED'


class PublicationTests(unittest.TestCase):
    def check(self, case, status):
        result = evaluate(case)
        self.assertEqual(result['status'], status, result)
        self.assertFalse(result['authorization_granted'] or result['production_admission'])
        detail = result['map_publication']
        self.assertEqual(detail['status'], 'MATCH' if status == 'MATERIALS_MATCH' else status)
        self.assertFalse(detail['registry_write'] or detail['authorization_granted'])
        self.assertEqual(detail['signature'], 'NOT_VERIFIED')
        return detail

    def test_cli_cutover_and_revocation(self):
        for label, case, status in scenarios():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as output:
                original = copy.deepcopy(case)
                self.check(case, status)
                report = base['cli'](case, output)
                self.assertEqual(report['registration'], 'PASS')
                self.assertEqual(report['new_authorization'], evaluate(case))
                self.assertEqual(original, case)

    def test_same_version_different_registered_content(self):
        for field in ('loss_budget_ref', 'profile_capabilities', 'issuer_ref'):
            case = fixture()
            other = copy.deepcopy(case['assurance'])
            if field == 'issuer_ref':
                other[field] = b'other'
            elif field == 'profile_capabilities':
                other[field][0]['disposition'] = 'DISABLED'
            else:
                other[field]['version'][2] += 1
            case['history']['publication']['map_cbor_hex'] = c.encode(other).hex()
            self.assertEqual(self.check(case, 'REJECT')['checks']['registered_map'], 'REJECT')

    def test_synchronized_replacement_does_not_change_trusted_scope(self):
        for field in ('issuer_ref', 'network_id', 'header', 'log_backend_ref'):
            case = fixture()
            selected = case['assurance']
            if field in ('issuer_ref', 'network_id'):
                selected[field] = b'other'
            else:
                selected[field]['version'][2] += 1
            case['history']['publication']['map_cbor_hex'] = c.encode(selected).hex()
            checks = self.check(case, 'REJECT')['checks']
            self.assertEqual((checks['registered_map'], checks['registered_scope']), ('MATCH', 'REJECT'))

    def test_advisory_summary_is_not_authority(self):
        case = fixture()
        case['assurance']['human_summary'] = b'changed description'
        self.check(case, 'MATERIALS_MATCH')
        case['assurance']['header']['version'][2] += 1
        self.assertEqual(self.check(case, 'REJECT')['checks']['registered_map'], 'REJECT')

    def test_partial_evidence_cannot_clear_or_revoke(self):
        case = fixture()
        del case['history']['publication']
        self.assertEqual(self.check(case, 'UNVERIFIED')['checks']['key_at_registration'], 'UNVERIFIED')
        for key in ('actor', 'at'):
            case = fixture()
            revoke(case, map=case['context']['map'])
            del case['history']['revocations'][0][key]
            self.assertEqual(self.check(case, 'UNVERIFIED')['checks']['version_at_evaluation'], 'UNVERIFIED')
        case = fixture()
        revoke(case, map=case['context']['map'])
        del case['policy']['checkpoint']
        self.assertEqual(self.check(case, 'UNVERIFIED')['revocations'][0]['effect'], 'UNVERIFIED')

    def test_scope_and_checkpoint_on_both_inputs(self):
        for group in ('policy', 'history'):
            for key in ('issuer_hex', 'network_hex', 'map', 'source', 'snapshot', 'checkpoint', 'evaluation_instant'):
                case = fixture()
                if key in ('map', 'snapshot', 'source'):
                    case[group][key]['version'][2] = '1'
                else:
                    case[group][key] = '11'
                self.assertEqual(self.check(case, 'REJECT')['checks'][group + '_scope'], 'REJECT')

    def test_each_permission_at_its_own_event_time(self):
        for index, timestamp in enumerate(('4', '5', '5', '8')):
            case = fixture('next', '5') if index == 1 else fixture()
            revoke(case, key='first', impact='PROSPECTIVE')
            grant = case['policy']['grants'][index]
            grant['validity_window'] = [timestamp, str(int(timestamp) + 1)]
            self.check(case, 'MATERIALS_MATCH')
            grant['validity_window'] = ['0', timestamp]
            self.check(case, 'REJECT')
            grant['validity_window'] = ['0', '10']
            grant['operation'] = 'PUBLISH' if index >= 2 else 'ROTATE'
            self.check(case, 'REJECT')

    def test_no_rotation_requires_explicit_history(self):
        case = fixture('first', '6')
        for side in ('policy', 'history'):
            case[side]['rotation'] = None
        self.check(case, 'MATERIALS_MATCH')
        case['history']['publication']['actor'] = 'next'
        self.check(case, 'REJECT')
        del case['policy']['rotation']
        self.check(case, 'UNVERIFIED')

    def test_rotation_cannot_self_approve(self):
        for key in ('at', 'new', 'old', 'actor'):
            case = fixture('next', '5')
            case['history']['rotation'][key] = '4' if key == 'at' else 'other'
            self.check(case, 'REJECT')
        case = fixture()
        case['policy']['initial_key'] = 'unrelated'
        self.check(case, 'REJECT')

    def test_key_revocation_boundary_and_unknown_impact(self):
        for at, status in [('3', 'REJECT'), ('4', 'REJECT'), ('5', 'MATERIALS_MATCH')]:
            case = fixture()
            revoke(case, at=at, key='first', impact='PROSPECTIVE')
            self.assertEqual(self.check(case, status)['checks']['version_at_evaluation'], 'MATCH')
        case = fixture('next', '6')
        revoke(case, key='first', impact='UNKNOWN')
        self.check(case, 'MATERIALS_MATCH')
        revoke(case, key='next')
        self.check(case, 'UNVERIFIED')

    def test_version_revocation_and_conflicts(self):
        case = fixture()
        revoke(case, key='first', impact='UNKNOWN')
        revoke(case, map=case['context']['map'])
        for _ in range(2):
            checks = self.check(case, 'REJECT')['checks']
            self.assertEqual((checks['key_at_registration'], checks['version_at_evaluation']),
                             ('UNVERIFIED', 'REJECT'))
            case['history']['revocations'].reverse()
        case = fixture()
        revoke(case, actor='first', map=case['context']['map'])
        row = self.check(case, 'REJECT')['revocations'][0]
        self.assertEqual((row['evidence'], row['effect']), ('REJECT', 'UNVERIFIED'))
        case = fixture()
        revoke(case, map=dict(case['context']['map'], version=['1', '0', '2']))
        self.assertEqual(self.check(case, 'REJECT')['revocations'][0]['checks']['version'], 'REJECT')

    def test_missing_coverage_policy_or_event(self):
        for group, fields in [('history', ('rotation', 'publication', 'checkpoint', 'revocations')),
                              ('policy', ('grants', 'initial_key', 'history_complete', 'rotation', 'issuer_hex'))]:
            for field in fields:
                case = fixture()
                del case[group][field]
                self.check(case, 'UNVERIFIED')
            case = fixture()
            del case[group]
            self.check(case, 'UNVERIFIED')
        case = fixture()
        case['policy']['history_complete'] = False
        self.check(case, 'UNVERIFIED')
        revoke(case, map=case['context']['map'])
        self.check(case, 'REJECT')

    def test_future_and_malformed_events(self):
        for field, value in [('at', '11'), ('at', True), ('map_cbor_hex', 'ff'), ('trusted', True)]:
            case = fixture()
            case['history']['publication'][field] = value
            self.check(case, 'REJECT')
        case = fixture()
        revoke(case, key='next', at='11')
        self.check(case, 'REJECT')
        case = fixture()
        revoke(case, key='next', map=case['context']['map'])
        self.check(case, 'REJECT')
        with self.assertRaises(c.CodecError):
            Evidence('{"grants":[],"grants":[]}')

    def test_unrelated_component_block_still_applies(self):
        case = fixture()
        case['records']['authorizations'][0]['revoked'] = True
        result = evaluate(case)
        self.assertEqual((result['status'], result['map_publication']['status']), ('REJECT', 'MATCH'))
        self.assertNotIn('map_publication', base['evaluate'](case))


if __name__ == '__main__':
    unittest.main()
