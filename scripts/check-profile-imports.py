#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""TG-8 controls for Profile parameters and their explicit import context."""
from collections import Counter
import copy
import json
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
driver = runpy.run_path(str(ROOT / 'scripts/check-encoding-objects.py'))
c = driver['c']

# Independent expectations for the four published R8 registration samples.
PARAMETERS = {
    'DIRECT_VERIFIED': {
        'predicate_signature': 'PredicateSignature', 'resource_bound': 'ResourceBounds'},
    'PROOF_VERIFIED': {
        'proof_system_ref': 'SystemRef', 'public_params_ref': 'ParamsRef',
        'statement_binding_rule': 'BindingRuleRef', 'verifier_ref': 'VerifierRef',
        'verification_cost_bound': 'ResourceBounds'},
    'REEXEC_BOUNDED': {
        'population_definition': 'PopulationDefRef', 'snapshot_schema_ref': 'SchemaRef',
        'randomness_commitment': 'CommitmentSchemeRef', 'calibration_dataset_ref': 'DatasetRef',
        'calibration_environment': 'EnvironmentClassID'},
    'REEXEC_AUDIT_ONLY': {'evidence_retention': 'RetentionPolicyRef'},
}
FIXED = {'DatasetRef': 'acl.schema.dataset-ref@1', 'EnvironmentClassID': 'acl.schema.environment-class-id@1'}
STATIC = {'proof_system_ref': 'proof_system_ref', 'public_params_ref': 'params_ref',
          'statement_binding_rule': 'statement_binding_rule', 'verifier_ref': 'verifier_ref'}
SNAPSHOT = {'population_definition': 'population_definition_ref', 'snapshot_schema_ref': 'snapshot_schema_ref',
            'randomness_commitment': 'randomness_rule_ref'}


def schema_rows(data, alias):
    ref = next(x['ref'] for x in data['schema_lock']['entries'] if x['alias'] == alias)
    row = next(x for x in data['schema_documents'] if x['ref']['id'] == ref['id'])
    return ref, row


def registration_cases():
    rows = {r['id']: r for r in driver['rows_of']('commitment-bindings') if r['valid']}
    for method, fields in PARAMETERS.items():
        row = rows['method-registration-' + method]
        mode = 'commitments:' + row['lock_pin']
        original = c.decode(bytes.fromhex(row['cbor_hex']))
        yield 'registration', method, mode, original, 'PASS'
        for key, alias in fields.items():
            label = method + '/' + key
            block = 'liveness_parameters' if alias in FIXED else 'method_parameters'
            for action in ('carrier', 'bytes', 'rename', 'alias', 'remove'):
                data = copy.deepcopy(original)
                profile = data['payload']['profile']
                ref, doc = schema_rows(data, alias)
                definition = c.decode(doc['content'])
                expected = 'REJECT'
                if action == 'carrier':
                    profile[block][key] = {}
                elif action == 'bytes':
                    # A different valid bstr is not necessarily a meaningful payload.
                    profile[block][key] = b'changed'
                    expected = 'SV-44' if key in STATIC else 'PASS'
                    if alias == 'PredicateSignature':
                        expected = 'SV-04'
                elif action == 'rename':
                    # Keep document, lock and record consistent. Only the fixed IDs are prescribed.
                    ref['id'] = doc['ref']['id'] = definition['id'] = 'acl.schema.alternative@1'
                    doc['content'] = c.encode(definition)
                    if alias not in FIXED:
                        expected = 'PASS'
                elif action == 'alias':
                    definition['alias'] = 'Unrelated'
                    doc['content'] = c.encode(definition)
                else:
                    entries = data['schema_lock']['entries']
                    entries.remove(next(x for x in entries if x['alias'] == alias))
                    data['schema_documents'].remove(doc)
                yield action, label, mode, data, expected
            if key in STATIC:
                data = copy.deepcopy(original)
                profile = data['payload']['profile']
                profile[block][key] = b'changed'
                bindings = profile['verified_claim_spec']['static_bindings']
                binding = next(x for x in bindings if x['slot'] == STATIC[key])
                binding['value']['canonical_bytes'] = c.encode(b'changed')
                yield 'both-static', label, mode, data, 'PASS'


def runtime_cases():
    # Use the repository's generated TEST case, leaving historical vector records untouched.
    runtime = runpy.run_path(str(ROOT / 'scripts/check-runtime-bindings.py'))
    direct, lock, contract = runtime['fixture']('ROUND_TRANSITION_NO_SNAPSHOT', 'DIRECT_VERIFIED')
    mode = 'runtime-bindings:' + lock.hex() + ':' + contract.hex()
    yield 'direct-runtime', 'baseline', mode, copy.deepcopy(direct), 'PASS'
    direct['envelope']['profile']['method_parameters']['predicate_signature'] += b' '
    yield 'direct-runtime', 'extra space', mode, direct, 'SV-04'
    for tag in ('SNAPSHOT_FREEZE', 'ROUND_TRANSITION_PRE_FREEZE'):
        original, lock, contract = runtime['fixture'](tag)
        mode = 'runtime-bindings:' + lock.hex() + ':' + contract.hex()
        yield 'runtime', tag, mode, original, 'PASS'
        for key, reference in SNAPSHOT.items():
            data = copy.deepcopy(original)
            envelope = data['envelope']
            envelope['profile']['method_parameters'][key] = b'changed'
            if tag == 'ROUND_TRANSITION_PRE_FREEZE':
                yield 'before-freeze', key, mode, data, 'PASS'
                continue
            yield 'profile-only', key, mode, copy.deepcopy(data), 'SV-81'
            data['runtime_contract'][reference] = b'changed'
            if key != 'randomness_commitment':
                yield 'without-snapshot-update', key, mode, copy.deepcopy(data), 'SV-81'
                external = envelope['payload']['eligibility_snapshot']
                snapshot = c.decode(external['canonical_bytes'])
                snapshot[reference] = b'changed'
                external['canonical_bytes'] = c.encode(snapshot)
            yield 'all-references', key, mode, data, 'PASS'


def check(binary=None):
    cases = [*registration_cases(), *runtime_cases()]
    requests = [(mode, c.encode(data).hex()) for _, _, mode, data, _ in cases]
    rust = driver['run_rust'](binary, requests) if binary else None
    counts = Counter()
    for i, ((group, label, mode, _, expected), (_, raw)) in enumerate(zip(cases, requests, strict=True)):
        try:
            py = driver['python_result'](mode, raw)
        except c.CodecError as error:
            py = {'error': str(error)}
        for language, answer in [('python', py)] + ([('rust', rust[i])] if rust else []):
            context = group, label, language, expected, answer
            if mode.startswith('runtime-bindings:') and expected in ('PASS', 'SV-81'):
                assert not driver['rejected'](answer), context
                assert answer['accepted'] is (expected == 'PASS'), context
                assert answer['failure_rule'] == ('' if expected == 'PASS' else expected), context
            elif expected == 'PASS':
                assert not driver['rejected'](answer) and answer['operation'] == 'registration', context
            else:
                assert driver['rejected'](answer), context
                if expected != 'REJECT':
                    assert expected in answer['error'], context
        counts[group + '/' + expected] += 1
    return dict(counts, requests=len(cases))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'codec'
        subprocess.run(['rustc', '--edition=2021', '-D', 'warnings', '-C', 'overflow-checks=yes', '-O',
                        str(ROOT / 'tools/verification_profile/rust/main.rs'), '-o', str(binary)], check=True)
        print(json.dumps(check(binary), sort_keys=True))
