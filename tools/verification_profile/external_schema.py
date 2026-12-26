# SPDX-License-Identifier: Apache-2.0
"""Caller-supplied import rules. This checks structure, never authority or object identity."""
from tools.verification_profile import codec as c, commitments, object_codec as o, registration

INNER_TYPES = frozenset({
    'bool', 'uint', 'int', 'text', 'bytes', 'digest', 'instant',
    'semver', 'time-range', 'version-range', 'rational', 'text-set',
})


def declared_imports(value, schema, path):
    """Report imports actually present in the selected Profile blocks."""
    if isinstance(schema, str):
        if schema in o.TYPES:
            yield from declared_imports(value, o.TYPES[schema], path)
        elif schema == 'external-object':
            yield path, (None, value)
    elif 'import_' in schema:
        yield path, (schema['import_'], value)
    elif 'fields' in schema:
        fields = schema['fields'] | schema['optional']
        for key, child in value.items():
            yield from declared_imports(child, fields[key], (path + '.' if path else '') + key)
    elif 'array' in schema or 'set' in schema:
        for i, item in enumerate(value):
            yield from declared_imports(item, schema.get('array', schema.get('set')), f'{path}[{i}]')


def proof_slot_types(profile):
    if profile['verification_method'] != 'PROOF_VERIFIED':
        return {}
    fields = commitments.TYPES['ProofParamsR5']['fields']
    aliases = {slot: fields[field]['import_'] for field, slot in commitments.PROOF_STATIC_SLOTS.items()}
    return {f'verified_claim_spec.static_bindings[{i}].value': aliases[row['slot']]
            for i, row in enumerate(profile['verified_claim_spec']['static_bindings']) if row['slot'] in aliases}


class ExternalSchemas:
    """A local rule table keyed by exact Schema ID and SemVer, separate from the lock."""

    def __init__(self, source):
        rows = c.parse_view_json(source)
        c.need(type(rows) is list, 'external schema rules must be an array')
        self._index = {}
        for row in rows:
            c.fields(row, ('alias', 'id', 'version', 'representation'), ('embedded_cbor',))
            alias, rep = c.text(row['alias']), c.text(row['representation'])
            c.need(alias and rep, 'empty rule')
            if 'embedded_cbor' in row:
                c.need(rep == 'OPAQUE_BSTR' and c.text(row['embedded_cbor']), 'embedded CBOR declaration')
            identifier = registration.identifier(row['id'], 'SCHEMA')
            version = c.project(row['version'], 'semver', True)
            key = identifier, tuple(version)
            c.need(key not in self._index, 'duplicate external rule')
            self._index[key] = row

    def inspect(self, imports, alias, value):
        """Use an already validated import context. Keep the original carrier on inner failure."""
        imports.check(alias, value)
        doc = imports.resolve(alias)
        rule = self._index.get((doc['id'], tuple(doc['version'])))
        result = dict(carrier_cbor_hex=c.encode(value).hex(), inner='NOT_CHECKED')
        if rule is None:
            return dict(result, rule='MISSING_RULE')
        if rule['alias'] != alias or rule['representation'] != doc['representation']:
            return dict(result, rule='CONFLICT')
        result['rule'] = 'MATCH'
        if 'embedded_cbor' not in rule:
            return dict(result, inner='NOT_DECLARED')
        kind = result['embedded_cbor'] = rule['embedded_cbor']
        if kind not in INNER_TYPES:
            return dict(result, inner='UNSUPPORTED')
        try:
            view = c.inspect(kind, value)['schema_view']
            c.need(c.from_view(kind, view) == value, 'inner round trip')
        except RecursionError:
            return dict(result, inner='UNSUPPORTED')
        except c.CodecError:
            return dict(result, inner='INVALID')
        return dict(result, inner='PASS', inner_view=view)

    def inspect_profile(self, profile, imports):
        """Resolve imports of a structurally checked Profile using its validated import context."""
        declarations = declared_imports(profile, o.profile_view_schema(profile, False), '')
        rows = {}
        slot_types = proof_slot_types(profile)
        for path, (alias, value) in declarations:
            try:
                if alias is None:
                    # The wrapper declares the payload's schema explicitly.
                    wrapped = value
                    value = commitments.external_value(wrapped, imports)
                    alias = imports.documents[c.encode(c.reference_identity(wrapped['schema_ref']))]['alias']
                    if path in slot_types:
                        expected = slot_types[path]
                        if commitments.proof_wrapper(wrapped, expected, imports) == 'WRONG_SCHEMA':
                            rows[path] = dict(alias=alias, expected_alias=expected, rule='CONFLICT', inner='NOT_CHECKED')
                            continue
                        # A TEST wrapper is a carrier, not the type of the Proof field.
                        alias = expected
                if alias not in imports.refs:
                    rows[path] = dict(alias=alias, rule='MISSING_ALIAS', inner='NOT_CHECKED')
                    continue
                doc = imports.resolve(alias)
                rows[path] = dict(self.inspect(imports, alias, value), alias=alias,
                                  schema_id=doc['id'], version=doc['version'], representation=doc['representation'])
            except c.CodecError as error:
                rows[path] = dict(alias=alias, rule='INVALID_CARRIER', inner='NOT_CHECKED', error=str(error))
        if any(row['rule'] in ('CONFLICT', 'INVALID_CARRIER') or row['inner'] == 'INVALID' for row in rows.values()):
            status = 'REJECT'
        elif not rows or any(row['rule'] != 'MATCH' or row['inner'] == 'UNSUPPORTED' for row in rows.values()):
            status = 'INCOMPLETE'
        else:
            status = 'DECLARED_CHECKS_PASSED'
        return dict(status=status, fields=rows)
