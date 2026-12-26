# SPDX-License-Identifier: Apache-2.0
"""External type resolution is separate from carrier and registration checks."""
import json
from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[2]
checks = runpy.run_path(str(ROOT / 'scripts/check-external-schemas.py'))
reporter = checks['reporter']
c, Rules = checks['c'], checks['Rules']


def evaluate(data, rules):
    return reporter['report'](c.encode(data), registration=True, rules=Rules(json.dumps(rules)))


def fixture(method='DIRECT_VERIFIED'):
    return c.decode(reporter['example'](method)), json.loads(checks['RULES'])


class ExternalSchemaTests(unittest.TestCase):
    def test_external_controls(self):
        counts = checks['check']()
        self.assertEqual((counts['published'], counts['typed'], counts['invalid-inner']), (99, 12, 15))

    def test_all_occurrences_are_accounted_for(self):
        aliases = set()
        for method, count in checks['COUNTS'].items():
            data, rules = fixture(method)
            result = evaluate(data, rules)
            resolution = result['schema_resolution']
            self.assertEqual(resolution['status'], 'DECLARED_CHECKS_PASSED')
            self.assertEqual(len(resolution['fields']), count)
            for row in resolution['fields'].values():
                aliases.add(row['alias'])
                self.assertEqual((row['rule'], row['inner']), ('MATCH', 'NOT_DECLARED'))
            self.assertEqual(result['external_semantics'], 'NOT_VERIFIED')
        self.assertEqual(aliases, {row['alias'] for row in rules})

    def test_opaque_inner_failure_cannot_be_masked(self):
        data, rules = fixture()
        profile = data['payload']['profile']
        profile['documentation'] = b'\x18\x0a'
        doc = next(x for x in rules if x['alias'] == 'DocBlock')
        path = 'documentation'
        for kind, inner, summary in [(None, 'NOT_DECLARED', 'DECLARED_CHECKS_PASSED'),
                                     ('future', 'UNSUPPORTED', 'INCOMPLETE'),
                                     ('uint', 'INVALID', 'REJECT')]:
            if kind:
                doc['embedded_cbor'] = kind
            result = evaluate(data, rules)
            self.assertEqual((result['round_trip'], result['registration']), ('PASS', 'PASS'))
            self.assertEqual(result['schema_resolution']['status'], summary)
            row = result['schema_resolution']['fields'][path]
            self.assertEqual((row['inner'], row['carrier_cbor_hex']), (inner, '42180a'))
        profile[path] = b'\x0a'
        row = evaluate(data, rules)['schema_resolution']['fields'][path]
        self.assertEqual((row['inner_view'], row['carrier_cbor_hex']), ('10', '410a'))

    def test_layer_is_independent_of_json_appearance(self):
        data, rules = fixture()
        doc = next(x for x in rules if x['alias'] == 'DocBlock')
        for kind, payload in [('uint', '0a'), ('text', '623130'), ('bytes', '4110')]:
            doc['embedded_cbor'] = kind
            data['payload']['profile']['documentation'] = bytes.fromhex(payload)
            result = evaluate(data, rules)
            row = result['schema_resolution']['fields']['documentation']
            self.assertEqual((row['embedded_cbor'], row['inner_view']), (kind, '10'))
            self.assertEqual(row['carrier_cbor_hex'], c.encode(bytes.fromhex(payload)).hex())
            self.assertEqual(result['schema_resolution']['status'], 'DECLARED_CHECKS_PASSED')

    def test_context_and_version_are_not_guessed(self):
        data, rules = fixture()
        raw = c.encode(data['payload']['profile'])
        result = reporter['report'](raw, rules=Rules(json.dumps(rules)))
        self.assertEqual(result['schema_resolution']['status'], 'NO_CONTEXT')
        self.assertEqual(evaluate(data, [])['schema_resolution']['status'], 'INCOMPLETE')
        rule = next(x for x in rules if x['alias'] == 'DocBlock')
        rule['version'] = ['1', '0', '1']
        rows = evaluate(data, rules)['schema_resolution']['fields']
        self.assertEqual(rows['documentation']['rule'], 'MISSING_RULE')
        lock = next(x['ref'] for x in data['schema_lock']['entries'] if x['alias'] == 'DocBlock')
        doc = next(x for x in data['schema_documents'] if x['ref']['id'] == lock['id'])
        lock['version'] = doc['ref']['version'] = [1, 0, 1]
        doc['content'] = c.encode(dict(c.decode(doc['content']), version=[1, 0, 1]))
        result = evaluate(data, rules)
        self.assertEqual(result['registration'], 'REJECT')
        self.assertEqual(result['schema_resolution']['status'], 'UNSUPPORTED_CONTEXT')

    def test_proof_field_still_controls_the_wrapper(self):
        data, rules = fixture('PROOF_VERIFIED')
        profile = data['payload']['profile']
        index, item = next((i, x) for i, x in enumerate(profile['verified_claim_spec']['static_bindings'])
                           if x['slot'] == 'verifier_ref')
        path = f'verified_claim_spec.static_bindings[{index}].value'
        result = evaluate(data, rules)['schema_resolution']
        self.assertEqual(result['fields'][path]['alias'], 'VerifierRef')
        item['value']['schema_ref'] = next(x['ref'] for x in data['schema_lock']['entries']
                                           if x['alias'] == 'SystemRef')
        result = evaluate(data, rules)
        self.assertEqual(result['registration'], 'REJECT')
        self.assertEqual(result['schema_resolution']['status'], 'REJECT')
        self.assertEqual(result['schema_resolution']['fields'][path]['rule'], 'CONFLICT')

    def test_invalid_lock_is_distinct_from_absent_rules(self):
        data, rules = fixture()
        del data['schema_lock']['entries'][0]['ref']['digest']
        result = evaluate(data, rules)
        self.assertEqual(result['round_trip'], 'PASS')
        self.assertEqual(result['registration'], 'REJECT')
        self.assertEqual(result['schema_resolution']['status'], 'INVALID_CONTEXT')
