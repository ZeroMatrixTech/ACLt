# SPDX-License-Identifier: Apache-2.0
"""Type-directed L2 container checks and Schema View for objects with a frozen shape.

The wire keys follow the identity rule of section 17.5B. Field types come from the
declared catalogs, so the inverse projection never guesses a type from a JSON
string. A type whose wire form is not frozen fails closed. This covers a declared
support domain; it is not a proof of the general round trip (TG-8, #213).
"""
import json
from pathlib import Path

from tools.verification_profile import codec as c, profile as p, registration as r

RUST = Path(__file__).parent/'rust'
TABLE = json.loads((RUST/'object_types.json').read_text())
B1_OBJECTS = TABLE['objects']
OBJECTS = B1_OBJECTS | TABLE['additional_views']
PAIR_ARRAYS = TABLE['pair_arrays']
TYPES = {}
for _source in [*(json.loads((RUST/(_name+'_types.json')).read_text()) for _name in
                  ('audit', 'creation', 'selection', 'method', 'binding', 'runtime')), TABLE['types']]:
    if TYPES.keys() & _source.keys():
        raise c.CodecError('duplicate object type name')
    TYPES |= _source
STRUCTURED_IMPORT = 'ExternalVersionedObjectRef'
VIEW_KINDS = {'wire-time-range': 'time-range'}
EXTERNAL_OBJECT = {'fields': {'schema_ref': {'import_': STRUCTURED_IMPORT},
                              'canonical_bytes': 'bytes', 'object_digest': 'digest'}, 'optional': {}}


def strictly_ascending(codes, message):
    c.need(all(a < b for a, b in zip(codes, codes[1:])), message)


def check_pairs(owner, field, rows):
    """Order and uniqueness of the pair arrays whose key rule the specification states."""
    names = PAIR_ARRAYS.get(f'{owner}.{field}')
    if names is None:
        return
    c.need(type(rows) is list and all(type(row) is dict and set(names) <= set(row) for row in rows),
           'SV-42: pair-array rows')
    strictly_ascending([c.encode([row[name] for name in names]) for row in rows],
                       'SV-42: pair-array order or duplicate')


def profile_import_check(alias, value):
    """Minimum v2 requirements, independent of the selected external definition."""
    check = TABLE['profile_v2_import_checks'].get(alias)
    if check == 'NONEMPTY_BYTES':
        c.need(type(value) is bytes and len(value) > 0, 'empty or invalid Profile v2 import: ' + alias)


def canonical(value, schema, owner=''):
    """Check declared containers and scalar ranges of the fields that are present.

    Required, unknown and enum/identifier membership belong to L1a. Imported
    payloads need their schema lock and stay with the entry that has one.
    """
    if isinstance(schema, str):
        if schema in TYPES:
            canonical(value, TYPES[schema], schema)
        elif schema == 'slot-value-type':
            c.slot_value_type(value)
        elif schema not in ('native', 'external-object'):
            c.project(value, c.SCHEMAS[VIEW_KINDS.get(schema, schema)])
    elif 'fields' in schema:
        c.need(type(value) is dict, 'SV-42: declared map')
        for key, child in (schema['fields'] | schema['optional']).items():
            if key in value:
                canonical(value[key], child)
                check_pairs(owner, key, value[key])
    elif 'enum' in schema or 'identifier' in schema:
        c.text(value)
    elif 'import_' in schema:
        profile_import_check(schema['import_'], value)
    else:
        c.need(type(value) is list, 'SV-42: declared array')
        for item in value:
            canonical(item, schema.get('array', schema.get('set')))
        if 'set' in schema:
            strictly_ascending([c.encode(item) for item in value], 'SV-42: set order or duplicate')


def check_profile_containers(profile):
    """L2 container and integer checks of a Profile v2; v1 stays a read-only legacy form."""
    if profile['schema_version'] == 2:
        canonical(profile, 'ProfileL2')


def check_profile(profile):
    check_profile_containers(profile)
    p.check_direct_signature(profile)


def inspect_profile(raw):
    """Raw Profile entry: identity projection plus the L2 container checks."""
    result = p.inspect('profile-digest', raw)
    value = c.decode(raw)
    check_profile_containers(value)
    # This L2 entry also accepts historical partial profiles without method fields.
    if type(value['method_parameters']) is dict and 'predicate_signature' in value['method_parameters']:
        p.check_direct_signature(value)
    return result


