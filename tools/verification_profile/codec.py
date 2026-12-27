# SPDX-License-Identifier: Apache-2.0
"""Candidate ClaimTemplate/claim encoding slice; no production admission API.

Text keys are frozen by schemas/verification-profile/claim-codec-slice.json.
Raw CBOR is authoritative. The schema view is typed, never inferred from strings.
"""
import hashlib
import json
import math
import re
import unicodedata
from tools.check_policy import SHA_CONSISTENCY_STATUS, digest_consistency
ENCODING = 'acl.enc.p0-1@1'
TEMPLATE_TAG = 'ACLt/P0-1/ClaimTemplate/1'
CLAIM_TAG = 'ACLt/P0-1/RenderedClaim/1'
IMPORT_ID = 'acl.schema.claim-test-bytes@1'
IMPORT_SOURCE = b'ACLt local test import v1: payload is canonical CBOR bstr; object_digest is SHA256 of canonical_bytes.'
IMPORT_DIGEST = hashlib.sha256(IMPORT_SOURCE).digest()

class CodecError(ValueError):
    pass

class MissingTypeEvidence(CodecError):
    """No unique type was supplied to the typed projection."""


class UnsupportedSchemaView(CodecError):
    """The requested type or variant has no projection in this implementation."""


def resolve_type(kind, table, unsupported):
    if kind is None or kind == '':
        raise MissingTypeEvidence('missing Schema View type')
    if not isinstance(kind, str):
        raise CodecError('expected type name')
    if kind not in table:
        raise UnsupportedSchemaView(unsupported)
    return table[kind]


def need(ok, message='invalid slice value'):
    if not ok:
        raise CodecError(message)

def text(value):
    need(unicodedata.unidata_version == '16.0.0', 'Unicode 16.0.0 required')
    need(isinstance(value, str), 'expected text')
    try:
        value.encode('utf-8')
    except UnicodeError as exc:
        raise CodecError('invalid Unicode') from exc
    need(unicodedata.normalize('NFC', value) == value, 'non-NFC text')
    return value

def head(major, n):
    need(type(n) is int and 0 <= n <= 2 ** 64 - 1, 'uint64 overflow')
    for limit, ai, width in [(24, 0, 0), (256, 24, 1), (65536, 25, 2), (2 ** 32, 26, 4), (2 ** 64, 27, 8)]:
        if n < limit:
            return bytes([major << 5 | (n if width == 0 else ai)]) + (n.to_bytes(width, 'big') if width else b'')
    raise CodecError('integer overflow')

def encode(value, depth=0):
    if type(value) is bool:
        return b'\xf5' if value else b'\xf4'
    if type(value) is int:
        need(value >= -2 ** 63, 'int64 underflow')
        return head(0, value) if value >= 0 else head(1, -1 - value)
    if isinstance(value, bytes):
        result = head(2, len(value)) + value
    elif isinstance(value, str):
        raw = text(value).encode()
        result = head(3, len(raw)) + raw
    elif isinstance(value, list):
        result = head(4, len(value)) + b''.join((encode(v, depth + 1) for v in value))
    elif isinstance(value, dict):
        pairs = sorted(((encode(k, depth + 1), encode(v, depth + 1)) for k, v in value.items()))
        need(all((type(k) in (int, str) for k in value)), 'unsupported map key')
        result = head(5, len(pairs)) + b''.join((k + v for k, v in pairs))
    else:
        raise CodecError('unsupported type')
    return result

class Reader:

    def __init__(self, raw):
        need(isinstance(raw, bytes), 'expected bytes')
        self.raw = raw
        self.pos = 0

    def take(self, n, *, view=False):
        need(n <= len(self.raw) - self.pos, 'truncated CBOR')
        source = memoryview(self.raw) if view else self.raw
        out = source[self.pos:self.pos + n]
        self.pos += n
        return out

    def read(self, depth=0, *, view_key=None, view=False):
        initial = self.take(1)[0]
        major = initial >> 5
        ai = initial & 31
        if major == 7:
            need(ai in (20, 21), 'forbidden simple/float')
            return ai == 21
        need(major <= 5, 'tag forbidden')
        need(ai <= 27, 'indefinite/reserved')
        if ai < 24:
            n = ai
        else:
            width = 1 << ai - 24
            n = int.from_bytes(self.take(width), 'big')
            need(n >= {1: 24, 2: 256, 4: 65536, 8: 2 ** 32}[width], 'non-shortest argument')
        if major == 0:
            return n
        if major == 1:
            need(n < 2 ** 63, 'int64 underflow')
            return -1 - n
        if major == 2:
            return self.take(n, view=view)
        if major == 3:
            raw = self.take(n)
            try:
                return text(raw.decode('utf-8'))
            except UnicodeError as exc:
                raise CodecError('invalid UTF-8') from exc
        if major == 4:
            return [self.read(depth + 1) for _ in range(n)]
        pairs = {}
        last = None
        for _ in range(n):
            start = self.pos
            key = self.read(depth + 1)
            wire = self.raw[start:self.pos]
            need(type(key) in (str, int), 'unsupported map key')
            need(last is None or last < wire, 'map order/duplicate')
            last = wire
            need(key not in pairs, 'duplicate key')
            # Select at most one top-level byte string. Nested maps and
            # arrays retain their ordinary Python types.
            pairs[key] = self.read(depth + 1, view=(key == view_key))
        return pairs

