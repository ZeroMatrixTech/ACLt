#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""TG-8 external import controls with independent caller declarations."""
from collections import Counter
import copy
import json
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
driver = runpy.run_path(str(ROOT / 'scripts/check-encoding-objects.py'))
reporter = runpy.run_path(str(ROOT / 'scripts/report-profile-view.py'))
c = driver['c']
Rules = reporter['ExternalSchemas']
Imports = reporter['commitments'].Imports
RULES = (ROOT / 'tests/verification_profile/codec/external-rules-test.json').read_text()
COUNTS = {'DIRECT_VERIFIED': 19, 'PROOF_VERIFIED': 23, 'REEXEC_BOUNDED': 48, 'REEXEC_AUDIT_ONLY': 9}
DOC = dict(alias='DocBlock', id='acl.schema.test-docblock@1', version=['1', '0', '0'], representation='OPAQUE_BSTR')


def request(envelope, alias, value):
    return dict(schema_lock=envelope['schema_lock'], schema_documents=envelope['schema_documents'],
                alias=alias, value=value)


def result(value, rule='MATCH', inner='NOT_DECLARED', kind=None, view=None):
    row = dict(carrier_cbor_hex=c.encode(value).hex(), rule=rule, inner=inner)
    if kind is not None:
        row['embedded_cbor'] = kind
    if view is not None:
        row['inner_view'] = view
    return row


def published():
    for method, count in COUNTS.items():
        raw = reporter['example'](method)
        data = c.decode(raw)
        profile = data['payload']['profile']
        schema = reporter['o'].profile_view_schema(profile, False)
        rows = list(reporter['declared_imports'](profile, schema, ''))
        assert len(rows) == count
        for path, (alias, value) in rows:
            if alias is None:
                # The four published samples wrap static fields in the R8 TEST adapter.
                assert value['schema_ref']['id'] == 'acl.schema.r8-native-value@1'
                alias, value = 'NativeValue', c.decode(value['canonical_bytes'])
                if method == 'PROOF_VERIFIED':
                    slot = next(row['slot'] for j, row in enumerate(profile['verified_claim_spec']['static_bindings'])
                                if path == f'verified_claim_spec.static_bindings[{j}].value')
                    alias = {'proof_system_ref': 'SystemRef', 'params_ref': 'ParamsRef',
                             'statement_binding_rule': 'BindingRuleRef', 'verifier_ref': 'VerifierRef'}[slot]
            yield 'published', method + '/' + path, RULES, request(data, alias, value), result(value)


