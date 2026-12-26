# SPDX-License-Identifier: Apache-2.0
"""Only synthetic local records are used. No assertion grants authority."""
import copy
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
obj = runpy.run_path(str(Path(__file__).with_name('test_object_evidence.py')))
reporter, c = obj['reporter'], obj['c']
Authorization = reporter['AuthorizationEvidence']
PATH = obj['PATH']


def ref(name):
    return dict(id=name, version=['1', '0', '0'])


def fixture(original=False):
    data = obj['fixture']()
    snapshot = copy.deepcopy(data['payload']['registry_snapshot'])
    rows = json.loads((ROOT / 'tests/verification_profile/codec/commitment-bindings-vectors.json').read_text())
    row = next(x for x in rows['vectors'] if x['id'] == 'method-claim-guard-PROOF_VERIFIED')
    assurance = c.decode(bytes.fromhex(row['cbor_hex']))['payload']['assurance_profile']
    if not original:
        # Positive test case only. The original R8 MAP is disabled and absent from the sample registry.
        assurance['header']['id'] = 'acl.map.test'
        assurance['profile_capabilities'][0]['disposition'] = 'ENABLED'
        assurance['allowed_validator_refs'][0]['id'] = 'acl.component.test-validator'
    base = dict(network_hex=b'R8_TEST_ONLY'.hex(), issuer_hex=b'test-maintenance'.hex(),
                map=ref('acl.map.r8-test' if original else 'acl.map.test'),
                snapshot=ref('acl.rs.' + '0' * 26), source=ref('acl.component.r8-test'),
                checkpoint='test-checkpoint-1', evaluation_instant='10',
                component=ref('acl.component.r8-test' if original else 'acl.component.test-validator'))
    use = dict(profile=ref('acl.vp.stats.audit'), verification_method=obj['PROOF'], path=PATH,
               role='allowed_validator_refs', purpose='test-proof-check')
    context = copy.deepcopy(dict(base, **use))
    evidence = dict(base, content_hex=obj['CONTENT'], validity_window=['10', '20'], revoked=False)
    records = dict(registrations=[copy.deepcopy(dict(evidence, state='REGISTERED'))],
                   authorizations=[copy.deepcopy(dict(evidence, **use, reference=obj['VERIFIER'], state='AUTHORIZED'))])
    return dict(data=data, snapshot=snapshot, assurance=assurance, context=context, records=records,
                expected=[obj['expected']()], observed=[obj['observed']()], rules=obj['rules_for']('VerifierRef'))


def evaluate(case):
    auth = Authorization(json.dumps(case['context']),
                         c.encode(case['assurance']) if case['assurance'] is not None else None,
                         c.encode(case['snapshot']) if case['snapshot'] is not None else None,
                         json.dumps(case['records']))
    objects = obj['Objects'](json.dumps(case['expected']), json.dumps(case['observed']))
    result = reporter['report'](c.encode(case['data']), True, obj['Rules'](json.dumps(case['rules'])),
                                objects=objects, authorization=auth)
    return result['new_authorization']


def cli(case, directory):
    args = [sys.executable, '-B', str(obj['SCRIPT'])]
    for name, key in [('registration', 'data'), ('assurance-profile', 'assurance'), ('registry-snapshot', 'snapshot'),
                      ('map-log-basis', 'basis'), ('map-frontier', 'frontier')]:
        if key not in case:
            continue
        file = Path(directory) / (name + '.cbor')
        file.write_bytes(c.encode(case[key]))
        args.extend(['--' + name, str(file)])
    for name, key in [('authorization-context', 'context'), ('external-records', 'records'),
                      ('schema-rules', 'rules'), ('expected-objects', 'expected'), ('observed-objects', 'observed'),
                      ('map-policy', 'policy'), ('map-history', 'history')]:
        if key not in case:
            continue
        file = Path(directory) / (name + '.json')
        file.write_text(json.dumps(case[key]))
        args.extend(['--' + name, str(file)])
    return json.loads(subprocess.check_output(args))