def profile_view_schema(value, reverse):
    """Select a closed test representation before traversing any Profile field."""
    c.need(type(value) is dict, 'Profile map')
    method = c.text(value.get('verification_method'))
    c.need(method in p.PARAM_TYPES, 'unknown verification method')
    base = TYPES['ReferencesProfile']
    if method == 'REEXEC_AUDIT_ONLY':
        return base
    version = c.project(value.get('schema_version'), 'uint', reverse) if reverse else c.uint(value.get('schema_version'))
    if version != 2:
        raise c.UnsupportedSchemaView('unsupported Schema View version')
    fields = dict(base['fields'], verification_method='text', method_parameters=p.PARAM_TYPES[method],
                  verified_claim_spec='ClaimSpecR8')
    if method == 'REEXEC_BOUNDED':
        fields.update(safety_parameters='SafetyR5', liveness_parameters='LivenessR5',
                      failure_mapping='BoundedFailureMapping')
    return {'fields': fields, 'optional': base['optional']}


def project(value, schema, reverse=False, owner=''):
    if isinstance(schema, str):
        if schema == 'slot-value-type':
            return c.slot_value_type(value)
        if schema == 'template':
            result = c.project(value, c.TEMPLATE, reverse)
            c.template(result if reverse else value, verify=False)
            return result
        if schema == 'Subject':
            c.need(type(value) is dict, 'event subject map')
            tag = c.text(value.get('tag'))
            c.need(tag in TABLE['subject_ids'], 'unknown subject tag')
            fields = {'tag': 'text', 'id': TABLE['subject_ids'][tag]}
            if tag == 'OPAQUE_IMPORTED':
                fields['schema_ref'] = {'import_': STRUCTURED_IMPORT}
            return project(value, {'fields': fields, 'optional': {}}, reverse)
        if schema in TYPES:
            declared = profile_view_schema(value, reverse) if schema == 'ReferencesProfile' else TYPES[schema]
            result = project(value, declared, reverse, schema)
            if schema == 'ReferencesProfile':
                check_profile(result if reverse else value)
            if schema == 'Event':
                c.need(r.SUBJECTS.get(result['event_kind']) == result['subject_ref']['tag'],
                       'SV-120: event kind/subject tag')
            return result
        if schema == 'external-object':
            return project(value, EXTERNAL_OBJECT, reverse)
        if schema == 'native':
            raise c.UnsupportedSchemaView('wire form not frozen')
        scalar = c.resolve_type(VIEW_KINDS.get(schema, schema), c.SCHEMAS, 'unknown kind')
        return c.project(value, scalar, reverse)
    if 'fields' in schema:
        c.fields(value, schema['fields'], schema['optional'])
        children = schema['fields'] | schema['optional']
        result = {key: project(item, children[key], reverse) for key, item in value.items()}
        for key, item in (result if reverse else value).items():
            check_pairs(owner, key, item)
        return result
    if 'enum' in schema:
        c.need(c.text(value) in schema['enum'], 'unknown enum')
        return value
    if 'identifier' in schema:
        return r.identifier(value, schema['identifier'])
    if 'import_' in schema:
        # Same representations as references.Imports: one structured alias, all others opaque.
        return c.project(value, c.REF if schema['import_'] == STRUCTURED_IMPORT else 'bytes', reverse)
    c.need(type(value) is list, 'array')
    result = [project(item, schema.get('array', schema.get('set')), reverse) for item in value]
    if 'set' in schema:
        strictly_ascending([c.encode(item) for item in (result if reverse else value)], 'set order or duplicate')
    return result


def object_type(kind):
    return c.resolve_type(kind, OBJECTS, 'object has no frozen Schema View')


def inspect(kind, raw):
    name = object_type(kind)
    value = c.decode(raw)
    return dict(cbor_hex=c.encode(value).hex(), schema_view=project(value, name),
                sha_consistency_policy=c.SHA_CONSISTENCY_STATUS)


def from_view(kind, view):
    return c.encode(project(view, object_type(kind), True))


def from_view_json(kind, source):
    object_type(kind)
    return from_view(kind, c.parse_view_json(source))