def controls():
    envelope = c.decode(reporter['example']('DIRECT_VERIFIED'))
    # Hand-written CBOR and expected JSON. Opaque bytes need not be CBOR.
    valid = [
        ('uint', '0a', '10'), ('int', '20', '-1'), ('text', '623130', '10'),
        ('bytes', '4110', '10'), ('bool', 'f4', False), ('instant', '00', '0'),
        ('digest', '5820' + 'ab' * 32, 'ab' * 32), ('semver', '83010002', ['1', '0', '2']),
        ('rational', '822002', ['-1', '2']), ('time-range', '822000', ['-1', '0']),
        ('version-range', 'a10083010000', {'min_inclusive': ['1', '0', '0']}),
        ('text-set', '826162626161', ['b', 'aa']),
    ]
    for kind, raw, view in valid:
        value = bytes.fromhex(raw)
        rule = dict(DOC, embedded_cbor=kind)
        yield 'typed', kind, json.dumps([rule]), request(envelope, 'DocBlock', value), result(
            value, inner='PASS', kind=kind, view=view)
    for kind, raw in [('uint','180a'), ('uint','0a00'), ('uint','f5'), ('text','0a'),
                      ('text','6365cc81'), ('bytes',''), ('bool','01'), ('int','1b8000000000000000'),
                      ('digest','4110'), ('instant','f6'), ('semver','8301f400'), ('rational','820200'),
                      ('time-range','820101'), ('version-range','a10183010000'), ('text-set','8261616161')]:
        value = bytes.fromhex(raw)
        yield 'invalid-inner', kind + '/' + raw, json.dumps([dict(DOC, embedded_cbor=kind)]), request(
            envelope, 'DocBlock', value), result(value, inner='INVALID', kind=kind)

    # Same CBOR [2,4]: a valid time range, but not a reduced rational.
    value = b'\x82\x02\x04'
    for kind, state, view in [('time-range', 'PASS', ['2', '4']), ('rational', 'INVALID', None)]:
        yield 'same-bytes', kind, json.dumps([dict(DOC, embedded_cbor=kind)]), request(
            envelope, 'DocBlock', value), result(value, inner=state, kind=kind, view=view)
    value = b'\xff'
    q = request(envelope, 'DocBlock', value)
    other = dict(DOC, version=['1','0','1'], embedded_cbor='bool')
    for label, rules, want in [
            ('absent', [], result(value, 'MISSING_RULE', 'NOT_CHECKED')),
            ('other-patch', [other], result(value, 'MISSING_RULE', 'NOT_CHECKED')),
            ('other-id', [dict(DOC, id='acl.schema.other@1')], result(value, 'MISSING_RULE', 'NOT_CHECKED')),
            ('exact-first', [DOC, other], result(value)), ('exact-last', [other, DOC], result(value)),
            ('alias', [dict(DOC, alias='DatasetRef')], result(value, 'CONFLICT', 'NOT_CHECKED')),
            ('representation', [dict(DOC, representation='VERSIONED_REF')], result(value, 'CONFLICT', 'NOT_CHECKED')),
            ('unsupported', [dict(DOC, embedded_cbor='future')], result(value, inner='UNSUPPORTED', kind='future')),
            ('duplicate', [DOC, DOC], None), ('ambiguous', [DOC, dict(DOC, embedded_cbor='text')], None),
            ('bool-version', [dict(DOC, version=[True, '0', '0'])], None),
            ('unknown-key', [dict(DOC, code='unused')], None),
            ('bad-layer', [dict(DOC, representation='VERSIONED_REF', embedded_cbor='text')], None)]:
        yield 'selection', label, json.dumps(rules), q, want
    yield 'selection', 'duplicate-key', json.dumps([DOC]).replace('"DocBlock"', '"DocBlock","alias":"DocBlock"'), q, None
    yield 'carrier', 'map', RULES, dict(q, value={}), None
    yield 'carrier', 'missing-alias', RULES, dict(q, alias='MissingAlias'), None
    yield 'carrier', 'input-cannot-supply-rules', RULES, dict(q, rules=[DOC]), None
    ref = dict(id='acl.test.external', version=[1, 0, 0], digest=bytes(32))
    structured = dict(DOC, id='acl.schema.external-versioned-object-ref@1',
                      alias='ExternalVersionedObjectRef', representation='VERSIONED_REF')
    yield 'carrier', 'structured', json.dumps([structured]), request(
        envelope, structured['alias'], ref), result(ref)
    for label in ('missing', 'ill-typed', 'extra'):
        data = copy.deepcopy(q)
        locked = next(x['ref'] for x in data['schema_lock']['entries'] if x['alias'] == 'DocBlock')
        if label == 'missing':
            del locked['digest']
        elif label == 'ill-typed':
            locked['digest'] = 1
        else:
            locked['profile_digest'] = bytes(32)
        yield 'lock', label, RULES, data, None


def inspect(rules, item):
    c.fields(item, ('schema_lock', 'schema_documents', 'alias', 'value'))
    imports = Imports(item['schema_lock'], item['schema_documents'], None)
    return Rules(rules).inspect(imports, item['alias'], item['value'])


# Independent field paths for the 15 v2 nonempty aliases. For Proof we mutate
# both values so an inequality guard cannot mask an empty reference.
REF_PATHS = {
    'DIRECT_VERIFIED': {
        'ChannelRef': ('assumption_references', 0, 'revocation_channel'),
        'EvidenceIssuerRef': ('assumption_references', 0, 'evidence_issuer_ref'),
        'EvidenceRef': ('assumption_references', 0, 'evidence_ref'),
        'EnvironmentClassID': ('assumption_references', 0, 'scope', 'environment_class'),
        'FaultDomainID': ('assumption_references', 0, 'scope', 'fault_domains', 0),
        'RegionID': ('assumption_references', 0, 'scope', 'geography', 0),
    },
    'PROOF_VERIFIED': {
        'BindingRuleRef': ('method_parameters', 'statement_binding_rule'),
        'SystemRef': ('method_parameters', 'proof_system_ref'),
        'ParamsRef': ('method_parameters', 'public_params_ref'),
        'VerifierRef': ('method_parameters', 'verifier_ref'),
    },
    'REEXEC_BOUNDED': {
        'PopulationDefRef': ('method_parameters', 'population_definition'),
        'CommitmentSchemeRef': ('method_parameters', 'randomness_commitment'),
        'SchemaRef': ('method_parameters', 'snapshot_schema_ref'),
        'DatasetRef': ('liveness_parameters', 'calibration_dataset_ref'),
    },
    'REEXEC_AUDIT_ONLY': {'RetentionPolicyRef': ('method_parameters', 'evidence_retention')},
}