class AuthorizationTests(unittest.TestCase):
    def assert_status(self, case, expected):
        result = evaluate(case)
        self.assertEqual(result['status'], expected, result)
        self.assertFalse(result['authorization_granted'])
        self.assertFalse(result['production_admission'])
        self.assertEqual(result['source_authentication'], 'NOT_VERIFIED')
        self.assertEqual(result['log_finality'], 'NOT_VERIFIED')
        return result

    def test_existing_disabled_map_is_not_admission(self):
        old = fixture(original=True)
        result = self.assert_status(old, 'REJECT')
        self.assertEqual((result['map_state'], result['disposition']), ('NOT_LISTED', 'DISABLED'))
        self.assertEqual(result['checks']['registration_input'], 'MATCH')
        self.assertEqual(result['checks']['map_registration'], 'UNVERIFIED')
        self.assertEqual(result['checks']['capability'], 'REJECT')
        self.assert_status(fixture(), 'MATERIALS_MATCH')

    def test_independent_snapshot_and_exact_registration(self):
        for kind in ('VERIFICATION_PROFILE', 'MAINNET_ASSURANCE_PROFILE'):
            for state, status in [('ACTIVE', 'MATERIALS_MATCH'), ('DEPRECATED', 'REJECT'), ('REVOKED', 'REJECT')]:
                case = fixture()
                def select(snapshot):
                    return next(row for row in snapshot['entries'] if row['object_kind'] == kind and
                                row['id'] == case['context']['profile' if kind == 'VERIFICATION_PROFILE' else 'map']['id'])
                select(case['data']['payload']['registry_snapshot'])['state'] = state
                # Both snapshots have the same ID and version. Their effective state still differs.
                self.assertEqual(self.assert_status(case, 'REJECT')['checks']['independent_snapshot'], 'REJECT')
                select(case['snapshot'])['state'] = state
                self.assert_status(case, status)
        case = fixture()
        case['context']['snapshot']['version'] = ['1', '0', '1']
        self.assertEqual(self.assert_status(case, 'REJECT')['checks']['registry_id'], 'REJECT')

    def test_unknown_registry_kind_duplicate_or_wrong_role(self):
        for change in ('kind', 'duplicate', 'role', 'multiple-capabilities'):
            case = fixture()
            entries = case['snapshot']['entries']
            assurance = case['assurance']
            if change == 'kind':
                entries[-1]['object_kind'] = 'VALIDATOR'
            elif change == 'duplicate':
                entries.append(entries[-1])
            elif change == 'role':
                # The same component remains present, but only in the RPR list.
                assurance['allowed_rpr_refs'] = assurance['allowed_validator_refs']
                assurance['allowed_validator_refs'] = []
            else:
                assurance['profile_capabilities'] *= 2
            self.assert_status(case, 'REJECT')

    def test_map_network_issuer_version_and_scope(self):
        for key in ('network_id', 'issuer_ref', 'header', 'log_backend_ref', 'allowed_validator_refs',
                    'profile_capabilities', 'outside_network_disposition'):
            case = fixture()
            assurance = case['assurance']
            if key in ('network_id', 'issuer_ref'):
                assurance[key] = b'other'
            elif key in ('header', 'log_backend_ref'):
                assurance[key]['version'] = [1, 0, 1]
            elif key == 'allowed_validator_refs':
                assurance[key][0]['version'] = [1, 0, 1]
            elif key == 'profile_capabilities':
                assurance[key][0]['disposition'] = 'AUDIT_ONLY'
            else:
                assurance[key] = 'ENABLED'
            self.assert_status(case, 'REJECT')

    def test_both_window_edges_and_explicit_clock(self):
        for instant, verdict in [(9, 'REJECT'), (10, 'MATERIALS_MATCH'), (19, 'MATERIALS_MATCH'), (20, 'REJECT')]:
            case = fixture()
            for item in [case['context'], case['records']['registrations'][0], case['records']['authorizations'][0]]:
                item['evaluation_instant'] = str(instant)
            self.assert_status(case, verdict)
        for period, status in [([10, 11], 'MATERIALS_MATCH'), ([9, 10], 'REJECT'), ([11, 12], 'REJECT')]:
            case = fixture()
            case['assurance']['validity_window'] = period
            self.assert_status(case, status)

    def test_registration_is_not_a_grant(self):
        for missing in ('registrations', 'authorizations'):
            case = fixture()
            del case['records'][missing]
            result = self.assert_status(case, 'UNVERIFIED')
            self.assertEqual(result['checks'][missing], 'UNVERIFIED')
            for key in ('source', 'checkpoint', 'evaluation_instant', 'content_hex', 'revoked', 'validity_window', 'state'):
                case = fixture()
                del case['records'][missing][0][key]
                self.assert_status(case, 'UNVERIFIED')
        case = fixture()
        case['records']['authorizations'][0]['state'] = 'REGISTERED'
        self.assert_status(case, 'UNVERIFIED')

    def test_records_are_specific_to_this_context(self):
        for group in ('registrations', 'authorizations'):
            for key, value in dict(network_hex='ff', issuer_hex='00', map=ref('acl.map.other'),
                                   source=ref('other'), component=ref('other'), checkpoint='other',
                                   evaluation_instant='12', content_hex='ff', revoked=True, state='REVOKED').items():
                case = fixture()
                case['records'][group][0][key] = value
                result = self.assert_status(case, 'REJECT')
                self.assertEqual(result['checks'][group], 'REJECT')
        for key, value in dict(profile=ref('acl.vp.other.test'), verification_method='DIRECT_VERIFIED',
                               path='method_parameters.proof_system_ref', role='allowed_rpr_refs',
                               purpose='different', state='DENIED', reference=dict(obj['VERIFIER'], ref_hex='aa')).items():
            case = fixture()
            case['records']['authorizations'][0][key] = value
            self.assert_status(case, 'REJECT')

    def test_rejection_dominates_missing_and_order(self):
        for reverse in (False, True):
            case = fixture()
            rows = case['records']['authorizations']
            rows.append(dict(rows[0], revoked=True))
            if reverse:
                rows.reverse()
            del case['records']['registrations']
            self.assert_status(case, 'REJECT')
        case = fixture()
        case['records']['authorizations'][0]['revoked'] = 0
        self.assertEqual(self.assert_status(case, 'REJECT')['reason'], 'INVALID_MATERIAL')

    def test_missing_inputs_and_content_substitution(self):
        for key in ('assurance', 'snapshot', 'expected', 'observed'):
            case = fixture()
            case[key] = None if key in ('assurance', 'snapshot') else []
            self.assert_status(case, 'UNVERIFIED')
        case = fixture()
        case['observed'][0]['content_hex'] = 'ffff'
        mismatch = self.assert_status(case, 'REJECT')
        self.assertEqual(mismatch['checks']['field_object'], 'REJECT')
        for group in ('registrations', 'authorizations'):
            self.assertEqual(mismatch[group][0]['checks']['observed_content'], 'REJECT')
        case['expected'][0]['content_hex'] = 'ffff'
        result = self.assert_status(case, 'REJECT')
        self.assertEqual(result['checks']['field_object'], 'MATCH')
        self.assertEqual(result['registrations'][0]['checks']['content'], 'REJECT')

    def test_missing_object_does_not_hide_explicit_conflicts(self):
        for change in (dict(content_hex='abcd'), dict(reference=dict(obj['VERIFIER'], ref_hex='00ff'))):
            case = fixture()
            case['observed'] = []
            case['records']['authorizations'][0].update(change)
            result = self.assert_status(case, 'REJECT')
            self.assertEqual(result['checks']['field_object'], 'UNVERIFIED')
            self.assertEqual(result['checks']['authorizations'], 'REJECT')
        case = fixture()
        del case['expected'][0]['content_hex']
        self.assert_status(case, 'UNVERIFIED')

    def test_explicit_map_role_selectors(self):
        # Exercise role selection, without inferring which real objects can fill these roles.
        for role in ('allowed_validator_refs', 'allowed_rpr_refs', 'required_conformance_refs',
                     'log_backend_ref', 'execution_capability_contract_ref', 'assumption_verdict_reducer_ref',
                     'correlation_policy_ref', 'loss_budget_ref', 'max_receipt_exposure_ref'):
            case = fixture()
            assurance = case['assurance']
            item = (assurance['profile_capabilities'][0][role] if role == 'max_receipt_exposure_ref'
                    else assurance[role])
            if isinstance(item, list):
                item = item[0]
            case['context']['role'] = case['records']['authorizations'][0]['role'] = role
            for source in [case['context'], case['records']['registrations'][0], case['records']['authorizations'][0]]:
                source['component'] = dict(id=item['id'], version=[str(v) for v in item['version']])
            self.assert_status(case, 'MATERIALS_MATCH')
            item['version'] = [1, 0, 1]
            self.assertEqual(self.assert_status(case, 'REJECT')['checks']['role'], 'REJECT')

    def test_unrecognized_role_and_context_injection(self):
        case = fixture()
        case['context']['role'] = case['records']['authorizations'][0]['role'] = 'future'
        self.assert_status(case, 'UNVERIFIED')
        case = fixture()
        case['data']['authorization'] = case['context']
        self.assertEqual(self.assert_status(case, 'REJECT')['checks']['registration_input'], 'REJECT')
        case = fixture()
        case['records']['authorizations'][0]['trusted'] = True
        self.assertEqual(self.assert_status(case, 'REJECT')['reason'], 'INVALID_MATERIAL')
        case['context']['evaluation_instant'] = True
        with self.assertRaises(c.CodecError):
            evaluate(case)

    def test_cli_is_read_only(self):
        case = fixture()
        original = copy.deepcopy(case)
        with tempfile.TemporaryDirectory() as directory:
            result = cli(case, directory)
        self.assertEqual(case, original)
        self.assertEqual(result['new_authorization'], evaluate(case))
        self.assertEqual(result['object_resolution']['authorization'], 'NOT_VERIFIED')
        self.assertEqual(result['registration'], 'PASS')


if __name__ == '__main__':
    unittest.main()
