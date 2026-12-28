#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""TG-8 structural coverage. This exercises the projection, not business validity."""
from collections import Counter
import copy
from itertools import product
import json
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
driver = runpy.run_path(str(ROOT / 'scripts/check-encoding-objects.py'))
c, o = driver['c'], driver['o']


def examples():
    # Keep both sides of each published pair. Never call project to make an expectation.
    seen = set()
    for row in json.loads(driver['VECTORS'].read_text())['vectors']:
        if row['valid'] and row['mode'].startswith('object-'):
            kind = row['mode'][7:]
            assert kind not in seen, kind
            seen.add(kind)
            yield kind, c.decode(bytes.fromhex(row['input'])), row['view']
    assert seen == set(o.B1_OBJECTS)


def populate(kind, obj, view):
    """Provide paired native/view witnesses for absent fields and empty elements."""
    def reference(source, prefix=''):
        return {k: source[prefix + k] for k in ('id', 'version', 'digest')}

    if kind == 'MainnetAssuranceProfile':
        for data in (obj, view):
            data['supersedes'] = reference(data['header'])
            data['profile_capabilities'][0]['required_assumption_ids'] = ['ACL-ASM-0001']
    elif kind == 'AssumptionStateSnapshot':
        obj['assumption_states'][0]['cause_set'] = [
            dict(cause_code='REVOKED', evidence_ref=b'\x10', observed_event_ref=b'\x20')]
        view['assumption_states'][0]['cause_set'] = [
            dict(cause_code='REVOKED', evidence_ref='10', observed_event_ref='20')]
    elif kind == 'PhaseIValidationRecord':
        obj['failure_reasons'], view['failure_reasons'] = [b'\x10'], ['10']
    elif kind == 'WeakeningEdge':
        obj['evidence_ref'], view['evidence_ref'] = b'\x10', '10'
    elif kind == 'ProfileSelectionPolicy':
        for data in (obj, view):
            first, second = data['expanded_slots']
            first['degraded_from'] = second['degraded_from']
            second['gate'] = first['gate']
            first['enabling_triggers'] = list(second['enabling_triggers'])
    elif kind == 'ReceiptIntent':
        for data in (obj, view):
            data['selection_policy_ref'] = data['profile_ref'].copy()
    elif kind == 'VerificationProfile':
        for data, opaque, ratio, bounds in [
                (obj, b'\x10', [-1, 2], {0: [1, 0, 0], 1: [2, 0, 0]}),
                (view, '10', ['-1', '2'], {'min_inclusive': ['1', '0', '0'], 'max_exclusive': ['2', '0', '0']})]:
            data['supersedes'] = reference(data, 'profile_')
            data['degradation'] = dict(target=reference(data, 'profile_'), triggers=['POPULATION_TOO_SMALL'])
            data['contract_tuple_constraints'].update(frontend_profile_version_range=bounds,
                                                       allowed_effects=[opaque])
            data['method_parameters']['audit_coverage_target'] = ratio
            data['result_equivalence'].update(decider_ref=data['admission_predicate'],
                                               decider_resource_bound=opaque)
            data['cost_parameters'].update(c_proof_estimate=ratio, planning_q_hint=ratio,
                                           direct_cost_ratio_estimate=ratio, draw_quantiles_hint=[ratio, ratio])


def walk(schema, rows, path=(), location=()):
    """Follow declarations even through an absent field or an empty array.

    The path identifies a declaration with [] for an element. A location
    points to one concrete instance in the populated object.
    """
    if isinstance(schema, str):
        if schema in o.TYPES:
            yield from walk(o.TYPES[schema], rows, path, location)
        return
    if 'fields' in schema:
        for key, child in (schema['fields'] | schema['optional']).items():
            values = [r[key] for r in rows if key in r]
            child_path, loc = path + (key,), location + (key,)
            if key in schema['optional']:
                yield 'optional', child_path, loc, (len(values), len(rows))
            yield from walk(child, values, child_path, loc)
    elif 'array' in schema or 'set' in schema:
        elements = [item for row in rows for item in row]
        yield 'element', path, location, len(elements)
        yield from walk(schema.get('array', schema.get('set')), elements, path + ('[]',), location + (0,))
    elif 'enum' in schema:
        yield 'enum', path, location, set(schema['enum']) - set(rows)
    elif 'import_' in schema:
        yield 'import', path, location, schema['import_']