def type_controls():
    rules = json.loads(RULES)
    for method, aliases in REF_PATHS.items():
        data = c.decode(reporter['example'](method))
        for alias in aliases:
            for value in (b'', b'\x00\xff'):
                yield 'reference', alias + '/' + value.hex(), RULES, request(data, alias, value), (
                    result(value) if value else None)
    data = c.decode(reporter['example']('DIRECT_VERIFIED'))
    for alias in ('DocBlock', 'ResourceBounds', 'PredicateSignature'):
        yield 'non-reference', alias, RULES, request(data, alias, b''), (
            None if alias == 'PredicateSignature' else result(b''))

    marker = 'EXC-IMPL-VALIDATOR'
    rule = dict(DOC, embedded_cbor='risk-records')
    for records, present in [([marker], True), (['a', marker], True), ([], False),
                             ([marker.lower()], False), ([marker + ' '], False)]:
        raw = c.encode(records)
        expected = result(raw, inner='PASS', kind='risk-records', view=records)
        expected['records_validator_risk'] = present
        yield 'risk-record', repr(records), json.dumps([rule]), request(data, 'DocBlock', raw), expected
    for raw in [c.encode([marker, marker]), c.encode([marker, 'a']), c.encode(marker), b'\x80\x00']:
        yield 'risk-record', raw.hex(), json.dumps([rule]), request(data, 'DocBlock', raw), result(
            raw, inner='INVALID', kind='risk-records')
    yield 'risk-record', 'wrong alias', json.dumps([dict(rule, alias='DatasetRef')]), request(data, 'DocBlock', b''), None

    path = 'method_parameters.resource_bound'
    measure = dict(metric='work', unit='steps', scope='test', inclusive=True)
    spec = next(row for row in rules if row['alias'] == 'ResourceBounds')
    bound = dict(spec, embedded_cbor='uint', limits={path: measure})
    for label, change in [('valid', {}), ('exclusive', dict(limits={path: dict(measure, inclusive=False)})),
                          ('alias', dict(alias='DocBlock')), ('type', dict(embedded_cbor='int')),
                          ('path', dict(limits={'wrong': measure})), ('scope', dict(limits={path: dict(measure, scope='')})),
                          ('inclusive', dict(limits={path: dict(measure, inclusive=1)}))]:
        expected = result(b'\x0a', inner='PASS', kind='uint', view='10') if label in ('valid', 'exclusive') else None
        yield 'bound-rule', label, json.dumps([dict(bound, **change)]), request(data, 'ResourceBounds', b'\x0a'), expected

    samples = {case[3]['alias']: case[3] for case in published()}
    for rule in rules:
        alias = rule['alias']
        item = copy.deepcopy(samples[alias])
        ref = next(x['ref'] for x in item['schema_lock']['entries'] if x['alias'] == alias)
        doc = next(x for x in item['schema_documents'] if x['ref']['id'] == ref['id'])
        new_id = 'acl.schema.alternative@1'
        ref['id'] = doc['ref']['id'] = new_id
        doc['content'] = c.encode(dict(c.decode(doc['content']), id=new_id))
        matched = json.dumps([dict(rule, id=new_id)])
        if rule['id'].startswith('acl.schema.test-'):
            yield 'independent-id', alias, RULES, item, result(item['value'], 'MISSING_RULE', 'NOT_CHECKED')
            yield 'independent-id', alias, matched, item, result(item['value'])
        else:
            yield 'reserved-id', alias, matched, item, None


