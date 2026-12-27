# SPDX-License-Identifier: Apache-2.0
"""A local test backend with out-of-band records. No assertion establishes mainnet finality."""
import copy
from pathlib import Path
import runpy
import tempfile
import unittest

pub = runpy.run_path(str(Path(__file__).with_name('test_map_publication.py')))
base, c = pub['base'], pub['c']
from tools.verification_profile import commitments, registration
from tools.verification_profile.authorization_evidence import scope_value
from tools.verification_profile.map_log import ADAPTER, MapLogEvidence
from tools.verification_profile.map_publication import SCOPE


def fixture(version_revoked=False):
    case = pub['fixture']()
    if version_revoked:
        pub['revoke'](case, map=case['context']['map'])
    else:
        pub['revoke'](case, key='first', impact='PROSPECTIVE')
    history = case['history']
    scope = {name: history[name] for name in SCOPE}
    ref = next(x['ref'] for x in case['data']['schema_lock']['entries'] if x['alias'] == 'NativeValue')

    def external(value):
        return dict(schema_ref=copy.deepcopy(ref), canonical_bytes=c.encode(value), object_digest=bytes(32))

    entries = []
    for key, op, record in [(b'z', 'PUBLISH', history['publication']), (b'a', 'ROTATE', history['rotation']),
                            (b'm', 'REVOKE', history['revocations'][0])]:
        subject = dict(tag='OPAQUE_IMPORTED', id=key.hex(), schema_ref=ref)
        event = dict(event_ref=key, event_kind='OTHER', subject_ref=subject,
                     parent_refs=[entries[-1]['event']['event_ref']] if entries else [])
        entries.append(dict(operation=op, record=copy.deepcopy(record), event=copy.deepcopy(event)))
    current, old = history['checkpoint'], 'earlier'
    case['basis'] = dict(adapter=ADAPTER, scope=copy.deepcopy(scope), covered_through='10', test_finalized=True,
                         previous=dict(id=old, entries=copy.deepcopy(entries[:2])),
                         current=dict(id=current, entries=entries))
    header = dict(schema_version=1, encoding_profile_id=c.ENCODING, id='acl.efs.'+'0'*26, digest=bytes(32))
    cp = dict(adapter=ADAPTER, checkpoint=current, previous=old, count=len(entries), frontier_id=header['id'])
    records, proofs = [], []
    for pos, entry in sorted(enumerate(entries), key=lambda pair: c.encode(pair[1]['event']['event_ref'])):
        records.append(copy.deepcopy(entry['event']))
        proofs.append(external(dict(checkpoint=current, position=pos, event_ref=entry['event']['event_ref'])))
    binding = dict(backend_ref=copy.deepcopy(case['assurance']['log_backend_ref']),
                   finalized_checkpoint=external(cp), event_inclusion_proofs=proofs)
    case['frontier'] = dict(header=header, frontier_event_ref=b'm', event_records=records, log_binding=binding)
    return case


def change_payload(obj, **edits):
    obj['canonical_bytes'] = c.encode(dict(c.decode(obj['canonical_bytes']), **edits))


def scenarios():
    yield '完整材料', fixture(), 'MATERIALS_MATCH'
    case = fixture()
    case['frontier']['log_binding']['event_inclusion_proofs'].reverse()
    yield '交换证明', case, 'REJECT'
    case = fixture()
    case['basis']['previous']['entries'][0]['record']['actor'] = 'another'
    yield '旧前缀发生变化', case, 'REJECT'
    case = fixture(version_revoked=True)
    case['history']['revocations'] = []
    yield '历史漏报版本撤销', case, 'REJECT'
    case = fixture()
    case['basis']['covered_through'] = '9'
    yield '旧检查点覆盖不足', case, 'UNVERIFIED'
    case = fixture()
    del case['basis']['covered_through']
    yield '没有覆盖依据', case, 'UNVERIFIED'
    case = fixture()
    case['basis']['test_finalized'] = False
    yield '明确未最终确认', case, 'REJECT'
    case = fixture()
    del case['basis']['test_finalized']
    yield '缺最终确认材料', case, 'UNVERIFIED'
    case = fixture()
    case['frontier']['log_binding']['backend_ref']['version'][2] = 1
    yield '后端版本错误', case, 'REJECT'
    case = fixture()
    del case['basis']['previous']
    yield '缺旧前缀', case, 'UNVERIFIED'
    case = fixture(version_revoked=True)
    yield '已确认记录中有版本撤销', case, 'REJECT'


