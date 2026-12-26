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


def check(binary=None):
    cases = [*published(), *controls()]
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
    return dict(counts, requests=len(cases))


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'codec'
        subprocess.run(['rustc', '--edition=2021', '-D', 'warnings', '-C', 'overflow-checks=yes', '-O',
                        str(ROOT / 'tools/verification_profile/rust/main.rs'), '-o', str(binary)], check=True)
        print(json.dumps(check(binary), sort_keys=True))
