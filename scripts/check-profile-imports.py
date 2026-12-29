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


def registration_examples():
    rows = {r['id']: r for r in driver['rows_of']('commitment-bindings') if r['valid']}
    for method in PARAMETERS:
        row = rows['method-registration-' + method]
        mode = 'commitments:' + row['lock_pin']
        original = c.decode(bytes.fromhex(row['cbor_hex']))
        yield method, mode, original


def registration_cases():
    for method, mode, original in registration_examples():
        fields = PARAMETERS[method]
        yield 'registration', method, mode, original, 'PASS'
        # R8 forwards all four methods to the SV-08 exclusion check (#246).
        for field, value, expected in (('digest', b'x' * 32, 'PASS'),
                                       ('id', 'acl.ecr.other', 'SV-08'),
                                       ('version', [1, 0, 1], 'SV-08')):
            data = copy.deepcopy(original)
            data['payload']['profile']['excluded_claims']['registry_ref'][field] = value
            yield 'exclusion-ref-' + field, method, mode, data, expected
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


def proof_inputs():
    """Only R8 supplies a template. Only claim-guard supplies concrete values."""
    r8 = runpy.run_path(str(ROOT / 'scripts/check-commitment-bindings.py'))
    r9 = runpy.run_path(str(ROOT / 'scripts/check-runtime-bindings.py'))
    for op in ('registration', 'claim-guard'):
        base, lock = r8['fixture'](op, 'PROOF_VERIFIED')
        yield op, 'commitments:' + lock.hex(), base, 'payload'
    base, lock, contract = r9['fixture']('ROUND_TRANSITION_NO_SNAPSHOT', 'PROOF_VERIFIED')
    yield 'runtime', 'runtime-bindings:' + lock.hex() + ':' + contract.hex(), base, 'envelope'


def proof_cases():
    """Mutate independently supplied copies, including coordinated substitutions."""
    for op, mode, base, key in proof_inputs():
        yield 'proof-original', op, mode, base, 'PASS'
        for field, slot in STATIC.items():
            label = op + '/' + field
            alias = PARAMETERS['PROOF_VERIFIED'][field]
            changes = {'field': 'SV-44', 'static': 'SV-44', 'aligned': 'PASS',
                       'integer': 'REJECT', 'missing-import': 'REJECT'}
            if op == 'claim-guard':
                changes.update(concrete='SV-35', stale='SV-35')
            for change, expected in changes.items():
                data = copy.deepcopy(base)
                q = data[key]
                profile = q['profile']
                spec = profile['verified_claim_spec']
                wrapped = next(x['value'] for x in spec['static_bindings'] if x['slot'] == slot)
                value = 1 if change == 'integer' else b'other-reference'
                if change in ('field', 'aligned', 'integer', 'stale'):
                    profile['method_parameters'][field] = value
                if change in ('static', 'aligned', 'integer', 'stale'):
                    wrapped['canonical_bytes'] = c.encode(value)
                if change == 'missing-import':
                    ref, doc = schema_rows(data, alias)
                    data['schema_documents'].remove(doc)
                    entries = data['schema_lock']['entries']
                    entries.remove(next(row for row in entries if row['ref'] is ref))
                if op == 'claim-guard' and change in ('concrete', 'aligned', 'integer'):
                    actual = q['claim_binding']['concrete_bindings']
                    next(x['value'] for x in actual if x['slot_id'] == slot)['canonical_bytes'] = c.encode(value)
                yield 'proof-' + change, label, mode, data, expected

            # Keep the native payload identical, changing only its declared schema.
            for other in STATIC:
                data = copy.deepcopy(base)
                q = data[key]
                spec = q['profile']['verified_claim_spec']
                wrapper = next(x['value'] for x in spec['static_bindings'] if x['slot'] == slot)
                ref, _ = schema_rows(data, PARAMETERS['PROOF_VERIFIED'][other])
                wrapper['schema_ref'] = ref
                if op == 'claim-guard':
                    actual = q['claim_binding']['concrete_bindings']
                    next(x['value'] for x in actual if x['slot_id'] == slot)['schema_ref'] = ref
                yield 'proof-schema', label + '/' + other, mode, data, 'PASS' if field == other else 'SV-44'

        data = copy.deepcopy(base)
        _, doc = schema_rows(data, 'NativeValue')
        doc['content'] = c.encode(dict(c.decode(doc['content']), representation='OPAQUE_BSTR'))
        yield 'proof-false-adapter', op, mode, data, 'SV-44'

        for slot in (*STATIC.values(), 'output_ref', 'proof_ref'):
            for change in ('drop', 'source', 'type'):
                data = copy.deepcopy(base)
                q = data[key]
                spec = q['profile']['verified_claim_spec']
                declarations = [spec['binding_schema']]
                if 'template' in q:
                    declarations.append(q['template']['slot_decls'])
                for rows in declarations:
                    row = next(x for x in rows if x['slot'] == slot)
                    if change == 'drop':
                        rows.remove(row)
                    elif change == 'type':
                        row['decl']['value_type'] = 'VERSION'
                    elif slot in STATIC.values():
                        row['decl'].update(kind='RUNTIME', source='EVIDENCE_CHAIN')
                    else:
                        row['decl']['source'] = 'RECEIPT'
                if change != 'type':
                    spec['static_bindings'] = [x for x in spec['static_bindings'] if x['slot'] != slot]
                if op == 'claim-guard' and change == 'drop':
                    actual = q['claim_binding']['concrete_bindings']
                    actual.remove(next(x for x in actual if x['slot_id'] == slot))
                yield 'proof-' + change, op + '/' + slot, mode, data, 'SV-06'