def at(data, path):
    for part in path:
        data = data[part]
    return data


def pairs(counts):
    for kind, native, view in examples():
        counts['objects'] += 1
        schema = o.B1_OBJECTS[kind]
        old = list(walk(schema, [native]))
        populate(kind, native, view)
        new = list(walk(schema, [native]))
        options = []
        assert [x[:3] for x in old] == [x[:3] for x in new]
        for (category, path, loc, before), (_, _, _, after) in zip(old, new, strict=True):
            counts[category] += 1
            label = kind + '.' + '.'.join(path)
            if category == 'optional':
                counts['never_present'] += int(before[0] == 0)
                counts['never_absent'] += int(before[0] == before[1])
                assert after[0] == after[1] > 0, label
                options.append(loc)
                bad = copy.deepcopy(view)
                at(bad, loc[:-1])[loc[-1]] = None
                yield label + ':null', kind, None, bad
            if category == 'element':
                counts['unseen_element'] += int(not before)
                assert after > 0, label
            if category == 'enum':
                assert not after - before, label
                for member in sorted(before):
                    data, expected = copy.deepcopy(native), copy.deepcopy(view)
                    for item in (data, expected):
                        at(item, loc[:-1])[loc[-1]] = member
                    counts['added_members'] += 1
                    yield label + ':' + member, kind, data, expected
                invalid = copy.deepcopy(view)
                at(invalid, loc[:-1])[loc[-1]] = 'NOT_A_MEMBER'
                yield label + ':bad-enum', kind, None, invalid

        # One representative (index 0) per declared path. The current 11
        # roots have no optional fields inside optional fields.
        assert not any(a != b and a == b[:len(a)] for a in options for b in options)
        for mask in product((False, True), repeat=len(options)):
            data, expected = copy.deepcopy(native), copy.deepcopy(view)
            for loc, keep in zip(options, mask, strict=True):
                if not keep:
                    for side in (data, expected):
                        del at(side, loc[:-1])[loc[-1]]
            counts['presence_patterns'] += 1
            yield kind + ':' + ''.join(str(int(bit)) for bit in mask), kind, data, expected


def same_spelling():
    """Three identical JSON strings in one object have different native values."""
    native, view = next((v, w) for k, v, w in examples() if k == 'VerificationProfile')
    native['method_parameters']['min_reexecutions'] = 10
    native['cost_parameters']['cost_model_id'] = '10'
    native['documentation'] = b'\x10'
    view['method_parameters']['min_reexecutions'] = '10'
    view['cost_parameters']['cost_model_id'] = '10'
    view['documentation'] = '10'
    return native, view


def projected_example(value):
    """Expected JSON for the fixtures. Only VersionRange uses integer map keys."""
    if type(value) is bytes:
        return value.hex()
    if type(value) is int:
        return str(value)
    if type(value) is list:
        return [projected_example(item) for item in value]
    if type(value) is dict:
        if 0 in value:
            assert set(value) <= {0, 1}
            return {('min_inclusive', 'max_exclusive')[k]: projected_example(v) for k, v in value.items()}
        assert all(type(k) is str for k in value)
        return {k: projected_example(v) for k, v in value.items()}
    assert type(value) in (str, bool)
    return value