def _decode(raw, view_key=None):
    reader = Reader(raw)
    value = reader.read(view_key=view_key)
    need(reader.pos == len(raw), 'trailing bytes')
    return value

def decode(raw):
    return _decode(raw)

def _emit_decoded(value, emit):
    """Emit canonical fragments of a Reader result in the validated wire order."""
    if type(value) in (bytes, memoryview):
        emit(head(2, len(value)))
        emit(value)
    elif type(value) is str:
        data = text(value).encode('utf-8')
        emit(head(3, len(data)))
        emit(data)
    elif type(value) is list:
        emit(head(4, len(value)))
        for item in value:
            _emit_decoded(item, emit)
    elif type(value) is dict:
        emit(head(5, len(value)))
        previous = None
        for key, item in value.items():
            need(type(key) in (str, int), 'unsupported map key')
            wire = encode(key)
            need(previous is None or previous < wire, 'map order/duplicate')
            emit(wire)
            previous = wire
            _emit_decoded(item, emit)
    else:
        emit(encode(value))

def decode_checked(raw, *, view_key=None):
    """Decode and compare canonical CBOR without joining the encoded fragments.

    A selected top-level bstr can share the immutable input as a read-only
    memoryview. Retaining the view keeps the entire input alive.
    """
    need(view_key is None or type(view_key) in (int, str), 'unsupported map key')
    value = _decode(raw, view_key)
    pos = 0

    def compare(fragment):
        nonlocal pos
        need(bytes.startswith(raw, fragment, pos), 'canonical encoding mismatch')
        pos += len(fragment)

    _emit_decoded(value, compare)
    need(pos == len(raw), 'canonical encoding length')
    return value

def fields(value, required, optional=()):
    need(type(value) is dict and set(required) <= set(value) <= set(required) | set(optional), 'unknown/missing field')

def uint(n):
    need(type(n) is int and 0 <= n < 2 ** 64, 'uint64')
    return n

def digest_bytes(v):
    need(type(v) is bytes and len(v) == 32, 'digest length')
    return v

def digest_record_hex(value):
    return None if value is None else digest_bytes(value).hex()

def semver(v):
    need(type(v) is list and len(v) == 3, 'SemVer')
    return [uint(n) for n in v]

def template_id(v):
    need(re.fullmatch('acl\\.ct\\.[a-z][a-z0-9-]{0,62}', text(v)) is not None, 'ClaimTemplateID')
    return v

def reference_identity(value):
    """Business reference fields retained after SHA binding retirement."""
    need(type(value) is dict, 'reference object')
    return {key: item for key, item in value.items() if key not in ('digest', 'profile_digest')}

def ref(v):
    fields(v, ['id', 'version', 'digest'])
    template_id(v['id'])
    semver(v['version'])
    digest_bytes(v['digest'])

def ordered(rows, key):
    keys = [encode(r[key]) for r in rows]
    need(all((a < b for a, b in zip(keys, keys[1:]))), 'pair-array order/duplicate')

def slot_value_type(value):
    # §5.1. Text enum members are data. Preserve their order in both directions.
    if type(value) is str:
        need(value in ('OBJECT_REF', 'DIGEST', 'VERSION', 'REF'), 'unknown slot type')
        return value
    need(type(value) is dict, 'expected slot type name or enum declaration')
    fields(value, ['enum'])
    members = value['enum']
    need(type(members) is list and members, 'nonempty slot enum array')
    checked = [text(member) for member in members]
    need(len(set(checked)) == len(checked), 'duplicate slot enum member')
    return {'enum': checked}


