# SPDX-License-Identifier: Apache-2.0
"""Finite Profile v2 object comparisons. No fetch, execution or inference of authority."""
from collections import defaultdict
import re

from tools.verification_profile import codec as c, object_codec as o, profile as p, registration

ASSUMPTION = re.compile(r'assumption_references\[([0-9]+)\]\.')
REFERENCES = {key for key, check in o.TABLE['profile_v2_import_checks'].items() if check == 'NONEMPTY_BYTES'}


def reference_key(ref):
    """External JSON uses the Schema View spelling. Object bytes are never interpreted as an ID."""
    c.fields(ref, ('alias', 'id', 'version', 'ref_hex'), ('evidence_version', 'issuer'))
    alias = c.text(ref['alias'])
    c.need(alias in REFERENCES, 'expected a Profile reference alias')
    identifier = registration.identifier(ref['id'], 'SCHEMA')
    c.need(registration.FIXED_IMPORTS.get(alias, identifier) == identifier, 'fixed reference schema ID')
    version = tuple(c.project(ref['version'], 'semver', True))
    raw = c.project(ref['ref_hex'], 'bytes', True)
    o.profile_import_check(alias, raw)
    key = alias, identifier, version, raw
    if alias == 'EvidenceRef':
        c.need('evidence_version' in ref and type(ref.get('issuer')) is dict and
               ref['issuer'].get('alias') == 'EvidenceIssuerRef', 'evidence needs version and typed issuer')
        return key + (tuple(c.project(ref['evidence_version'], 'semver', True)), reference_key(ref['issuer']))
    c.need('evidence_version' not in ref and 'issuer' not in ref, 'unexpected evidence qualifiers')
    return key


def resolved_key(row, raw):
    return row['alias'], row['schema_id'], tuple(row['version']), raw


def usable(row):
    return row.get('rule') == 'MATCH' and row.get('inner') in ('PASS', 'NOT_DECLARED')


def outcome(reason, status='INCOMPLETE', **details):
    return dict(status=status, reason=reason, **details)