def event_and_path_cases(counts):
    assets = {r['id']: r for r in driver['rows_of']('selection-assets')}

    def paired(label, kind, value, valid=True):
        raw = c.encode(value).hex()
        view = projected_example(value)
        expected = (raw, view) if valid else None
        counts['new_pairs' if valid else 'invalid_pairs'] += 1
        yield label, 'object-' + kind, raw, expected
        yield label, 'view-object-' + kind, json.dumps(view), expected

    def asset(label, row, data, valid):
        counts['asset_accept' if valid else 'asset_reject'] += 1
        return label, row['mode'] + ':' + row['lock_pin'], c.encode(data).hex(), valid or None

    source = assets['valid-events']
    original = c.decode(bytes.fromhex(source['cbor_hex']))
    events = original['payload']['events']
    # Use the published assignments, not the implementation's dispatch table.
    subjects = {e['subject_ref']['tag']: e['subject_ref'] for e in events}
    assert len(subjects) == 6 and len({e['event_kind'] for e in events}) == len(events) == 10
    for tag, subject in subjects.items():
        yield from paired(tag, 'EventSubjectRef', subject)
        yield from paired(tag + ':extra', 'EventSubjectRef', dict(subject, extra='unknown'), False)
        yield from paired(tag + ':missing-id', 'EventSubjectRef', {'tag': tag}, False)
    for i, event in enumerate(events):
        kind = event['event_kind']
        for tag, subject in subjects.items():
            # The substituted subject is always valid on its own.
            valid = tag == event['subject_ref']['tag']
            counts['matching' if valid else 'mismatched'] += 1
            changed = dict(event, subject_ref=subject)
            label = kind + '/' + tag
            yield from paired(label, 'CausalEventRecord', changed, valid)
            data = copy.deepcopy(original)
            data['payload']['events'][i] = changed
            yield asset(label, source, data, valid)
        for key in ('tag', 'schema_ref', 'subject_ref'):
            data = copy.deepcopy(original)
            row = data['payload']['events'][i]
            ref = row['subject_ref']
            if key == 'subject_ref':
                del row[key]
            elif key in ref:
                del ref[key]
            else:
                ref[key] = subjects['OPAQUE_IMPORTED'][key]
            label = kind + ':toggle-' + key
            yield from paired(label, 'CausalEventRecord', row, False)
            yield asset(label, source, data, False)

    for tag, native in [('PHASE_F_CALL', b'\x10'), ('ELIGIBILITY_SNAPSHOT', '10')]:
        yield from paired(tag + ':same-id', 'EventSubjectRef', dict(tag=tag, id=native))
    for tag, bad_id in [('PHASE_I_RECORD', 'acl.cmap.' + '0' * 26),
                        ('CLUSTER_MAPPING', 'acl.pir.' + '0' * 26), ('RECEIPT', b'R' * 31),
                        ('UNKNOWN', 'test')]:
        yield from paired(tag + ':bad-id', 'EventSubjectRef', dict(tag=tag, id=bad_id), False)
    yield from paired('unknown kind', 'CausalEventRecord', dict(events[0], event_kind='UNKNOWN'), False)
    for parents, valid in [([b'z', b'aa'], True), ([b'aa', b'z'], False), ([b'z', b'z'], False)]:
        yield from paired(repr(parents), 'CausalEventRecord', dict(events[0], parent_refs=parents), valid)

    reference = next(r for r in driver['rows_of']('profile-references') if r['id'] == 'baseline-phase-r3')
    snapshot = c.decode(bytes.fromhex(reference['cbor_hex']))['envelope']['bundle']['event_frontier_snapshot']
    yield from paired('phase-r3', 'EventFrontierSnapshot', snapshot)
    for label in ('missing-tag', 'opaque-checkpoint', 'opaque-schema-ref', 'missing-proof-field'):
        data = copy.deepcopy(snapshot)
        binding = data['log_binding']
        if label == 'missing-tag':
            del data['event_records'][0]['subject_ref']['tag']
        elif label == 'opaque-checkpoint':
            binding['finalized_checkpoint'] = b'checkpoint'
        elif label == 'opaque-schema-ref':
            data['event_records'][0]['subject_ref']['schema_ref'] = b'schema'
        else:
            del binding['event_inclusion_proofs'][0]['canonical_bytes']
        yield from paired(label, 'EventFrontierSnapshot', data, False)

    source = assets['valid-manifest']
    original = c.decode(bytes.fromhex(source['cbor_hex']))
    for paths, other in [(['aa', 'b'], c.encode), (['\ue000', '\U00010000'], lambda p: p.encode('utf-16be'))]:
        assert paths == sorted(paths, key=lambda p: p.encode('utf-8'))
        assert paths[::-1] == sorted(paths, key=other)
        for order, valid in [(paths, True), (paths[::-1], False), ([paths[0], paths[0]], False)]:
            data = copy.deepcopy(original)
            manifest = data['payload']['manifest']
            first = manifest['file_digests'][0]
            manifest['file_digests'] = [dict(first, path=p) for p in order]
            # Projection preserves order even for lists which fail CM-5.
            yield from paired(ascii(order), 'ConformanceManifest', manifest)
            yield asset(ascii(order), source, data, valid)