def profile_cases():
    samples = {row['id']: row for row in driver['rows_of']('commitment-bindings') if row['valid']}
    for method, aliases in REF_PATHS.items():
        sample = samples['method-registration-' + method]
        base = c.decode(bytes.fromhex(sample['cbor_hex']))
        original = base['payload']['profile']
        original_view = reporter['o'].inspect('VerificationProfile', c.encode(original))['schema_view']
        for alias, path in aliases.items():
            for value in (b'', b'\x00\xff'):
                data, view = copy.deepcopy(base), copy.deepcopy(original_view)
                profile = data['payload']['profile']
                for target, payload in ((profile, value), (view, value.hex())):
                    child = target
                    for segment in path[:-1]:
                        child = child[segment]
                    child[path[-1]] = payload
                    if method == 'PROOF_VERIFIED':
                        slot = 'params_ref' if path[-1] == 'public_params_ref' else path[-1]
                        bindings = target['verified_claim_spec']['static_bindings']
                        wrapped = next(x['value'] for x in bindings if x['slot'] == slot)
                        raw = c.encode(value)
                        wrapped['canonical_bytes'] = raw if target is profile else raw.hex()
                label = alias + '/' + value.hex()
                valid = bool(value)
                native = c.encode(profile).hex()
                yield label, 'commitments:' + sample['lock_pin'], c.encode(data).hex(), valid, None
                yield label, 'profile-l2', native, valid, None
                yield label, 'object-VerificationProfile', native, valid, native
                yield label, 'view-object-VerificationProfile', json.dumps(view), valid, native


def check_profiles(binary=None):
    cases = list(profile_cases())
    rust = driver['run_rust'](binary, [(mode, data) for _, mode, data, _, _ in cases]) if binary else None
    for i, (label, mode, data, valid, native) in enumerate(cases):
        try:
            py = driver['python_result'](mode, data)
        except c.CodecError as error:
            py = {'error': str(error)}
        for language, answer in [('python', py)] + ([('rust', rust[i])] if rust else []):
            context = label, mode, language, valid, answer.get('error')
            assert driver['rejected'](answer) != valid, context
            if valid and native:
                assert answer['cbor_hex'] == native, context
    return len(cases)


def lookup_controls():
    # The policy is outside the envelope. A locator has no effect on a different version.
    rules = {row['alias']: row for row in json.loads(RULES)}
    samples = {case[3]['alias']: case[3] for case in published()}
    for group in REF_PATHS.values():
        for alias in group:
            item = samples[alias]
            for mode in ('EXACT_BYTES', 'LOCATE_ONLY'):
                rule = dict(rules[alias], object_lookup=mode)
                expected = dict(result(item['value']), object_lookup=mode)
                yield 'lookup', alias + '/' + mode, json.dumps([rule]), item, expected
    item = samples['VerifierRef']
    rule = dict(rules['VerifierRef'], object_lookup='EXACT_BYTES')
    for alias in ('PredicateSignature', 'DocBlock', 'ResourceBounds', 'NativeValue'):
        bad = dict(rules[alias], object_lookup='EXACT_BYTES')
        yield 'lookup-config', alias, json.dumps([bad]), item, None
    for change in (dict(object_lookup=True), dict(object_lookup='unknown'), dict(representation='NATIVE_CBOR')):
        yield 'lookup-config', repr(change), json.dumps([dict(rule, **change)]), item, None
    other = dict(rule, version=['1', '0', '1'])
    yield 'lookup-config', 'other-version', json.dumps([other]), item, result(item['value'], 'MISSING_RULE', 'NOT_CHECKED')
    yield 'lookup-config', 'injected', RULES, dict(item, object_lookup='EXACT_BYTES'), None


def check(binary=None):
    cases = [*published(), *controls(), *type_controls(), *lookup_controls()]
    requests = [('external-schema:' + rules.encode().hex(), c.encode(item).hex())
                for _, _, rules, item, _ in cases]
    rust = driver['run_rust'](binary, requests) if binary else None
    counts = Counter()
    for i, (group, label, rules, item, expected) in enumerate(cases):
        try:
            py = inspect(rules, c.decode(c.encode(item)))
        except c.CodecError as error:
            py = {'error': str(error)}
        for language, answer in [('python', py)] + ([('rust', rust[i])] if rust else []):
            context = group, label, language, answer, expected
            if expected is None:
                assert driver['rejected'](answer), context
            else:
                assert driver['same_view'](answer, expected), context
        counts[group] += 1
    counts['profile-boundary'] = check_profiles(binary)
    return dict(counts, requests=sum(counts.values()))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'codec'
        subprocess.run(['rustc', '--edition=2021', '-D', 'warnings', '-C', 'overflow-checks=yes', '-O',
                        str(ROOT / 'tools/verification_profile/rust/main.rs'), '-o', str(binary)], check=True)
        print(json.dumps(check(binary), sort_keys=True))
