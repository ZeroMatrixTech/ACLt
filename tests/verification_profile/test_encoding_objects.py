# SPDX-License-Identifier: Apache-2.0
"""Recorded B1 encoding cases and the canonical decoder of every CBOR entry."""
import json
from pathlib import Path
import runpy
import unittest

from tools.verification_profile import codec as c, object_codec as o
from tools.verification_profile.validator import validate_profile_cbor

ROOT = Path(__file__).resolve().parents[2]
DRIVER = runpy.run_path(str(ROOT / 'scripts/check-encoding-objects.py'))


class EncodingObjectTests(unittest.TestCase):
    def test_recorded_vectors_match_their_definition_and_outcome(self):
        rows = json.loads(DRIVER['VECTORS'].read_text())['vectors']
        self.assertEqual(rows, json.loads(json.dumps(list(DRIVER['fixed_cases']()))))
        self.assertEqual(len({row['id'] for row in rows}), len(rows))
        for row in rows:
            with self.subTest(id=row['id']):
                DRIVER['check_fixed'](row)

    def test_every_declared_node_rejects_its_changes(self):
        for row in DRIVER['all_cases']():
            with self.subTest(id=row['id']):
                DRIVER['check_fixed'](row)

    def test_every_entry_stops_at_the_shared_decoder(self):
        for name, label, mode, source in DRIVER['injections']():
            with self.subTest(entry=name, change=label):
                DRIVER['check_python_entry'](name, label, mode, source)

    def test_every_profile_entry_applies_the_container_checks(self):
        reached = set()
        for label, mode, source in DRIVER['profile_entry_cases']():
            reached.add(mode.split(':')[0])
            with self.subTest(id=label):
                DRIVER['check_fixed'](dict(id=label, mode=mode, input=source, valid=False))
        self.assertEqual(reached, {
            'phase-r', 'phase-r3', 'phase-r4', 'phase-r5', 'registration-rules', 'method-matrix',
            'registration-assets', 'commitments', 'phase-i6', 'phase-f6', 'runtime-bindings', 'decision-replay'})

    def test_validator_entry_applies_the_same_container_checks(self):
        diagnostic = runpy.run_path(str(ROOT / 'scripts/report-profile-view.py'))
        value = c.decode(diagnostic['example']('DIRECT_VERIFIED'))['payload']['profile']
        self.assertEqual(validate_profile_cbor(c.encode(value)), [])
        changed = [row for row in DRIVER['mutations'](value, 'ProfileL2', {
            key: rows for key, rows in DRIVER['CHANGES'].items() if key != 'record'})]
        self.assertGreater(len(changed), 20)
        for name, _, path, item in changed:
            with self.subTest(change=name, path=path):
                self.assertTrue(validate_profile_cbor(c.encode(item)))

    def test_schema_view_composites_and_event_matrix(self):
        coverage = runpy.run_path(str(ROOT / 'scripts/check-schema-view-coverage.py'))
        counts = coverage['check']()
        self.assertEqual((counts['matching'], counts['mismatched']), (10, 50))
        self.assertEqual(counts['presence_patterns'], 562)
        self.assertEqual(counts['added_members'], 37)
        self.assertEqual(counts['parameter_swaps'], 12)
        self.assertEqual(counts['view_only'], 4)
        self.assertEqual(counts['registration_accept'], 8)

    def test_profile_report_separates_round_trip_registration_and_opaque_fields(self):
        diagnostic = runpy.run_path(str(ROOT / 'scripts/report-profile-view.py'))
        report = diagnostic['report']
        for method in DRIVER['METHODS']:
            raw = diagnostic['example'](method)
            result = report(raw, registration=True)
            self.assertEqual((result['round_trip'], result['registration']), ('PASS', 'PASS'))
            self.assertEqual(result['verification_method'], method)
            self.assertEqual(result['external_semantics'], 'NOT_VERIFIED')
            standalone = c.encode(c.decode(raw)['payload']['profile'])
            local = report(standalone)
            self.assertEqual(local['registration'], 'NO_CONTEXT')
            self.assertEqual(local['round_trip'], 'PASS')
            self.assertEqual(local['opaque_parameters'], result['opaque_parameters'])
            self.assertTrue(all(x['carrier'] == 'NO_CONTEXT' for x in local['parameter_evidence'].values()))
        envelope = c.decode(diagnostic['example']('DIRECT_VERIFIED'))
        profile = envelope['payload']['profile']
        params = profile['method_parameters']
        result = report(c.encode(envelope), registration=True)
        self.assertEqual(result['signature_declaration'], 'MATCH')
        self.assertNotIn('method_parameters.predicate_signature', result['opaque_parameters'])
        original = params['predicate_signature']
        for other in (None, b'different opaque test signature', original + b' ', original.decode()):
            if other is None:
                del params['predicate_signature']
            else:
                params['predicate_signature'] = other
            result = report(c.encode(envelope), registration=True)
            self.assertEqual(result['signature_declaration'], 'INVALID')
            self.assertEqual((result['round_trip'], result['registration']), ('INVALID', 'REJECT'))
            self.assertEqual(validate_profile_cbor(c.encode(profile))[0].sv_id, 'SV-04')
        params['predicate_signature'] = original
        params['verifier_replication_min'] = 0
        result = report(c.encode(envelope), registration=True)
        self.assertEqual((result['round_trip'], result['registration']), ('PASS', 'REJECT'))
        self.assertIn('replication', result['registration_error'])
        params['predicate_signature'] = {}
        result = report(c.encode(envelope), registration=True)
        self.assertEqual((result['round_trip'], result['registration']), ('INVALID', 'REJECT'))
        self.assertEqual(report(c.encode(dict(profile, schema_version=1)))['round_trip'], 'UNSUPPORTED')
        self.assertEqual(report(b'\xa0', registration=True)['round_trip'], 'NOT_RUN')

    def test_import_evidence_on_registration_and_standalone(self):
        diagnostic = runpy.run_path(str(ROOT / 'scripts/report-profile-view.py'))
        checks = runpy.run_path(str(ROOT / 'scripts/check-profile-imports.py'))
        report = diagnostic['report']
        for method, fields in checks['PARAMETERS'].items():
            result = report(diagnostic['example'](method), registration=True)
            evidence = result['parameter_evidence']
            self.assertEqual({path.split('.')[-1]: row['alias'] for path, row in evidence.items()}, fields)
            for path, row in evidence.items():
                self.assertEqual(row['carrier'], 'PASS')
                self.assertEqual(row['representation'], 'OPAQUE_BSTR')
                self.assertEqual(row['fixed_schema_id'], checks['FIXED'].get(row['alias']))
                if row['fixed_schema_id']:
                    self.assertEqual(row['schema_id'], row['fixed_schema_id'])
                else:
                    self.assertTrue(row['schema_id'].startswith('acl.schema.test-'))
                slot = checks['STATIC'].get(path.split('.')[-1])
                if slot:
                    self.assertEqual((row['slot'], row['static_value']), (slot, 'MATCH'))
                    self.assertEqual(row['static_schema'], 'TEST_NATIVE')
        raw = diagnostic['example']('PROOF_VERIFIED')
        data = c.decode(raw)
        data['payload']['profile']['method_parameters']['public_params_ref'] = b'changed'
        result = report(c.encode(data), registration=True)
        self.assertEqual(result['registration'], 'REJECT')
        self.assertEqual(result['parameter_evidence']['method_parameters.public_params_ref']['static_value'],
                         'MISMATCH')
        ref, doc = checks['schema_rows'](data, 'ParamsRef')
        data['schema_documents'].remove(doc)
        result = report(c.encode(data), registration=True)
        self.assertEqual(result['round_trip'], 'PASS')
        self.assertEqual(result['parameter_evidence']['method_parameters.public_params_ref']['carrier'],
                         'INVALID_CONTEXT')
        entries = data['schema_lock']['entries']
        entries.remove(next(row for row in entries if row['ref'] is ref))
        result = report(c.encode(data), registration=True)
        self.assertEqual(result['parameter_evidence']['method_parameters.public_params_ref']['carrier'],
                         'MISSING_ALIAS')
        self.assertEqual(result['parameter_evidence']['method_parameters.verifier_ref']['carrier'], 'PASS')

    def test_import_context_and_snapshot_controls(self):
        checks = runpy.run_path(str(ROOT / 'scripts/check-profile-imports.py'))
        counts = checks['check']()
        self.assertEqual(counts['bytes/SV-44'], 4)
        self.assertEqual(counts['profile-only/SV-81'], 3)
        self.assertEqual(counts['bytes/SV-04'], 1)
        self.assertEqual(counts['direct-runtime/SV-04'], 1)
        self.assertEqual(counts['exclusion-ref-digest/PASS'], 4)
        self.assertEqual(counts['exclusion-ref-id/SV-08'], 4)
        self.assertEqual(counts['exclusion-ref-version/SV-08'], 4)
        self.assertEqual(counts['bounds-distinct/PASS'], 16)
        for case in ('contract', 'decider', 'unresolved'):
            self.assertEqual(counts['bounds-' + case + '/REJECT'], 16)
        self.assertEqual(counts['bounds-bool-version/REJECT'], 4)
        self.assertEqual(counts['bounds-duplicate/REJECT'], 4)
        self.assertEqual(counts['proof-aligned/PASS'], 12)
        self.assertEqual(counts['proof-drop/SV-06'], 18)
        self.assertEqual(counts['proof-source/SV-06'], 18)
        self.assertEqual(counts['proof-type/SV-06'], 18)
        self.assertEqual(counts['proof-schema/PASS'], 12)
        self.assertEqual(counts['proof-schema/SV-44'], 36)
        self.assertEqual(counts['proof-false-adapter/SV-44'], 3)
        self.assertEqual(counts['proof-stale/SV-35'], 4)
        self.assertEqual(counts['proof-field/SV-44'], 12)

    def test_proof_reference_comparison_keeps_type_and_content_separate(self):
        diagnostic = runpy.run_path(str(ROOT / 'scripts/report-profile-view.py'))
        checks = runpy.run_path(str(ROOT / 'scripts/check-profile-imports.py'))
        compare = diagnostic['compare_proof_references']
        original = diagnostic['example']('PROOF_VERIFIED')
        self.assertEqual(compare(original, b'')['status'], 'INVALID_INPUT')
        self.assertEqual(compare(original, diagnostic['example']('DIRECT_VERIFIED'))['status'], 'NOT_PROOF')
        data = c.decode(original)
        data['payload']['profile']['profile_id'] = 'acl.vp.stats.alternate'
        self.assertEqual(compare(c.encode(data), original)['status'], 'DIFFERENT_PROFILE')
        for action, label, _, data, _ in checks['registration_cases']():
            method, _, field = label.partition('/')
            if method != 'PROOF_VERIFIED' or field not in checks['STATIC'] or action not in ('both-static', 'rename'):
                continue
            with self.subTest(field=field, action=action):
                result = compare(c.encode(data), original)
                self.assertEqual(result['status'], 'COMPARED')
                self.assertEqual(result['external_identity'], 'NOT_VERIFIED')
                self.assertEqual(set(result['fields']), set(checks['STATIC']))
                for name, row in result['fields'].items():
                    self.assertEqual(row['same_schema_declaration'], field != name or action != 'rename')
                    self.assertEqual(row['same_reference_bytes'], field != name or action != 'both-static')

    def test_proof_wrapper_is_checked_separately_from_static_bytes(self):
        diagnostic = runpy.run_path(str(ROOT / 'scripts/report-profile-view.py'))
        checks = runpy.run_path(str(ROOT / 'scripts/check-profile-imports.py'))
        data = c.decode(diagnostic['example']('PROOF_VERIFIED'))
        spec = data['payload']['profile']['verified_claim_spec']
        value = next(x['value'] for x in spec['static_bindings'] if x['slot'] == 'verifier_ref')
        for alias, wrapper, expected in [('VerifierRef', 'FIELD_SCHEMA', 'PASS'),
                                         ('SystemRef', 'WRONG_SCHEMA', 'REJECT')]:
            value['schema_ref'] = checks['schema_rows'](data, alias)[0]
            result = diagnostic['report'](c.encode(data), registration=True)
            row = result['parameter_evidence']['method_parameters.verifier_ref']
            self.assertEqual((result['round_trip'], result['registration']), ('PASS', expected))
            self.assertEqual((row['static_value'], row['static_schema']), ('MATCH', wrapper))

    def test_resource_roles_never_derive_budget_from_opaque_bytes(self):
        diagnostic = runpy.run_path(str(ROOT / 'scripts/report-profile-view.py'))
        checks = runpy.run_path(str(ROOT / 'scripts/check-profile-imports.py'))
        for method in DRIVER['METHODS']:
            data = c.decode(diagnostic['example'](method))
            profile = data['payload']['profile']
            expected = {'contract_tuple_constraints.resource_bounds': 'TASK_CONTRACT'}
            if method == 'DIRECT_VERIFIED':
                expected['method_parameters.resource_bound'] = 'DIRECT_PREDICATE'
            if method == 'PROOF_VERIFIED':
                expected['method_parameters.verification_cost_bound'] = 'PROOF_VERIFICATION'

            def verify(raw, registration, carrier, status):
                result = diagnostic['report'](raw, registration)
                self.assertEqual((result['round_trip'], result['registration']), ('PASS', status))
                rows = result['resource_bounds']
                self.assertEqual({path: row['role'] for path, row in rows.items()}, expected)
                for row in rows.values():
                    self.assertEqual((row['carrier'], row['limit_exceeded']), (carrier, 'NOT_VERIFIED'))
                    if carrier == 'PASS':
                        self.assertEqual(row['schema_id'], 'acl.schema.test-resourcebounds@1')

            verify(c.encode(data), True, 'PASS', 'PASS')
            profile['result_equivalence'].update(relation_kind='DECIDER_PREDICATE',
                                                  decider_ref='acl.pred.test@1.0.0',
                                                  decider_resource_bound=c.encode({'gas_limit': 10}))
            expected['result_equivalence.decider_resource_bound'] = 'EQUIVALENCE_DECIDER'
            verify(c.encode(data), True, 'PASS', 'PASS')
            verify(c.encode(profile), False, 'NO_CONTEXT', 'NO_CONTEXT')
            ref, doc = checks['schema_rows'](data, 'ResourceBounds')
            data['schema_documents'].remove(doc)
            verify(c.encode(data), True, 'INVALID_CONTEXT', 'REJECT')
            entries = data['schema_lock']['entries']
            entries.remove(next(row for row in entries if row['ref'] is ref))
            verify(c.encode(data), True, 'MISSING_ALIAS', 'REJECT')

    def test_typed_schema_view_round_trips(self):
        DRIVER['check_tg8']()
        same = DRIVER['same_view']
        self.assertTrue(same({'a': True, 'b': ['x']}, {'b': ['x'], 'a': True}))
        self.assertFalse(same([True], [1]))
        self.assertFalse(same(['b', 'a', 'b'], ['a', 'b', 'b']))
        self.assertFalse(same(['b', 'a', 'b'], ['b', 'a']))

    def test_type_evidence_is_separate_from_invalid_input(self):
        for module in (c, o):
            for name in (None, ''):
                with self.assertRaises(c.MissingTypeEvidence):
                    module.from_view(name, '10')
                with self.assertRaises(c.MissingTypeEvidence):
                    module.inspect(name, b'\x0a')
            with self.assertRaises(c.UnsupportedSchemaView):
                module.from_view('Unknown', '10')
        with self.assertRaises(c.UnsupportedSchemaView):
            o.project(b'opaque', 'native')
        with self.assertRaises(c.CodecError) as invalid:
            c.from_view('uint', '01')
        self.assertIs(type(invalid.exception), c.CodecError)

    def test_unfrozen_wire_forms_fail_closed_in_both_directions(self):
        for kind in ('MethodParameters', 'PredicateSignature'):
            with self.assertRaisesRegex(c.CodecError, 'no frozen Schema View'):
                o.inspect(kind, c.encode({}))
            with self.assertRaisesRegex(c.CodecError, 'no frozen Schema View'):
                o.from_view(kind, {})
        with self.assertRaisesRegex(c.CodecError, 'not frozen'):
            o.project(b'x', 'native')


if __name__ == '__main__':
    unittest.main()