def slot_cases(counts):
    rows = {r['id']: r for r in driver['rows_of']('commitment-bindings')}

    def pair(label, mode, native, valid=True):
        view = projected_example(native)
        raw = c.encode(native).hex()
        counts['slot_pairs' if valid else 'invalid_slot_pairs'] += 1
        expected = (raw, view) if valid else None
        yield label, mode, raw, expected
        yield label, 'view-' + mode, json.dumps(view), expected

    # Fixed positive templates supply all four text forms and the enum form.
    tags = set()
    for method in ('DIRECT_VERIFIED', 'PROOF_VERIFIED', 'REEXEC_BOUNDED'):
        payload = c.decode(bytes.fromhex(rows['method-registration-' + method]['cbor_hex']))['payload']
        template = payload['template']
        spec = payload['profile']['verified_claim_spec']
        yield from pair(method, 'template', template)
        yield from pair(method, 'object-ClaimTemplate', template)
        yield from pair(method, 'object-VerifiedClaimSpec', spec)
        for row in spec['binding_schema']:
            decl = row['decl']
            t = decl['value_type']
            tags.add(t if type(t) is str else 'enum')
            yield from pair(method + '/' + row['slot'], 'object-SlotDecl', decl)
    assert tags == {'OBJECT_REF', 'DIGEST', 'VERSION', 'REF', 'enum'}

    source = rows['valid-registration']
    mode = source['mode'] + ':' + source['lock_pin']
    members = ['SOUND', 'SOUND_AND_COMPLETE']
    for label, value, valid in [
            ('declared', {'enum': members}, True), ('reversed', {'enum': members[::-1]}, True),
            ('bare', 'ENUM', False), ('empty', {'enum': []}, False),
            ('repeat', {'enum': members + members[:1]}, False), ('extra', {'enum': members, 'id': 'e'}, False),
            ('scalar', {'enum': 'SOUND'}, False), ('nontext', {'enum': [False]}, False),
            ('other-key', {'values': members}, False)]:
        data = c.decode(bytes.fromhex(source['cbor_hex']))
        template = data['payload']['template']
        spec = data['payload']['profile']['verified_claim_spec']
        # Change both declarations together. Equality of two malformed declarations is insufficient.
        for slots in [template['slot_decls'], spec['binding_schema']]:
            decl = next(r['decl'] for r in slots if r['slot'] == 'soundness_class')
            decl['value_type'] = copy.deepcopy(value)
        yield from pair(label, 'template', template, valid)
        yield from pair(label, 'object-ClaimTemplate', template, valid)
        yield from pair(label, 'object-VerifiedClaimSpec', spec, valid)
        yield from pair(label, 'object-SlotDecl', decl, valid)
        yield label, mode, c.encode(data).hex(), valid or None
        counts['registration_cases'] += 1
        if label == 'reversed':
            # Replacing just one declaration must be observable at the registration boundary.
            decl['value_type'] = {'enum': members}
            yield 'inconsistent order', mode, c.encode(data).hex(), None
            counts['registration_cases'] += 1

    bad = dict(kind='STATIC', source='PROFILE', value_type={'enum': ['e\u0301']})
    yield 'non-NFC member', 'view-object-SlotDecl', json.dumps(bad), None
    chain = next(r for r in json.loads((driver['DIRECTORY'] / 'vectors.json').read_text())['vectors'] if r['kind'] == 'chain' and r['valid'])
    native = c.decode(bytes.fromhex(chain['cbor_hex']))
    native['template']['slot_decls'][0]['decl']['value_type'] = {'enum': members[::-1]}
    yield from pair('nested declaration', 'chain', native)