def template(v, verify=True):
    fields(v, ['header', 'normative_text', 'slot_decls', 'translations'])
    h = v['header']
    fields(h, ['schema_version', 'encoding_profile_id', 'id', 'version', 'digest'])
    need(type(h['schema_version']) is int and h['schema_version'] == 1, 'schema version')
    need(h['encoding_profile_id'] == ENCODING, 'encoding version')
    template_id(h['id'])
    semver(h['version'])
    digest_bytes(h['digest'])
    text(v['normative_text'])
    need(type(v['slot_decls']) is list and type(v['translations']) is list, 'arrays required')
    for row in v['slot_decls']:
        fields(row, ['slot', 'decl'])
        text(row['slot'])
        need(bool(row['slot']), 'empty slot')
        d = row['decl']
        fields(d, ['kind', 'value_type', 'source'])
        need(d['kind'] in ('STATIC', 'RUNTIME'), 'slot kind')
        slot_value_type(d['value_type'])
        need(d['source'] in (('PROFILE',) if d['kind'] == 'STATIC' else ('RECEIPT', 'EVIDENCE_CHAIN', 'SNAPSHOT')), 'slot source')
    ordered(v['slot_decls'], 'slot')
    for row in v['translations']:
        fields(row, ['lang', 'text'])
        text(row['lang'])
        text(row['text'])
        need(bool(row['lang']), 'empty language')
    ordered(v['translations'], 'lang')
    if verify:
        need(digest_consistency(h['digest'] == template_digest(v)), 'DISABLED: template digest consistency')

def domain_hash(tag, raw):
    tag = tag.encode('ascii')
    need(len(tag) <= 255, 'tag length')
    prefix = bytes([len(tag)]) + tag
    if type(raw) is not bytes:
        # Keep the existing snapshot behavior for mutable buffers.
        return hashlib.sha256(prefix + raw).digest()
    # Immutable payloads can be supplied directly, without a tagged copy.
    record = hashlib.sha256(prefix)
    record.update(raw)
    return record.digest()

def content_map(v):
    template(v, verify=False)
    return dict(schema_version=v['header']['schema_version'], encoding_profile_id=v['header']['encoding_profile_id'], normative_text=v['normative_text'], slot_decls=v['slot_decls'])

def template_digest(v):
    return domain_hash(TEMPLATE_TAG, encode(content_map(v)))

def claim_input(v):
    need(type(v) is list and len(v) == 2, 'claim input tuple')
    ref(v[0])
    bindings = v[1]
    need(type(bindings) is list, 'binding array')
    for row in bindings:
        fields(row, ['slot_id', 'value'])
        text(row['slot_id'])
        need(bool(row['slot_id']), 'empty slot')
        value = row['value']
        fields(value, ['schema_ref', 'canonical_bytes', 'object_digest'])
        imported = value['schema_ref']
        fields(imported, ['id', 'version', 'digest'])
        digest_bytes(imported['digest'])
        need(imported['id'] == IMPORT_ID and imported['version'] == [1, 0, 0], 'unlocked external schema identity/version')
        need(digest_consistency(imported['digest'] == IMPORT_DIGEST), 'DISABLED: external schema digest consistency')
        raw = value['canonical_bytes']
        need(type(raw) is bytes, 'canonical bytes')
        need(type(decode(raw)) is bytes, 'test import expects CBOR bstr')
        digest_bytes(value['object_digest'])
        need(digest_consistency(hashlib.sha256(raw).digest() == value['object_digest']), 'DISABLED: external object digest consistency')
    ordered(bindings, 'slot_id')

def claim_digest(v):
    claim_input(v)
    return domain_hash(CLAIM_TAG, encode(v))

def verify_chain(v):
    fields(v, ['template', 'claim_input', 'rendered_claim_digest'])
    template(v['template'])
    claim_input(v['claim_input'])
    h = v['template']['header']
    need(reference_identity(v['claim_input'][0]) == {k: h[k] for k in ('id', 'version')}, 'template reference mismatch')
    need([r['slot_id'] for r in v['claim_input'][1]] == [r['slot'] for r in v['template']['slot_decls']], 'binding slot mismatch')
    digest_bytes(v['rendered_claim_digest'])
    need(digest_consistency(v['rendered_claim_digest'] == claim_digest(v['claim_input'])), 'DISABLED: claim digest consistency')
HEADER = {'schema_version': 'uint', 'encoding_profile_id': 'text', 'id': 'text', 'version': 'semver', 'digest': 'digest'}
REF = {'id': 'text', 'version': 'semver', 'digest': 'digest'}
DECL = {'kind': 'text', 'value_type': 'slot-value-type', 'source': 'text'}
TEMPLATE = {'header': HEADER, 'normative_text': 'text', 'slot_decls': [{'slot': 'text', 'decl': DECL}], 'translations': [{'lang': 'text', 'text': 'text'}]}
EXTERNAL = {'schema_ref': REF, 'canonical_bytes': 'bytes', 'object_digest': 'digest'}
CLAIM = ('tuple', REF, [{'slot_id': 'text', 'value': EXTERNAL}])
CHAIN = {'template': TEMPLATE, 'claim_input': CLAIM, 'rendered_claim_digest': 'digest'}
SCHEMAS = {'uint': 'uint', 'int': 'int', 'bool': 'bool', 'text': 'text', 'bytes': 'bytes', 'digest': 'digest', 'semver': 'semver', 'rational': 'rational', 'version-range': 'version-range', 'instant': 'int', 'time-range': 'time-range', 'text-set': ['text'], 'template': TEMPLATE, 'claim': CLAIM, 'chain': CHAIN}