class ObjectEvidence:
    """Pre-index caller inputs separately. Conflicting rows never acquire priority by order."""

    def __init__(self, expected='[]', observed='[]', files=None):
        expected, observed = c.parse_view_json(expected), c.parse_view_json(observed)
        c.need(type(expected) is list and type(observed) is list, 'object evidence must be arrays')
        self.expected = defaultdict(lambda: defaultdict(list))
        self.observed = defaultdict(list)
        for row in expected:
            c.fields(row, ('profile_id', 'profile_version', 'verification_method', 'path', 'reference'),
                     ('assumption_id', 'content_hex'))
            method = c.text(row['verification_method'])
            c.need(method in p.METHODS, 'unknown binding method')
            scope = (registration.identifier(row['profile_id'], 'PROFILE'),
                     tuple(c.project(row['profile_version'], 'semver', True)), method)
            path = c.text(row['path'])
            c.need(bool(path), 'empty binding path')
            if ASSUMPTION.match(path):
                registration.identifier(row.get('assumption_id'), 'ASSUMPTION')
            else:
                c.need('assumption_id' not in row, 'unexpected assumption selector')
            content = c.project(row['content_hex'], 'bytes', True) if 'content_hex' in row else None
            self.expected[scope][path].append((reference_key(row['reference']), row.get('assumption_id'), content))
        for index, row in enumerate(observed):
            c.fields(row, ('reference',), ('file_key', 'content_hex'))
            c.need(('file_key' in row) != ('content_hex' in row), 'supply exactly one object content source')
            if 'file_key' in row:
                # A manifest can name a supplied buffer, never a path on the host.
                name = c.text(row['file_key'])
                c.need(bool(name), 'empty file key')
                content = (files or {}).get(name)
                c.need(content is None or type(content) is bytes, 'expected object file bytes')
            else:
                content = c.project(row['content_hex'], 'bytes', True)
            self.observed[reference_key(row['reference'])].append((index, content))

    def expected_binding(self, profile, path):
        """Return the independent expectation only. Presence of an object is a separate check."""
        scope = profile['profile_id'], tuple(profile['profile_version']), profile['verification_method']
        entries = self.expected.get(scope, {}).get(path, [])
        keys = {(key, owner) for key, owner, _ in entries}
        if len(keys) != 1:
            return None
        key, owner = keys.pop()
        match = ASSUMPTION.match(path)
        if match:
            source = profile['assumption_references']
            index = match[1]
            if len(index) > len(str(len(source))) or int(index) >= len(source) or source[int(index)]['assumption_id'] != owner:
                return None
        contents = {content for _, _, content in entries if content is not None}
        return key, contents.pop() if len(contents) == 1 else None

    def inspect_profile(self, profile, declarations, resolution, parameters, lookup_aliases):
        scope = profile['profile_id'], tuple(profile['profile_version']), profile['verification_method']
        bindings = self.expected.get(scope, {})
        fields = resolution.get('fields', {})
        # A Proof static value is a copy of the method field, never an independent locator.
        paths = {path for path, (alias, _) in declarations.items()
                 if alias in lookup_aliases}
        paths.update(bindings)
        expected_contents = defaultdict(set)
        for entries in bindings.values():
            for key, _, content in entries:
                if content is not None:
                    expected_contents[key].add(content)
        rows = {path: self._field(path, profile, declarations, fields, parameters.get(path, {}),
                                  bindings.get(path, []), expected_contents) for path in sorted(paths)}
        states = {row['status'] for row in rows.values()}
        status = ('REJECT' if 'REJECT' in states else 'INCOMPLETE' if 'INCOMPLETE' in states else
                  'EXACT_MATCH' if states else 'NO_TARGETS')
        return dict(status=status, fields=rows, source_authentication='NOT_VERIFIED', authorization='NOT_VERIFIED')

    def _field(self, path, profile, declarations, fields, info, entries, expected_contents):
        if len({(ref, owner) for ref, owner, _ in entries}) > 1:
            return outcome('EXPECTED_BINDINGS_CONFLICT', 'REJECT')
        if path not in declarations:
            return outcome('FIELD_UNAVAILABLE')
        alias, raw = declarations[path]
        row = fields.get(path, {})
        if alias not in REFERENCES or any(key[0] != alias for key, _, _ in entries):
            return outcome('FIELD_TYPE_CONFLICT', 'REJECT')
        if row.get('rule') in ('INVALID_CARRIER', 'CONFLICT') or row.get('inner') == 'INVALID':
            return outcome('INVALID_REFERENCE', 'REJECT')
        if 'schema_id' not in row:
            return outcome('MISSING_OR_UNSUPPORTED_SCHEMA')
        key = resolved_key(row, raw)
        assumption = None
        issuer = None
        match = ASSUMPTION.match(path)
        if match:
            source = profile['assumption_references'][int(match[1])]
            assumption = source['assumption_id']
            if alias == 'EvidenceRef':
                issuer = fields.get(path.rsplit('.', 1)[0] + '.evidence_issuer_ref', {})
                if issuer.get('rule') in ('INVALID_CARRIER', 'CONFLICT') or issuer.get('inner') == 'INVALID':
                    return outcome('INVALID_ISSUER_REFERENCE', 'REJECT')
                if 'schema_id' not in issuer:
                    return outcome('ISSUER_SCHEMA_UNAVAILABLE')
                key += (tuple(source['evidence_version']), resolved_key(issuer, source['evidence_issuer_ref']))
        if 'slot' in info and (info.get('static_value') != 'MATCH' or
                               info.get('static_schema') not in ('TEST_NATIVE', 'FIELD_SCHEMA')):
            return outcome('STATIC_BINDING_CONFLICT', 'REJECT')
        # A supplied binding can contradict the declaration even if no lookup is possible.
        mismatch = any(ref != key or owner != assumption for ref, owner, _ in entries)
        if not usable(row) or (issuer is not None and not usable(issuer)) or 'object_lookup' not in row:
            if mismatch:
                return outcome('UNEXPECTED_REFERENCE', 'REJECT')
            if not usable(row):
                return outcome('MISSING_OR_UNSUPPORTED_SCHEMA')
            if issuer is not None and not usable(issuer):
                return outcome('ISSUER_SCHEMA_UNAVAILABLE')
            return outcome('LOOKUP_NOT_DECLARED')
        return self.compare(key, row['object_lookup'], entries, mismatch, expected_contents.get(key, set()))

    def compare(self, key, mode, entries, mismatch, expected_contents):
        supplied = [(i, data) for i, data in self.observed.get(key, ()) if data is not None]
        contents = {data for _, data in supplied}
        info = dict(observed_rows=[i for i, _ in supplied],
                    binding='MISMATCH' if mismatch else 'MATCH' if entries else 'NOT_VERIFIED',
                    content='NOT_VERIFIED')
        if mismatch:
            return outcome('UNEXPECTED_REFERENCE', 'REJECT', **info)
        if len(contents) > 1:
            return outcome('OBSERVATIONS_CONFLICT', 'REJECT', **info)
        if mode == 'EXACT_BYTES' and len(expected_contents) > 1:
            return outcome('EXPECTED_CONTENTS_CONFLICT', 'REJECT', **info)
        if not contents:
            return outcome('NOT_SUPPLIED', **info)
        if not entries:
            return outcome('NO_EXPECTED_BINDING', **info)
        if mode != 'EXACT_BYTES':
            return outcome('COMPARISON_NOT_DECLARED', **info)
        if not any(content is not None for _, _, content in entries):
            return outcome('NO_EXPECTED_CONTENT', **info)
        if contents != expected_contents:
            info['content'] = 'MISMATCH'
            return outcome('CONTENT_MISMATCH', 'REJECT', **info)
        info['content'] = 'MATCH'
        return outcome('FULL_BYTES_EQUAL', 'EXACT_MATCH', **info)