def method_cases(counts):
    """Use complete R8 inputs. The earlier method-only fixtures have empty claims."""
    rows = {r['id']: r for r in driver['rows_of']('commitment-bindings') if r['valid']}
    sources = {method: rows['method-registration-' + method] for method in driver['METHODS']}
    envelopes = {m: c.decode(bytes.fromhex(r['cbor_hex'])) for m, r in sources.items()}
    profiles = {m: e['payload']['profile'] for m, e in envelopes.items()}
    bounded = profiles['REEXEC_BOUNDED']
    direct = profiles['DIRECT_VERIFIED']

    def exercise(label, method, profile, representation, registration):
        raw = c.encode(profile).hex()
        view = projected_example(profile)
        # Put the discriminant last in JSON. Selection must not depend on member order.
        view['verification_method'] = view.pop('verification_method')
        expected = (raw, view) if representation else None
        counts['method_view_pairs' if representation else 'invalid_method_pairs'] += 1
        name = method + '/' + label
        yield name, 'object-VerificationProfile', raw, expected
        yield name, 'view-object-VerificationProfile', json.dumps(view), expected
        envelope = copy.deepcopy(envelopes[method])
        envelope['payload']['profile'] = profile
        mode = 'commitments:' + sources[method]['lock_pin']
        counts['registration_accept' if registration else 'registration_reject'] += 1
        if representation and not registration:
            counts['view_only'] += 1
        yield name, mode, c.encode(envelope).hex(), registration or None

    for method, original in profiles.items():
        assert original['verification_method'] == method
        yield from exercise('baseline', method, original, True, True)
        with_decider = copy.deepcopy(original)
        with_decider['result_equivalence'].update(
            relation_kind='DECIDER_PREDICATE', decider_ref='acl.pred.test@1.0.0', decider_resource_bound=b'')
        yield from exercise('empty-decider-bound', method, with_decider, True, True)
        for block, key in [('contract_tuple_constraints', 'resource_bounds'),
                           ('result_equivalence', 'decider_resource_bound')]:
            changed = copy.deepcopy(with_decider)
            changed[block][key] = {}
            yield from exercise('wrong-carrier-' + key, method, changed, False, False)
        for donor, other in profiles.items():
            if donor != method:
                swapped = dict(original, method_parameters=other['method_parameters'])
                counts['parameter_swaps'] += 1
                yield from exercise('params-from-' + donor, method, swapped, False, False)
        for field in original['method_parameters']:
            changed = copy.deepcopy(original)
            del changed['method_parameters'][field]
            counts['required_parameters_removed'] += 1
            yield from exercise('remove-' + field, method, changed, False, False)
        for field, source in [('verified_claim_spec', direct), ('safety_parameters', bounded),
                              ('liveness_parameters', bounded)]:
            changed = original.copy()
            if field in changed:
                del changed[field]
            else:
                changed[field] = source[field]
            yield from exercise('toggle-' + field, method, changed, False, False)
        changed = copy.deepcopy(original)
        if method == 'REEXEC_BOUNDED':
            del changed['failure_mapping']['max_invalid_samples']
        else:
            changed['failure_mapping']['max_invalid_samples'] = 1
        yield from exercise('toggle-max-invalid', method, changed, False, False)
        changed = copy.deepcopy(original)
        value = changed['failure_mapping']['entries'][0]['value']
        old, new = ('evidence_class', 'outcome') if method == 'REEXEC_BOUNDED' else ('outcome', 'evidence_class')
        value[new] = value.pop(old)
        yield from exercise('wrong-result-field', method, changed, False, False)

        # These values have valid encodings. Each violates a different existing registration rule.
        changed = copy.deepcopy(original)
        if method == 'DIRECT_VERIFIED':
            changed['method_parameters']['verifier_replication_min'] = 0
        elif method == 'PROOF_VERIFIED':
            changed['failure_mapping']['entries'][0]['value']['outcome'] = 'ACCEPT'
        elif method == 'REEXEC_BOUNDED':
            changed['method_parameters']['mixture_weights'][0]['m'] = 0
        else:
            changed['decision_mapping']['rules'] = []
        yield from exercise('registration-only-rejection', method, changed, True, False)

    for label, weights in [('duplicate', [3, 3]), ('descending', [4, 3])]:
        changed = copy.deepcopy(bounded)
        changed['method_parameters']['mixture_weights'] = [dict(m=m, weight=[1, 2]) for m in weights]
        yield from exercise(label, 'REEXEC_BOUNDED', changed, False, False)

    literal = b'(InputRefs,Output,Certificate?)->{ACCEPT,REJECT,UNDECIDED}'
    assert direct['method_parameters']['predicate_signature'] == literal
    for label, signature in [('opaque', b'different opaque test signature'), ('wrong-carrier', {}),
                             ('text', literal.decode('ascii')), ('truncated', literal[:-1]),
                             ('whitespace', literal + b' '), ('case', literal.lower()),
                             ('empty', b''), ('invalid-utf8', bytes([255]))]:
        changed = copy.deepcopy(direct)
        changed['method_parameters']['predicate_signature'] = signature
        yield from exercise(label, 'DIRECT_VERIFIED', changed, False, False)
        yield label, 'profile-l2', c.encode(changed).hex(), None

    # This historical method-only experiment still checks the bstr carrier.
    row = next(r for r in driver['rows_of']('method-matrix') if r['id'] == 'signature-semantics-not-established')
    yield row['id'], 'method-matrix:' + row['lock_pin'], row['cbor_hex'], True