def resource_cases():
    """Exercise each shared Profile input with and without a resolvable import."""
    selection = runpy.run_path(str(ROOT / 'scripts/check-selection-assets.py'))
    runtime = runpy.run_path(str(ROOT / 'scripts/check-runtime-bindings.py'))
    for method, mode, original in registration_examples():
        tag = 'SNAPSHOT_FREEZE' if method == 'REEXEC_BOUNDED' else 'ROUND_TRANSITION_NO_SNAPSHOT'
        rt, lock, contract = runtime['fixture'](tag, method)
        inputs = [(mode, original, 'payload'),
                  ('runtime-bindings:' + lock.hex() + ':' + contract.hex(), rt, 'envelope')]
        for operation in ('profile-refs', 'applicability-test'):
            asset, lock = selection['fixture'](operation, method)
            inputs.append(('registration-assets:' + lock.hex(), asset, 'payload'))
        for call, base, key in inputs:
            label = method + '/' + base.get('operation', tag)
            # Exercise the optional field and unequal carriers in the positive control.
            base[key]['profile']['result_equivalence'].update(
                relation_kind='DECIDER_PREDICATE', decider_ref='acl.pred.test@1.0.0',
                decider_resource_bound=b'decider-limit')
            yield 'bounds-distinct', label, call, base, 'PASS'
            data = copy.deepcopy(base)
            profile = data[key]['profile']
            profile['contract_tuple_constraints']['resource_bounds'] = 1
            yield 'bounds-contract', label, call, data, 'REJECT'
            data = copy.deepcopy(base)
            data[key]['profile']['result_equivalence']['decider_resource_bound'] = 1
            yield 'bounds-decider', label, call, data, 'REJECT'
            data = copy.deepcopy(base)
            _, doc = schema_rows(data, 'ResourceBounds')
            data['schema_documents'].remove(doc)
            entries = data['schema_lock']['entries']
            entries.remove(next(row for row in entries if row['alias'] == 'ResourceBounds'))
            yield 'bounds-unresolved', label, call, data, 'REJECT'

        # R8: one schema for all roles, irrespective of equality or meaning of payloads.
        for change in ('equal', 'empty', 'duplicate', 'bool-version'):
            data = copy.deepcopy(original)
            profile = data['payload']['profile']
            ref, doc = schema_rows(data, 'ResourceBounds')
            if change == 'duplicate':
                other = copy.deepcopy(doc)
                other['ref']['id'] = 'acl.schema.test-second-bounds@1'
                other['content'] = c.encode(dict(c.decode(doc['content']), id=other['ref']['id']))
                data['schema_documents'].append(other)
                entries = data['schema_lock']['entries']
                position = next(i for i, row in enumerate(entries) if row['ref'] is ref)
                entries.insert(position, dict(alias='ResourceBounds', ref=other['ref']))
            elif change == 'bool-version':
                doc['content'] = c.encode(dict(c.decode(doc['content']), version=[True, 0, 0]))
            else:
                value = b'test-resource-bound' if change == 'equal' else b''
                profile['contract_tuple_constraints']['resource_bounds'] = value
                profile['result_equivalence']['decider_resource_bound'] = value
            yield 'bounds-' + change, method, mode, data, 'PASS' if change in ('equal', 'empty') else 'REJECT'


def check(binary=None):
    cases = [*registration_cases(), *runtime_cases(), *resource_cases(), *proof_cases()]
    requests = [(mode, c.encode(data).hex()) for _, _, mode, data, _ in cases]
    rust = driver['run_rust'](binary, requests) if binary else None
    counts = Counter()
    for i, ((group, label, mode, data, expected), (_, raw)) in enumerate(zip(cases, requests, strict=True)):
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
                assert not driver['rejected'](answer) and answer['operation'] == data['operation'], context
                assert answer['full_schema_valid'] is False, context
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