def inputs(case):
    data = case['data']
    imports = commitments.Imports(data['schema_lock'], data['schema_documents'], None)
    target = {key: scope_value(key, value) for key, value in case['context'].items()}
    return target, c.encode(case['assurance']), imports, case['history']


def inspect(case):
    return MapLogEvidence(c.encode(case['basis']) if 'basis' in case else None,
                          c.encode(case['frontier']) if 'frontier' in case else None).inspect(*inputs(case))


class LogTests(unittest.TestCase):
    def test_cli_and_scoped_results(self):
        for label, case, status in scenarios():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as output:
                before = copy.deepcopy(case)
                result = base['cli'](case, output)['new_authorization']
                self.assertEqual(result['status'], status, result)
                self.assertEqual(result['map_publication']['log'], inspect(case))
                self.assertFalse(result['authorization_granted'] or result['production_admission'])
                self.assertEqual(result['log_finality'], 'NOT_VERIFIED')
                self.assertEqual(before, case)

    def test_permutation_with_valid_structure(self):
        case = fixture()
        self.assertEqual([x['position'] for x in inspect(case)['events']], [1, 2, 0])
        case['frontier']['log_binding']['event_inclusion_proofs'].reverse()
        imports = inputs(case)[2]
        commitments.typed(case['frontier'], 'ReferencesFrontier', imports)
        registration.check_frontier(case['frontier'], imports)
        log = inspect(case)
        self.assertEqual(log['checks']['inclusion'], 'REJECT')
        self.assertEqual([x['status'] for x in log['events']], ['REJECT', 'MATCH', 'REJECT'])

    def test_known_omission_despite_claimed_completeness(self):
        case = fixture(version_revoked=True)
        case['history']['revocations'] = []
        self.assertTrue(case['policy']['history_complete'])
        self.assertEqual(pub['evaluate'](case)['status'], 'MATERIALS_MATCH')
        log = inspect(case)
        self.assertEqual(log['checks']['inclusion'], 'MATCH')
        self.assertEqual(log['records'], dict(publication='MATCH', rotation='MATCH', revocations='REJECT'))
        self.assertEqual(log['unmatched_events'], [dict(event_ref_hex='6d', position=2, operation='REVOKE')])
        case['basis']['covered_through'] = '9'
        self.assertEqual(inspect(case)['status'], 'REJECT')
        del case['history']['revocations']
        self.assertEqual(inspect(case)['records']['revocations'], 'REJECT')

    def test_no_history_and_no_scope_cannot_confirm_coverage(self):
        case = fixture()
        case['history'] = {}
        self.assertEqual(inspect(case)['status'], 'UNVERIFIED')
        case = fixture()
        del case['basis']['scope']['source']
        log = inspect(case)
        self.assertEqual((log['status'], log['checks']['coverage']), ('UNVERIFIED', 'UNVERIFIED'))

    def test_local_log_is_opt_in_and_cannot_replace_policy(self):
        case = fixture()
        del case['policy']['history_complete']
        with tempfile.TemporaryDirectory() as output:
            result = base['cli'](case, output)['new_authorization']
            self.assertEqual(result['map_publication']['log']['status'], 'MATCH')
            self.assertEqual(result['status'], 'UNVERIFIED')
            del case['basis']
            self.assertEqual(base['cli'](case, output)['new_authorization']['status'], 'UNVERIFIED')
            del case['frontier']
            self.assertNotIn('log', base['cli'](case, output)['new_authorization']['map_publication'])

    def test_log_match_does_not_authorize_revoked_version(self):
        case = fixture(version_revoked=True)
        self.assertEqual(inspect(case)['status'], 'MATCH')
        self.assertEqual(pub['evaluate'](case)['status'], 'REJECT')

    def test_invalid_position_reference_or_schema(self):
        for edits in [dict(position=True), dict(position=0), dict(position=3), dict(event_ref=b'z'),
                      dict(checkpoint='wrong'), dict(verified=True)]:
            case = fixture()
            change_payload(case['frontier']['log_binding']['event_inclusion_proofs'][0], **edits)
            self.assertEqual(inspect(case)['status'], 'REJECT')
        case = fixture()
        case['frontier']['log_binding']['event_inclusion_proofs'][0]['schema_ref']['version'][2] = 2
        self.assertEqual(inspect(case)['status'], 'REJECT')

    def test_event_substitution_and_frontier_tip(self):
        for field in ('parent_refs', 'subject_ref', 'frontier_event_ref'):
            case = fixture()
            if field == 'parent_refs':
                case['frontier']['event_records'][0]['parent_refs'] = []
            elif field == 'subject_ref':
                case['frontier']['event_records'][0]['subject_ref']['id'] = 'other'
            else:
                case['frontier']['frontier_event_ref'] = b'a'
            self.assertEqual(inspect(case)['status'], 'REJECT')

    def test_conflicting_prefix_or_checkpoint(self):
        for edits in [dict(count=2), dict(count=True), dict(previous='unrelated'), dict(checkpoint='earlier'),
                      dict(frontier_id='other'), dict(adapter='other')]:
            case = fixture()
            change_payload(case['frontier']['log_binding']['finalized_checkpoint'], **edits)
            self.assertEqual(inspect(case)['status'], 'REJECT')
        case = fixture()
        case['basis']['previous']['id'] = case['basis']['current']['id']
        self.assertEqual(inspect(case)['checks']['consistency'], 'REJECT')
        case = fixture()
        case['basis']['previous']['entries'][0]['record']['at'] = '3'
        self.assertEqual(inspect(case)['checks']['consistency'], 'REJECT')

    def test_dropped_tail_or_duplicate_event(self):
        case = fixture()
        frontier = case['frontier']
        del frontier['event_records'][1]
        del frontier['log_binding']['event_inclusion_proofs'][1]
        frontier['frontier_event_ref'] = b'a'
        log = inspect(case)
        self.assertEqual((log['checks']['inclusion'], log['checks']['full_cut']), ('MATCH', 'REJECT'))
        case = fixture()
        entries = case['basis']['current']['entries']
        entries.append(copy.deepcopy(entries[-1]))
        self.assertEqual(inspect(case)['status'], 'REJECT')

    def test_independent_scope_and_backend(self):
        for key in SCOPE:
            case = fixture()
            scope = case['basis']['scope']
            if isinstance(scope[key], dict):
                scope[key]['version'][2] = '2'
            else:
                scope[key] = '11'
            self.assertEqual(inspect(case)['checks']['scope'], 'REJECT')
        case = fixture()
        case['assurance']['log_backend_ref']['version'][2] = 1
        self.assertEqual(inspect(case)['checks']['map_backend'], 'REJECT')

    def test_coverage_and_external_evidence(self):
        for field in ('basis', 'frontier'):
            case = fixture()
            del case[field]
            self.assertEqual(inspect(case)['status'], 'UNVERIFIED')
        case = fixture()
        case['basis']['adapter'] = 'unsupported'
        self.assertEqual(inspect(case)['status'], 'UNVERIFIED')
        case = fixture()
        case['basis']['covered_through'] = True
        self.assertEqual(inspect(case)['status'], 'REJECT')
        case = fixture()
        case['basis']['covered_through'] = '9'
        log = inspect(case)
        self.assertEqual(log['checks']['coverage'], 'UNVERIFIED')
        self.assertEqual(log['checks']['inclusion'], 'MATCH')
        self.assertEqual(log['finality'], 'NOT_VERIFIED')

    def test_same_id_map_different_content_and_duplicate_record(self):
        case = fixture()
        value = copy.deepcopy(case['assurance'])
        value['profile_capabilities'][0]['disposition'] = 'DISABLED'
        case['history']['publication']['map_cbor_hex'] = c.encode(value).hex()
        self.assertEqual(inspect(case)['records']['publication'], 'REJECT')
        case = fixture()
        case['history']['revocations'] *= 2
        self.assertEqual(inspect(case)['records']['revocations'], 'REJECT')


if __name__ == '__main__':
    unittest.main()