def requests(counts):
    yield from method_cases(counts)
    yield from slot_cases(counts)
    yield from event_and_path_cases(counts)
    native, view = same_spelling()
    raw = c.encode(native).hex()
    yield 'same-spelling', 'object-VerificationProfile', raw, (raw, view)
    yield 'same-spelling', 'view-object-VerificationProfile', json.dumps(view), (raw, view)
    for label, kind, data, view in pairs(counts):
        mode = 'object-' + kind
        if data is None:
            counts['invalid_views'] += 1
            yield label, 'view-' + mode, json.dumps(view), None
        else:
            raw = c.encode(data).hex()
            counts['paired_objects'] += 1
            yield label, mode, raw, (raw, view)
            yield label, 'view-' + mode, json.dumps(view), (raw, view)


def check(binary=None):
    counts = Counter()
    cases = list(requests(counts))
    rust = driver['run_rust'](binary, [(mode, data) for _, mode, data, _ in cases]) if binary else None
    for i, (label, mode, data, expected) in enumerate(cases):
        try:
            py = driver['python_result'](mode, data)
        except c.CodecError as error:
            assert type(error) is c.CodecError and expected is None, (label, mode, error)
            py = {'error': str(error)}
        answers = [('python', py)]
        if rust is not None:
            answers.append(('rust', rust[i]))
        for language, answer in answers:
            context = label, mode, language
            if expected is True:
                assert not driver['rejected'](answer), (context, answer)
                if mode.startswith('commitments:'):
                    assert answer['operation'] == 'registration', context
                    assert answer['full_schema_valid'] is False and answer['production_admission'] is False, context
            elif expected is None:
                assert driver['rejected'](answer), context
                assert answer['error'] not in ('missing Schema View type', 'unknown kind',
                                               'object has no frozen Schema View', 'wire form not frozen',
                                               'unsupported Schema View version'), context
            else:
                assert not driver['rejected'](answer), (context, answer)
                assert answer['cbor_hex'] == expected[0], context
                assert driver['same_view'](answer['schema_view'], expected[1]), context
    assert counts['objects'] == len(o.B1_OBJECTS)
    assert {mode[7:] for _, mode, _, _ in cases if mode.startswith('object-')} == set(o.OBJECTS)
    counts['requests'] = len(cases)
    result = dict(counts)
    result['predicate_signature_semantics'] = 'NOT_VERIFIED'
    return result


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'codec'
        subprocess.run(['rustc', '--edition=2021', '-D', 'warnings', '-C', 'overflow-checks=yes', '-O',
                        str(ROOT / 'tools/verification_profile/rust/main.rs'), '-o', str(binary)], check=True)
        print(json.dumps(check(binary), sort_keys=True))
