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
        value = DRIVER['profile_fixtures']()['DIRECT_VERIFIED']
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
        self.assertEqual(counts['registration_accept'], 5)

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
            self.assertEqual(report(standalone), dict(result, registration='NO_CONTEXT'))
        envelope = c.decode(diagnostic['example']('DIRECT_VERIFIED'))
        profile = envelope['payload']['profile']
        params = profile['method_parameters']
        params['predicate_signature'] = b'different opaque test signature'
        result = report(c.encode(envelope), registration=True)
        self.assertEqual(result['opaque_parameters']['method_parameters.predicate_signature'], 'PredicateSignature')
        self.assertEqual(result['external_semantics'], 'NOT_VERIFIED')
        self.assertEqual(result['registration'], 'PASS')
        params['verifier_replication_min'] = 0
        result = report(c.encode(envelope), registration=True)
        self.assertEqual((result['round_trip'], result['registration']), ('PASS', 'REJECT'))
        self.assertIn('replication', result['registration_error'])
        params['predicate_signature'] = {}
        result = report(c.encode(envelope), registration=True)
        self.assertEqual((result['round_trip'], result['registration']), ('INVALID', 'REJECT'))
        self.assertEqual(report(c.encode(dict(profile, schema_version=1)))['round_trip'], 'UNSUPPORTED')
        self.assertEqual(report(b'\xa0', registration=True)['round_trip'], 'NOT_RUN')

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