def project(v, s, reverse=False):
    if isinstance(s, dict):
        fields(v, s)
        return {k: project(v[k], t, reverse) for k, t in s.items()}
    if isinstance(s, list):
        need(type(v) is list, 'array')
        return [project(x, s[0], reverse) for x in v]
    if isinstance(s, tuple):
        need(type(v) is list and len(v) == len(s) - 1, 'tuple')
        return [project(x, t, reverse) for x, t in zip(v, s[1:])]
    if s in ('uint', 'int'):
        if reverse:
            need(type(v) is str and len(v) <= 21 and (re.fullmatch('0|-?[1-9][0-9]*', v) is not None), 'decimal string')
            v = int(v)
        need(type(v) is int and (0 <= v < 2 ** 64 if s == 'uint' else -2 ** 63 <= v < 2 ** 63), 'integer range')
        return v if reverse else str(v)
    if s in ('bytes', 'digest'):
        if reverse:
            need(type(v) is str and len(v) % 2 == 0 and (re.fullmatch('[0-9a-f]*', v) is not None), 'hex string')
            v = bytes.fromhex(v)
        need(type(v) is bytes, 'bstr')
        if s == 'digest':
            digest_bytes(v)
        return v if reverse else v.hex()
    if s == 'slot-value-type':
        return slot_value_type(v)
    if s == 'text':
        return text(v)
    if s == 'bool':
        need(type(v) is bool, 'bool')
        return v
    if s in ('semver', 'rational'):
        types = ['uint'] * 3 if s == 'semver' else ['int', 'uint']
        result = project(v, ('tuple', *types), reverse)
        native = result if reverse else v
        if s == 'rational':
            need(native[1] > 0 and math.gcd(abs(native[0]), native[1]) == 1, 'reduced Rational')
        return result
    if s == 'time-range':
        result = project(v, ('tuple', 'int', 'int'), reverse)
        native = result if reverse else v
        need(native[0] < native[1], 'empty TimeRange')
        return result
    if s == 'version-range':
        names = {'min_inclusive': 0, 'max_exclusive': 1}
        fields(v, ['min_inclusive'] if reverse else [0], ['max_exclusive'] if reverse else [1])
        result = {key if not reverse else num: project(v[num if not reverse else key], 'semver', reverse) for key, num in names.items() if (key if reverse else num) in v}
        native = result if reverse else v
        need(1 not in native or native[0] < native[1], 'empty VersionRange')
        return result
    raise CodecError('unknown type')

def validate_kind(kind, v):
    project(v, resolve_type(kind, SCHEMAS, 'unknown kind'))
    if kind == 'text-set':
        need(all((encode(a) < encode(b) for a, b in zip(v, v[1:]))), 'set order/duplicate')
    if kind == 'template':
        template(v)
    if kind == 'claim':
        claim_input(v)
    if kind == 'chain':
        verify_chain(v)

def from_view(kind, v):
    native = project(v, resolve_type(kind, SCHEMAS, 'unknown kind'), True)
    validate_kind(kind, native)
    raw = encode(native)
    decode(raw)
    return raw

def inspect(kind, raw):
    resolve_type(kind, SCHEMAS, 'unknown kind')
    v = decode(raw)
    validate_kind(kind, v)
    result = {'cbor_hex': encode(v).hex(), 'schema_view': project(v, SCHEMAS[kind]),
              'sha_consistency_policy': SHA_CONSISTENCY_STATUS}
    if kind == 'template':
        result['digest_hex'] = template_digest(v).hex()
    if kind == 'claim':
        result['digest_hex'] = claim_digest(v).hex()
    if kind == 'chain':
        result['digest_hex'] = v['rendered_claim_digest'].hex()
    return result

def parse_view_json(source):
    """Parse a Schema View without silently discarding duplicate JSON keys."""
    need(type(source) is str, 'JSON string required')
    try:
        source.encode('utf-8')
    except UnicodeError as exc:
        raise CodecError('invalid JSON Unicode') from exc

    def unique(pairs):
        result = {}
        for key, value in pairs:
            need(key not in result, 'duplicate JSON key')
            result[key] = value
        return result

    def forbidden(value):
        raise CodecError('non-JSON constant')
    try:
        return json.loads(source, object_pairs_hook=unique, parse_constant=forbidden)
    except (ValueError, RecursionError) as exc:
        raise CodecError('invalid Schema View JSON') from exc

def from_view_json(kind, source):
    resolve_type(kind, SCHEMAS, 'unknown kind')
    return from_view(kind, parse_view_json(source))
