# SPDX-License-Identifier: Apache-2.0
"""Independent object evidence for Profile v2. Fixtures are local test data only."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/report-profile-view.py'
reporter = runpy.run_path(str(SCRIPT))
c, Rules = reporter['c'], reporter['ExternalSchemas']
Objects = reporter['ObjectEvidence']
RULES = (ROOT / 'tests/verification_profile/codec/external-rules-test.json').read_text()
PROOF = 'PROOF_VERIFIED'
PATH = 'method_parameters.verifier_ref'
VERSION = ['1', '0', '0']
VERIFIER = dict(alias='VerifierRef', id='acl.schema.test-verifierref@1',
                version=VERSION, ref_hex='7665726966696572')
ISSUER = dict(alias='EvidenceIssuerRef', id='acl.schema.evidence-issuer-ref@1',
              version=VERSION, ref_hex='69')
EVIDENCE = dict(alias='EvidenceRef', id='acl.schema.evidence-ref@1', version=VERSION,
                ref_hex='65', evidence_version=VERSION, issuer=ISSUER)
CONTENT = '00ff0100'


def rules_for(*aliases, mode='EXACT_BYTES'):
    rules = json.loads(RULES)
    for row in rules:
        if row['alias'] in aliases:
            row['object_lookup'] = mode
    return rules


def expected(path=PATH, ref=VERIFIER, **change):
    row = dict(profile_id='acl.vp.stats.audit', profile_version=VERSION,
               verification_method=PROOF, path=path, reference=ref, content_hex=CONTENT)
    return dict(row, **change)


def observed(ref=VERIFIER, content=CONTENT):
    return dict(reference=ref, content_hex=content)


def fixture(method=PROOF):
    return c.decode(reporter['example'](method))


def run(data, bindings, records, rules=None, files=None):
    if rules is None:
        rules = rules_for('VerifierRef')
    evidence = Objects(json.dumps(bindings), json.dumps(records), files)
    return reporter['report'](c.encode(data), True, Rules(json.dumps(rules)), objects=evidence)


def verifier(data, bindings, records, rules=None, files=None):
    return run(data, bindings, records, rules, files)['object_resolution']['fields'][PATH]


def replace_verifier(data, value):
    profile = data['payload']['profile']
    profile['method_parameters']['verifier_ref'] = value
    bindings = profile['verified_claim_spec']['static_bindings']
    next(entry for entry in bindings if entry['slot'] == 'verifier_ref')['value']['canonical_bytes'] = c.encode(value)


class ObjectEvidenceTests(unittest.TestCase):
    def test_all_direct_reference_positions_with_explicit_test_locators(self):
        # Independent paths and payloads, never inferred from the Profile being checked.
        dimensions = {
            'scope.geography[0]': ('RegionID', b'region'),
            'scope.fault_domains[0]': ('FaultDomainID', b'domain'),
            'scope.environment_class': ('EnvironmentClassID', b'host'),
            'evidence_ref': ('EvidenceRef', b'e'),
            'revocation_channel': ('ChannelRef', b'channel'),
            'evidence_issuer_ref': ('EvidenceIssuerRef', b'i'),
        }
        extras = {
            'DIRECT_VERIFIED': {},
            PROOF: {'method_parameters.proof_system_ref': ('SystemRef', b'proof-system'),
                    'method_parameters.public_params_ref': ('ParamsRef', b'public-params'),
                    'method_parameters.statement_binding_rule': ('BindingRuleRef', b'binding-rule'),
                    PATH: ('VerifierRef', b'verifier')},
            'REEXEC_BOUNDED': {
                'method_parameters.snapshot_schema_ref': ('SchemaRef', b'snapshot-schema'),
                'method_parameters.population_definition': ('PopulationDefRef', b'population'),
                'method_parameters.randomness_commitment': ('CommitmentSchemeRef', b'commitment'),
                'liveness_parameters.calibration_dataset_ref': ('DatasetRef', b'dataset'),
                'liveness_parameters.calibration_environment': ('EnvironmentClassID', b'host')},
            'REEXEC_AUDIT_ONLY': {'method_parameters.evidence_retention': ('RetentionPolicyRef', b'opaque retention')},
        }
        ids = {x['alias']: x['id'] for x in json.loads(RULES)}
        bindings, materials = [], {}
        for method, count in [('DIRECT_VERIFIED', 2), (PROOF, 2), ('REEXEC_BOUNDED', 6), ('REEXEC_AUDIT_ONLY', 1)]:
            fields = [(path, value, {}) for path, value in extras[method].items()]
            for i in range(count):
                fields.extend((f'assumption_references[{i}].{key}', value, dict(assumption_id=f'ACL-ASM-000{i+1}'))
                              for key, value in dimensions.items())
            for path, (alias, raw), selector in fields:
                ref = dict(alias=alias, id=ids[alias], version=VERSION, ref_hex=raw.hex())
                if alias == 'EvidenceRef':
                    ref.update(evidence_version=VERSION, issuer=ISSUER)
                payload = b'test object/' + alias.encode()
                bindings.append(expected(path, ref, verification_method=method, content_hex=payload.hex(), **selector))
                materials[alias] = observed(ref, payload.hex())
        self.assertEqual((len(bindings), len(materials)), (76, 15))
        for method, count in [('DIRECT_VERIFIED', 12), (PROOF, 16), ('REEXEC_BOUNDED', 41), ('REEXEC_AUDIT_ONLY', 7)]:
            resolution = run(fixture(method), bindings, list(materials.values()), rules_for(*materials))['object_resolution']
            self.assertEqual(resolution['status'], 'EXACT_MATCH', resolution)
            self.assertEqual(len(resolution['fields']), count)
            self.assertTrue(all(x['content'] == 'MATCH' for x in resolution['fields'].values()))

    def test_same_reference_bytes_cannot_cross_roles(self):
        data = fixture()
        replace_verifier(data, b'proof-system')
        wrong = dict(alias='SystemRef', id='acl.schema.test-systemref@1',
                     version=VERSION, ref_hex=b'proof-system'.hex())
        wanted = dict(VERIFIER, ref_hex=wrong['ref_hex'])
        self.assertEqual(verifier(data, [expected(ref=wanted)], [observed(wrong)])['reason'], 'NOT_SUPPLIED')
        self.assertEqual(verifier(data, [expected(ref=wanted)], [observed(wanted)])['status'], 'EXACT_MATCH')
        # A missing second expectation cannot mask an explicit mismatch.
        result = run(data, [expected()], [observed(wanted)], rules_for('VerifierRef', 'ParamsRef'))
        self.assertEqual(result['object_resolution']['status'], 'REJECT')

    def test_controlled_substitution_of_both_copies(self):
        data = fixture()
        other = dict(VERIFIER, ref_hex='00ff')
        records = [observed(), observed(other)]
        for changed in (False, True):
            if changed:
                replace_verifier(data, b'\x00\xff')
            report = run(data, [expected()], records)
            self.assertEqual((report['round_trip'], report['registration'], report['schema_resolution']['status']),
                             ('PASS', 'PASS', 'DECLARED_CHECKS_PASSED'))
            resolution = report['object_resolution']
            self.assertEqual(resolution['status'], 'REJECT' if changed else 'EXACT_MATCH')
            self.assertEqual(resolution['fields'][PATH]['observed_rows'], [int(changed)])
            self.assertEqual(resolution['authorization'], 'NOT_VERIFIED')
            self.assertEqual(resolution['source_authentication'], 'NOT_VERIFIED')
            self.assertEqual(report['external_semantics'], 'NOT_VERIFIED')
        self.assertEqual(verifier(data, [expected()], [])['reason'], 'UNEXPECTED_REFERENCE')

    def test_unsynchronized_static_value_cannot_pass(self):
        data = fixture()
        replace_verifier(data, b'changed')
        data['payload']['profile']['method_parameters']['verifier_ref'] = b'verifier'
        self.assertEqual(verifier(data, [expected()], [observed()])['reason'], 'STATIC_BINDING_CONFLICT')

    def test_exact_bytes_and_no_content_fallback(self):
        for content in ('', 'ff0100', '00ff01', '00ff010000', '00ff0000'):
            row = verifier(fixture(), [expected()], [observed(content=content)])
            self.assertEqual((row['status'], row['content']), ('REJECT', 'MISMATCH'))
        missing = expected()
        del missing['content_hex']
        self.assertEqual(verifier(fixture(), [missing], [observed()])['reason'], 'NO_EXPECTED_CONTENT')
        self.assertEqual(verifier(fixture(), [expected()], [])['reason'], 'NOT_SUPPLIED')
        self.assertEqual(verifier(fixture(), [], [observed()])['reason'], 'NO_EXPECTED_BINDING')
        self.assertEqual(verifier(fixture(), [expected(content_hex='')], [observed(content='')])['status'],
                         'EXACT_MATCH')

    def test_conflicts_ignore_order_and_identical_duplicates(self):
        a, b = observed(), observed(content='11')
        for records in ([a, b], [b, a]):
            self.assertEqual(verifier(fixture(), [expected()], records)['reason'], 'OBSERVATIONS_CONFLICT')
        self.assertEqual(verifier(fixture(), [expected()] * 2, [a, a])['status'], 'EXACT_MATCH')
        for change, reason in [(dict(content_hex='11'), 'EXPECTED_CONTENTS_CONFLICT'),
                               (dict(reference=dict(VERIFIER, ref_hex='01')), 'EXPECTED_BINDINGS_CONFLICT')]:
            values = [expected(), expected(**change)]
            for entries in (values, values[::-1]):
                self.assertEqual(verifier(fixture(), entries, [a])['reason'], reason)

    def test_scope_and_exact_lookup_keys(self):
        for change in (dict(profile_id='acl.vp.stats.other'), dict(profile_version=['1','0','1']),
                       dict(verification_method='DIRECT_VERIFIED'), dict(path='method_parameters.proof_system_ref')):
            self.assertEqual(verifier(fixture(), [expected(**change)], [observed()])['reason'], 'NO_EXPECTED_BINDING')
        for change in (dict(alias='SystemRef'), dict(id='acl.schema.other@1'),
                       dict(version=['1','0','1']), dict(ref_hex='00ff')):
            self.assertEqual(verifier(fixture(), [expected()], [observed(dict(VERIFIER, **change))])['reason'],
                             'NOT_SUPPLIED')

    def test_evidence_and_schema_versions_and_issuer_are_independent(self):
        data = fixture()
        source = data['payload']['profile']['assumption_references'][0]
        source['evidence_version'] = [2, 1, 0]
        reference = dict(EVIDENCE, evidence_version=['2','1','0'])
        path = 'assumption_references[0].evidence_ref'
        binding = expected(path, reference, assumption_id='ACL-ASM-0001')
        rules = rules_for('EvidenceRef')

        def check(entries, observations):
            return run(data, entries, observations, rules)['object_resolution']['fields'][path]

        self.assertEqual(check([binding], [observed(reference)])['status'], 'EXACT_MATCH')
        other_issuer = dict(reference, issuer=dict(ISSUER, ref_hex='ff'))
        for other in (EVIDENCE, other_issuer, dict(reference, version=['2','1','0'])):
            self.assertEqual(check([binding], [observed(other)])['reason'], 'NOT_SUPPLIED')
        self.assertEqual(check([dict(binding, assumption_id='ACL-ASM-0002')], [observed(reference)])['status'], 'REJECT')
        source['evidence_issuer_ref'] = b'\xff'
        self.assertEqual(check([binding], [observed(other_issuer)])['reason'], 'UNEXPECTED_REFERENCE')
        source['evidence_issuer_ref'] = b'i'
        rules[:] = [row for row in rules if row['alias'] != 'EvidenceIssuerRef']
        self.assertEqual(check([binding], [observed(other_issuer)])['reason'], 'ISSUER_SCHEMA_UNAVAILABLE')

    def test_repeated_evidence_requires_a_binding_for_each_field(self):
        paths = [f'assumption_references[{i}].evidence_ref' for i in range(2)]
        entries = [expected(path, EVIDENCE, assumption_id=f'ACL-ASM-000{i+1}') for i, path in enumerate(paths)]
        rules = rules_for('EvidenceRef')
        for rows, state in [(entries, 'EXACT_MATCH'), (entries[:1], 'INCOMPLETE'),
                            ([entries[0], dict(entries[1], content_hex='55')], 'REJECT')]:
            resolution = run(fixture(), rows, [observed(EVIDENCE)], rules)['object_resolution']
            self.assertEqual(resolution['status'], state)
            self.assertEqual(set(resolution['fields']), set(paths))

    def test_no_inference_from_alias_or_invalid_inner(self):
        data = fixture()
        self.assertNotIn('object_resolution', reporter['report'](c.encode(data), True, Rules(RULES)))
        self.assertEqual(verifier(data, [expected()], [observed()], rules_for())['reason'], 'LOOKUP_NOT_DECLARED')
        rules = rules_for('VerifierRef', mode='LOCATE_ONLY')
        self.assertEqual(verifier(data, [expected()], [observed()], rules)['reason'], 'COMPARISON_NOT_DECLARED')
        rule = next(row for row in rules if row['alias'] == 'VerifierRef')
        rule['embedded_cbor'] = 'uint'
        self.assertEqual(verifier(data, [expected()], [observed()], rules)['reason'], 'INVALID_REFERENCE')
        rule['version'] = ['1','0','1']
        self.assertEqual(verifier(data, [expected()], [observed()], rules)['reason'], 'MISSING_OR_UNSUPPORTED_SCHEMA')
        other = expected(ref=dict(VERIFIER, id='acl.schema.other@1'))
        self.assertEqual(verifier(data, [other], [observed()], rules)['reason'], 'UNEXPECTED_REFERENCE')
        evidence = Objects(json.dumps([expected()]), json.dumps([observed()]))
        profile = data['payload']['profile']
        report = reporter['report'](c.encode(profile), rules=Rules(RULES), objects=evidence)
        self.assertEqual(report['object_resolution']['status'], 'NO_CONTEXT')
        self.assertEqual(reporter['report'](c.encode(data), True, objects=evidence)['object_resolution']['status'], 'NO_RULES')

    def test_reject_malformed_caller_data(self):
        for ref in (dict(VERIFIER, version=[True, '0', '0']), dict(VERIFIER, ref_hex='AA'),
                    dict(VERIFIER, ref_hex=''), dict(EVIDENCE, issuer=VERIFIER), dict(VERIFIER, digest='00')):
            with self.assertRaises(c.CodecError):
                Objects(observed=json.dumps([observed(ref)]))
        with self.assertRaises(c.CodecError):
            Objects(observed='[{"content_hex":"00","content_hex":"aa"}]')
        with self.assertRaises(c.CodecError):
            Objects(observed=json.dumps([dict(observed(), file_key='object')]))

    def test_cli_reads_only_explicitly_named_object_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            args = [sys.executable, '-B', str(SCRIPT), '--example', PROOF]
            for option, data in [('schema-rules', rules_for('VerifierRef')), ('expected-objects', [expected()]),
                                 ('observed-objects', [dict(reference=VERIFIER, file_key='verifier')])]:
                path = directory / option
                path.write_text(json.dumps(data))
                args.extend(['--' + option, str(path)])
            result = json.loads(subprocess.check_output(args))
            self.assertEqual(result['object_resolution']['status'], 'INCOMPLETE')
            obj = directory / 'object'
            for raw, status in [(bytes.fromhex(CONTENT), 'EXACT_MATCH'), (b'changed', 'REJECT')]:
                obj.write_bytes(raw)
                result = json.loads(subprocess.check_output(args + ['--object-file', f'verifier={obj}']))
                self.assertEqual(result['object_resolution']['status'], status)
                self.assertNotIn('content_hex', result['object_resolution']['fields'][PATH])


if __name__ == '__main__':
    unittest.main()
