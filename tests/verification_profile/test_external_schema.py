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

    def test_profile_v2_minimum_checks(self):
        aliases = {key for group in checks['REF_PATHS'].values() for key in group}
        self.assertEqual(len(aliases), 15)
        table = reporter['o'].TABLE['profile_v2_import_checks']
        self.assertEqual({key for key, check in table.items() if check == 'NONEMPTY_BYTES'}, aliases)
        self.assertEqual(set(table), {row['alias'] for row in json.loads(checks['RULES'])})
        for method in checks['COUNTS']:
            data, rules = fixture(method)
            result = evaluate(data, rules)
            for row in result['schema_resolution']['fields'].values():
                self.assertEqual(row['profile_check'], table[row['alias']])
            self.assertEqual(result['dv5_risk_record'],
                             'NOT_VERIFIED' if method == 'DIRECT_VERIFIED' else 'NOT_APPLICABLE')

    def test_nonempty_applies_to_members_not_to_array_shape(self):
        data, rules = fixture()
        scope = data['payload']['profile']['assumption_references'][0]['scope']
        for field in ('geography', 'fault_domains'):
            for items in ([], [b'\xff', b'\x00', b'\xff'], [b'a', b'']):
                scope[field] = items
                result = evaluate(data, rules)
                self.assertEqual(result['round_trip'], 'INVALID' if b'' in items else 'PASS')
            scope[field] = [b'\xff']

    def test_dv5_risk_records_are_explicit_and_conditional(self):
        data, rules = fixture()
        profile = data['payload']['profile']
        doc = next(x for x in rules if x['alias'] == 'DocBlock')
        marker = 'EXC-IMPL-VALIDATOR'
        self.assertIn(marker, profile['excluded_claims']['exclusion_ids'])
        for kind, records, minimum, expected in [
                ('text-set', [marker], 1, 'NOT_VERIFIED'),
                ('risk-records', [marker], 1, 'PASS'),
                ('risk-records', [], 1, 'REJECT'),
                ('risk-records', [marker.lower()], 1, 'REJECT'),
                ('risk-records', [marker, marker], 1, 'REJECT'),
                ('risk-records', [], 2, 'NOT_APPLICABLE')]:
            doc['embedded_cbor'] = kind
            profile['documentation'] = c.encode(records)
            profile['method_parameters']['verifier_replication_min'] = minimum
            output = evaluate(data, rules)
            self.assertEqual(output['round_trip'], 'PASS')
            self.assertEqual(output['dv5_risk_record'], expected)
            self.assertEqual(output['schema_resolution']['status'],
                             'REJECT' if expected == 'REJECT' else 'DECLARED_CHECKS_PASSED')
        profile['method_parameters']['verifier_replication_min'] = 1
        self.assertEqual(evaluate(data, [doc])['schema_resolution']['status'], 'REJECT')
        self.assertEqual(evaluate(data, [])['dv5_risk_record'], 'NOT_VERIFIED')
        self.assertEqual(reporter['report'](c.encode(profile))['dv5_risk_record'], 'NOT_VERIFIED')

    def test_resource_measurement_is_local_to_field_and_context(self):
        data, rules = fixture()
        profile = data['payload']['profile']
        resource = next(x for x in rules if x['alias'] == 'ResourceBounds')
        contract = 'contract_tuple_constraints.resource_bounds'
        direct = 'method_parameters.resource_bound'
        profile['contract_tuple_constraints']['resource_bounds'] = c.encode(10)
        profile['method_parameters']['resource_bound'] = c.encode(10)
        metric = dict(metric='work', unit='steps', scope='example')
        resource.update(embedded_cbor='uint', limits={
            contract: dict(metric, inclusive=False), direct: dict(metric, inclusive=True)})
        usage = dict(metric, id=resource['id'], version=resource['version'], used='10')

        def compare(observations):
            report = reporter['report'](c.encode(data), True, Rules(json.dumps(rules)), observations)
            return {key: row['limit_exceeded'] for key, row in report['resource_bounds'].items()}

        self.assertEqual(compare({contract: usage, direct: usage}), {contract: 'YES', direct: 'NO'})
        self.assertEqual(compare({direct: dict(usage, used='11')}), {contract: 'NOT_VERIFIED', direct: 'YES'})
        self.assertEqual(compare({contract: dict(usage, used='9')})[contract], 'NO')
        for change in (dict(id='acl.schema.other@1'), dict(version=['1','0','1']),
                       dict(metric='size'), dict(unit='bytes'), dict(scope='other')):
            self.assertEqual(compare({direct: dict(usage, **change)})[direct], 'NOT_VERIFIED')
        for used in (True, '01', '-1', str(2**64)):
            with self.assertRaises(c.CodecError):
                compare({direct: dict(usage, used=used)})
        profile['method_parameters']['resource_bound'] = b'\x18\x0a'
        self.assertEqual(compare({direct: usage})[direct], 'NOT_VERIFIED')
        self.assertEqual(evaluate(data, rules)['schema_resolution']['status'], 'REJECT')
        profile['method_parameters']['resource_bound'] = c.encode(10)
        del resource['limits']
        self.assertEqual(compare({direct: usage})[direct], 'NOT_VERIFIED')

    def test_proof_and_equivalence_have_separate_bounds(self):
        data, rules = fixture('PROOF_VERIFIED')
        profile = data['payload']['profile']
        resource = next(x for x in rules if x['alias'] == 'ResourceBounds')
        profile['contract_tuple_constraints']['resource_bounds'] = c.encode(1)
        profile['method_parameters']['verification_cost_bound'] = c.encode(0)
        profile['result_equivalence'].update(relation_kind='DECIDER_PREDICATE',
                                              decider_ref='acl.pred.test@1.0.0',
                                              decider_resource_bound=c.encode(2**64 - 1))
        proof = 'method_parameters.verification_cost_bound'
        decider = 'result_equivalence.decider_resource_bound'
        metric = dict(metric='work', unit='steps', scope='example')
        resource.update(embedded_cbor='uint', limits={key: dict(metric, inclusive=True) for key in (proof, decider)})
        usage = dict(metric, id=resource['id'], version=resource['version'], used=str(2**64 - 1))
        report = reporter['report'](c.encode(data), True, Rules(json.dumps(rules)), {proof: usage, decider: usage})
        self.assertEqual(report['schema_resolution']['status'], 'DECLARED_CHECKS_PASSED')
        self.assertEqual(report['resource_bounds'][proof]['limit_exceeded'], 'YES')
        self.assertEqual(report['resource_bounds'][decider]['limit_exceeded'], 'NO')

    def test_r8_adapter_cannot_be_redeclared_as_opaque(self):
        data, rules = fixture('REEXEC_AUDIT_ONLY')
        doc = next(x for x in data['schema_documents'] if x['ref']['id'] == 'acl.schema.r8-native-value@1')
        doc['content'] = c.encode(dict(c.decode(doc['content']), representation='OPAQUE_BSTR'))
        output = evaluate(data, rules)
        self.assertEqual(output['registration'], 'REJECT')
        self.assertEqual(output['schema_resolution']['status'], 'INVALID_CONTEXT')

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
