# SPDX-License-Identifier: Apache-2.0
"""B1 encoding vectors: primitives, containers, Schema View and every CBOR entry.

Fixed cases live in encoding-b1-vectors.json and are never read back from an
implementation at check time. Entry injection cases keep the business value of a
published accepted input and change only its encoding, so nothing except the
canonical encoding rules can reject them. This is not a round-trip proof (#213).
"""
if not __debug__:
    raise SystemExit('assert-based validation requires Python without -O/PYTHONOPTIMIZE')

import argparse
import copy
from functools import lru_cache
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.verification_profile import (
    codec as c, commitments, creation, decision_replay, method_rules, object_codec as o,
    profile, references, registration, registration_rules, runtime_bindings, selection)
from tools.verification_profile.validator import validate_profile_cbor

DIRECTORY = ROOT / 'tests/verification_profile/codec'
VECTORS = DIRECTORY / 'encoding-b1-vectors.json'
SCOPE = 'B1 canonical encoding and Schema View of frozen parts; not SchemaValid and not a round-trip proof'
METHODS = ('DIRECT_VERIFIED', 'PROOF_VERIFIED', 'REEXEC_BOUNDED', 'REEXEC_AUDIT_ONLY')
# Messages raised by the shared decoder itself; an injected case must stop there.
DECODER_ERRORS = ('truncated CBOR', 'forbidden simple/float', 'tag forbidden', 'indefinite/reserved',
                  'non-shortest argument', 'int64 underflow', 'non-NFC text', 'invalid UTF-8',
                  'unsupported map key', 'map order/duplicate', 'trailing bytes')


def rows_of(name):
    return json.loads((DIRECTORY / f'{name}-vectors.json').read_text())['vectors']


def python_result(mode, source):
    """Python side of one `mode<TAB>input` request."""
    name, *pins = mode.split(':')
    pins = [bytes.fromhex(pin) for pin in pins]
    if name.startswith('view-object-'):
        raw = o.from_view_json(name[12:], source)
        return o.inspect(name[12:], raw)
    if name.startswith('view-'):
        return c.inspect(name[5:], c.from_view_json(name[5:], source))
    raw = bytes.fromhex(source)
    if name.startswith('object-'):
        return o.inspect(name[7:], raw)
    if name in c.SCHEMAS:
        return c.inspect(name, raw)
    if name in ('phase-i6', 'phase-f6'):
        return creation.inspect(raw, *pins, phase=name[6].upper())
    return {
        'profile-l2': o.inspect_profile,
        'profile-digest': lambda x: profile.inspect('profile-digest', x),
        'profile-decision': lambda x: profile.inspect('profile-decision', x),
        'audit-profile': lambda x: profile.inspect('audit-profile', x),
        'phase-r': registration.inspect, 'phase-r3': references.inspect,
        'excluded-selection': references.inspect_excluded,
        'registration-rules': registration_rules.inspect, 'phase-r4': registration_rules.inspect_audit,
        'method-matrix': method_rules.inspect, 'phase-r5': method_rules.inspect_audit,
        'frozen-projection': lambda x: method_rules.project(c.decode(x)),
        'registration-assets': selection.inspect, 'commitments': commitments.inspect,
        'runtime-bindings': runtime_bindings.inspect, 'decision-replay': decision_replay.inspect,
    }[name](raw, *pins)


def run_rust(binary, requests):
    lines = subprocess.run([str(binary)], input=''.join(f'{mode}\t{source}\n' for mode, source in requests),
                           text=True, capture_output=True, check=True, timeout=180).stdout.splitlines()
    assert len(lines) == len(requests), 'response count'
    return [json.loads(line) for line in lines]


def rejected(answer):
    return isinstance(answer, dict) and 'error' in answer


# Fixed primitive and container cases. The bytes are written by hand, not encoded.

def primitive_cases():
    def add(name, kind, raw, view=None):
        return dict(id=f'{kind}-{name}', rule='SV-25', mode=kind, input=raw, valid=view is not None, view=view)

    yield add('zero', 'uint', '00', '0')
    for name, raw, view in [
            ('below-1byte', '17', 23), ('1byte', '1818', 24), ('1byte-top', '18ff', 255), ('2byte', '190100', 256),
            ('2byte-top', '19ffff', 65535), ('4byte', '1a00010000', 65536), ('4byte-top', '1affffffff', 2**32 - 1),
            ('8byte', '1b0000000100000000', 2**32), ('max-1', '1bfffffffffffffffe', 2**64 - 2),
            ('max', '1bffffffffffffffff', 2**64 - 1)]:
        yield add(name, 'uint', raw, str(view))
    for name, raw in [('negative', '20'), ('max+1-bignum', 'c249010000000000000000'), ('nonshortest-1byte', '1817'),
                      ('nonshortest-2byte', '1900ff'), ('nonshortest-4byte', '1a0000ffff'),
                      ('nonshortest-8byte', '1b00000000ffffffff'), ('reserved-28', '1c'), ('reserved-31', '1f'),
                      ('float16', 'f90000'), ('float32', 'fa00000000'), ('float64', 'fb0000000000000000'),
                      ('null', 'f6'), ('undefined', 'f7'), ('simple-16', 'f0'), ('simple-2byte', 'f8ff'),
                      ('break', 'ff'), ('tag', 'c100'), ('trailing', '0000'), ('empty', '')]:
        yield add(name, 'uint', raw)
    for name, raw, view in [('max-1', '1b7ffffffffffffffe', 2**63 - 2), ('max', '1b7fffffffffffffff', 2**63 - 1),
                            ('min+1', '3b7ffffffffffffffe', -2**63 + 1), ('min', '3b7fffffffffffffff', -2**63),
                            ('minus-one', '20', -1)]:
        yield add(name, 'int', raw, str(view))
    for name, raw in [('max+1', '1b8000000000000000'), ('min-1', '3b8000000000000000'),
                      ('min-1-bignum', 'c3488000000000000000'), ('nonshortest-negative', '3817')]:
        yield add(name, 'int', raw)
    yield add('true', 'bool', 'f5', True)
    yield add('false', 'bool', 'f4', False)
    yield add('integer', 'bool', '01')
    yield add('empty', 'text', '60', '')
    yield add('nfc', 'text', '62c3a9', '\u00e9')
    for name, raw in [('nfd', '6365cc81'), ('invalid-utf8', '61ff'), ('indefinite', '7f6161ff'),
                      ('nonshortest-length', '780161'), ('truncated', '6261'), ('byte-string', '4161')]:
        yield add(name, 'text', raw)
    yield add('empty', 'bytes', '40', '')
    yield add('indefinite', 'bytes', '5f4100ff')
    yield add('nonshortest-length', 'bytes', '580100')
    yield add('32', 'digest', '5820' + '00' * 32, '00' * 32)
    yield add('31', 'digest', '581f' + '00' * 31)
    yield add('33', 'digest', '5821' + '00' * 33)


def container_cases():
    def add(name, kind, raw, view=None):
        return dict(id=f'{kind}-{name}', rule='SV-42', mode=kind, input=raw, valid=view is not None, view=view)

    yield add('empty', 'text-set', '80', [])
    yield add('length-first-order', 'text-set', '8261' + '62' + '626161', ['b', 'aa'])
    for name, raw in [('disorder', '82626161' + '6162'), ('duplicate', '8261616161'), ('indefinite', '9f6161ff'),
                      ('map', 'a0'), ('nonshortest-length', '98016161')]:
        yield add(name, 'text-set', raw)
    yield add('order', 'semver', '83010203', ['1', '2', '3'])
    for name, raw in [('two', '820102'), ('four', '8401020304'), ('negative', '83012003'), ('text', '65312e322e33')]:
        yield add(name, 'semver', raw)
    yield add('reduced', 'rational', '820102', ['1', '2'])
    yield add('zero', 'rational', '820001', ['0', '1'])
    yield add('negative', 'rational', '822002', ['-1', '2'])
    for name, raw in [('unreduced', '820204'), ('unreduced-zero', '820002'), ('zero-denominator', '820100'),
                      ('negative-denominator', '820121'), ('one-element', '8101'), ('float', 'f93800')]:
        yield add(name, 'rational', raw)
    yield add('open', 'version-range', 'a10083010000', {'min_inclusive': ['1', '0', '0']})
    yield add('closed', 'version-range', 'a2008301000001' + '83020000',
              {'min_inclusive': ['1', '0', '0'], 'max_exclusive': ['2', '0', '0']})
    for name, raw in [('disorder', 'a201830200000083010000'), ('duplicate', 'a200830100000083010000'),
                      ('empty-range', 'a200830100000183010000'), ('reversed', 'a200830200000183010000'),
                      ('null-max', 'a2008301000001f6'), ('missing-min', 'a10183010000'),
                      ('unknown-key', 'a200830100000283020000'),
                      ('text-key', 'a16d6d696e5f696e636c757369766583010000')]:
        yield add(name, 'version-range', raw)
    yield add('order', 'time-range', '820001', ['0', '1'])
    yield add('negative', 'time-range', '822000', ['-1', '0'])
    for name, raw in [('retired-map', 'a263656e64016573746172740' + '0'), ('empty', '820101'), ('reversed', '820100'),
                      ('one', '8100'), ('three', '83000102'), ('text', '8261306131'),
                      ('above-int64', '82001b8000000000000000')]:
        yield add(name, 'time-range', raw)
    yield add('min', 'instant', '3b7fffffffffffffff', str(-2**63))
    yield add('max', 'instant', '1b7fffffffffffffff', str(2**63 - 1))
    yield add('above', 'instant', '1b8000000000000000')
    yield add('below', 'instant', '3b8000000000000000')
    yield add('text', 'instant', '6130')


# Objects with a frozen shape, taken from published accepted inputs.

def object_fixtures():
    fixtures = {}
    for row in rows_of('commitment-bindings'):
        if row['valid'] and row['id'].startswith('wire-') and row['id'][5:] in o.B1_OBJECTS:
            fixtures[row['id'][5:]] = c.decode(bytes.fromhex(row['cbor_hex']))['payload']['object']
    row = next(x for x in rows_of('creation-bindings') if x['id'] == 'optional-I')
    fixtures['ReceiptIntent'] = c.decode(bytes.fromhex(row['cbor_hex']))['transcript']['input']['intent']
    row = next(x for x in rows_of('profile-references') if x['id'] == 'baseline-phase-r3')
    fixtures['VerificationProfile'] = c.decode(bytes.fromhex(row['cbor_hex']))['envelope']['object']
    assert fixtures.keys() == o.B1_OBJECTS.keys(), 'one fixture per object'
    return fixtures


def profile_fixtures():
    rows = {x['id']: x for x in rows_of('registration-rules')}
    return {name: c.decode(bytes.fromhex(rows['common-' + name]['cbor_hex']))['profile'] for name in METHODS}


def nodes(value, schema, path=(), owner=''):
    """Every declared node of a value as (path, class of declaration)."""
    if isinstance(schema, str):
        if schema in o.TYPES:
            yield from nodes(value, o.TYPES[schema], path, schema)
        else:
            yield path, o.VIEW_KINDS.get(schema, schema)
    elif 'fields' in schema:
        yield path, 'record'
        for key, child in (schema['fields'] | schema['optional']).items():
            if key in value:
                yield from nodes(value[key], child, path + (key,))
                if key == 'encoding_profile_id':
                    yield path + (key,), 'encoding-profile'
                if f'{owner}.{key}' in o.PAIR_ARRAYS:
                    yield path + (key,), 'pairs'
    elif 'array' in schema or 'set' in schema:
        yield path, 'set' if 'set' in schema else 'array'
        for index, item in enumerate(value):
            yield from nodes(item, schema.get('array', schema.get('set')), path + (index,))


def replace(value, path, change):
    if not path:
        return change(copy.deepcopy(value))
    result = copy.deepcopy(value)
    target = result
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = change(target[path[-1]])
    return result


def rename_first(row):
    key = next(iter(row))
    return {('renamed_' + k if k == key else k): v for k, v in row.items()}


CHANGES = {
    'record': [('unknown-field', 'SV-118', lambda x: x | {'unknown_field': 0}),
               ('renamed-field', 'SV-118', rename_first)],
    'set': [('set-disorder', 'SV-42', lambda x: x[::-1] if len(x) > 1 else None),
            ('set-duplicate', 'SV-42', lambda x: x[:1] + x if x else None),
            ('set-as-map', 'SV-42', lambda x: {})],
    'pairs': [('pair-disorder', 'SV-42', lambda x: x[::-1] if len(x) > 1 else None),
              ('pair-duplicate', 'SV-42', lambda x: x[:1] + x if x else None),
              ('pairs-as-map', 'SV-42', lambda x: {})],
    'array': [('array-as-map', 'SV-42', lambda x: {})],
    'rational': [('rational-unreduced', 'SV-42', lambda x: [x[0] * 2, x[1] * 2])],
    'semver': [('semver-short', 'SV-42', lambda x: x[:2])],
    'time-range': [('time-range-map', 'SV-42', lambda x: dict(start=x[0], end=x[1])),
                   ('time-range-empty', 'SV-42', lambda x: [x[0], x[0]])],
    'version-range': [('version-range-empty', 'SV-42', lambda x: {0: x[0], 1: x[0]}),
                      ('version-range-text-keys', 'SV-42', lambda x: {'min_inclusive': x[0]})],
    'encoding-profile': [('other-encoding-profile', 'SV-25', lambda x: 'acl.enc.p0-1@2')],
    'uint': [('uint-negative', 'SV-25', lambda x: -1)],
    'int': [('int-above-int64', 'SV-25', lambda x: 2**63)],
    'digest': [('digest-short', 'SV-42', lambda x: x[:-1])],
}


def mutations(value, schema, classes=CHANGES):
    for path, kind in nodes(value, schema):
        for name, rule, change in classes.get(kind, []):
            changed = []

            def apply(item):
                changed.append(change(item))
                return changed[-1]
            result = replace(value, path, apply)
            if changed[-1] is not None:
                yield name, rule, '.'.join(map(str, path)) or 'root', result


def required_fields(kind):
    return o.TYPES[o.B1_OBJECTS[kind]]['fields']


def view_cases(kind, view):
    """Views without exactly one canonical inverse."""
    text = json.dumps(view)
    first = next(iter(view))
    yield 'duplicate-json-key', '{' + json.dumps(first) + ':' + json.dumps(view[first]) + ',' + text[1:]
    yield 'unknown-key', json.dumps(view | {'unknown_field': '0'})
    for key in required_fields(kind):
        yield f'missing-{key}', json.dumps({k: v for k, v in view.items() if k != key})
    # The first declared scalar of each representation is given in a second spelling.
    schema = o.B1_OBJECTS[kind]
    native = c.decode(o.from_view(kind, view))
    seen = set()
    for path, scalar in nodes(native, schema):
        spellings = {'uint': [('json-number', int), ('leading-zero', lambda x: '0' + x)],
                     'int': [('int-json-number', int), ('int-plus-sign', lambda x: '+' + x)],
                     'digest': [('upper-hex', lambda x: x[:-2] + 'AB'), ('odd-hex', lambda x: x[:-1])],
                     'time-range': [('time-range-named', lambda x: dict(start=x[0], end=x[1]))],
                     'version-range': [('version-range-wire-keys', lambda x: {'0': x['min_inclusive']}),
                                       ('version-range-null-max', lambda x: x | {'max_exclusive': None})],
                     'set': [('set-disorder', lambda x: x[::-1])]}.get(scalar, [])
        if scalar == 'set' and len(replace_target(native, path)) < 2:
            continue
        for name, change in spellings:
            if name not in seen:
                seen.add(name)
                yield name, json.dumps(replace(view, path, change))


def replace_target(value, path):
    for key in path:
        value = value[key]
    return value


def object_cases():
    """One positive per object and direction, then every declared node once per change."""
    for kind, value in object_fixtures().items():
        raw = c.encode(value)
        view = o.inspect(kind, raw)['schema_view']
        yield dict(id=f'{kind}-raw', rule='SV-118', mode='object-' + kind, input=raw.hex(), valid=True, view=view)
        yield dict(id=f'{kind}-view', rule='SV-118', mode='view-object-' + kind, input=json.dumps(view), valid=True,
                   view=view, cbor_hex=raw.hex())
        for name, rule, path, changed in mutations(value, o.B1_OBJECTS[kind]):
            yield dict(id=f'{kind}-{name}-{path}', first=(kind, name), rule=rule, mode='object-' + kind,
                       input=c.encode(changed).hex(), valid=False, view=None)
        for key in required_fields(kind):
            yield dict(id=f'{kind}-missing-{key}', first=(kind, 'missing'), rule='SV-118', mode='object-' + kind,
                       input=c.encode({k: v for k, v in value.items() if k != key}).hex(), valid=False, view=None)
        for name, source in view_cases(kind, view):
            yield dict(id=f'{kind}-view-{name}', first=(kind, 'view-' + name.split('-')[0] if name.startswith('missing-') else name),
                       rule='SV-118', mode='view-object-' + kind, input=source,
                       valid=False, view=None)
    for kind in ('EventFrontierSnapshot', 'ClaimTemplate', 'Unknown'):
        yield dict(id=f'{kind}-unfrozen', rule='SV-118', mode='object-' + kind, input='a0', valid=False, view=None)


def profile_cases():
    # Unknown and missing Profile fields are L1a matters; L2 checks what is present.
    classes = {key: rows for key, rows in CHANGES.items() if key != 'record'}
    for method, value in profile_fixtures().items():
        yield dict(id=f'profile-{method}', rule='SV-42', mode='profile-l2', input=c.encode(value).hex(),
                   valid=True, view=None)
        for name, rule, path, changed in mutations(value, 'ProfileL2', classes):
            yield dict(id=f'profile-{method}-{name}-{path}', first=('profile', name), rule=rule, mode='profile-l2',
                       input=c.encode(changed).hex(), valid=False, view=None)


def all_cases():
    return [*primitive_cases(), *container_cases(), *object_cases(), *profile_cases()]


def fixed_cases():
    """The published subset: the first occurrence of each change per object."""
    seen = set()
    for row in all_cases():
        first = row.pop('first', None)
        if first is None or first not in seen:
            seen.add(first)
            yield row


# Entry injection: same value, one non-canonical encoding.

STYLES = {'nonshortest-int': int, 'nonshortest-length': (str, bytes), 'indefinite-string': (str, bytes),
          'tag': (str, bytes, int), 'float': int, 'null': (str, bytes, int), 'below-int64': int, 'non-nfc': str,
          'indefinite-array': list, 'indefinite-map': dict, 'map-disorder': dict, 'map-duplicate': dict}


def eligible(value, style):
    """Nodes that have the given other spelling; an 8-byte integer has no longer one."""
    if not isinstance(value, STYLES[style]) or type(value) is bool:
        return False
    if style == 'nonshortest-int':
        return -2**32 <= value < 2**32
    return type(value) is not dict or len(value) > 1


def count(value, style):
    children = value if type(value) is list else value.values() if type(value) is dict else ()
    return eligible(value, style) + sum(count(x, style) for x in children)


def spell(value, target, style, counter=None):
    """Encode a value while giving its target-th node of the matching kind another spelling."""
    counter = counter if counter is not None else [0]

    def hit():
        if not eligible(value, style):
            return False
        counter[0] += 1
        return counter[0] - 1 == target
    if style == 'nonshortest-int' and hit():
        raw = c.encode(value)
        return bytes([raw[0] & 0xe0 | 27]) + (value if value >= 0 else -1 - value).to_bytes(8, 'big')
    if style == 'nonshortest-length' and hit():
        body = value.encode() if type(value) is str else value
        return bytes([(3 if type(value) is str else 2) << 5 | 27]) + len(body).to_bytes(8, 'big') + body
    if style == 'indefinite-string' and hit():
        return (b'\x7f' if type(value) is str else b'\x5f') + c.encode(value) + b'\xff'
    if style == 'tag' and hit():
        return b'\xc1' + c.encode(value)
    if style == 'float' and hit():
        return b'\xf9\x00\x00'
    if style == 'null' and hit():
        return b'\xf6'
    if style == 'below-int64' and hit():
        return b'\x3b\x80' + b'\0' * 7
    if style == 'non-nfc' and hit():
        return b'\x63e\xcc\x81'
    if type(value) is list:
        chosen = style == 'indefinite-array' and hit()
        body = b''.join(spell(x, target, style, counter) for x in value)
        return b'\x9f' + body + b'\xff' if chosen else c.head(4, len(value)) + body
    if type(value) is dict:
        chosen = style in ('map-disorder', 'map-duplicate', 'indefinite-map') and hit()
        pairs = [c.encode(k) + spell(v, target, style, counter)
                 for k, v in sorted(value.items(), key=lambda row: c.encode(row[0]))]
        if chosen and style == 'indefinite-map':
            return b'\xbf' + b''.join(pairs) + b'\xff'
        if chosen:
            pairs = pairs[::-1] if style == 'map-disorder' else pairs[:1] + pairs
        return c.head(5, len(pairs)) + b''.join(pairs)
    return c.encode(value)


@lru_cache(maxsize=1)
def published():
    """Accepted published inputs of every CBOR entry mode as (mode, hex)."""
    rows = []
    for row in rows_of('profile-digest'):
        if row['valid']:
            rows.append((row['kind'], row['cbor_hex']))
    for name in ('profile-registration-array', 'profile-references', 'registration-rules', 'method-matrix',
                 'selection-assets', 'commitment-bindings', 'creation-bindings'):
        for row in rows_of(name):
            if row['valid']:
                mode = row.get('mode', 'phase-r')
                pins = [] if mode in ('excluded-selection', 'frozen-projection') else [
                    row[key] for key in ('lock_pin', 'contract_pin') if key in row]
                rows.append((':'.join([mode, *pins]), row['cbor_hex']))
    replay = runpy.run_path(str(ROOT / 'scripts/check-decision-replay.py'))
    for row in replay['current_frozen_vectors']():
        rows.append((f"decision-replay:{row['schema_pin']}:{row['contract_pin']}", row['cbor_hex']))
    runtime = runpy.run_path(str(ROOT / 'scripts/check-runtime-bindings.py'))
    for row in runtime['pinned_vectors']()[0]:
        if not row['error']:
            rows.append((f"runtime-bindings:{row['lock_pin']}:{row['contract_pin']}", row['cbor_hex']))
    for kind, value in object_fixtures().items():
        raw = c.encode(value).hex()
        rows.append(('object-' + kind, raw))
        if kind == 'VerificationProfile':
            # Historical digest examples use text for RetentionPolicyRef.
            # Exercise L2 on the published R3 Profile with a nonempty bstr.
            rows.append(('profile-l2', raw))
    for row in rows_of_plain():
        if row['valid'] and row['kind'] in ('template', 'claim', 'chain'):
            rows.append((row['kind'], row['cbor_hex']))
    return rows


def entries(wanted=lambda value: True):
    """The smallest published input of every entry mode that satisfies wanted."""
    found = {}
    for mode, raw in published():
        name = mode.split(':')[0]
        if (name not in found or len(raw) < len(found[name][1])) and wanted(c.decode(bytes.fromhex(raw))):
            found[name] = (mode, raw)
    return found


def rows_of_plain():
    return json.loads((DIRECTORY / 'vectors.json').read_text())['vectors']


def injections():
    for name, (mode, raw) in entries().items():
        value = c.decode(bytes.fromhex(raw))
        yield name, 'accepted', mode, raw
        for style in STYLES:
            total = count(value, style)
            for index in sorted({0, total // 2, total - 1}) if total else ():
                yield name, f'{style}-{index}', mode, spell(value, index, style).hex()
        yield name, 'trailing', mode, raw + '00'
        yield name, 'truncated', mode, raw[:-2]


def profile_paths(value, path=()):
    """Every Profile v2 carried by an entry input."""
    if type(value) is dict and 'verification_method' in value and value.get('schema_version') == 2:
        yield path
    children = value.items() if type(value) is dict else enumerate(value) if type(value) is list else ()
    for key, child in children:
        yield from profile_paths(child, path + (key,))


def profile_entry_cases():
    """Non-canonical containers and integers of the Profile that each entry consumes."""
    # The identity modes keep their published lenient verdicts; profile-l2 has its own cases.
    skipped = {'profile-digest', 'profile-decision', 'audit-profile', 'profile-l2'}
    classes = {key: rows for key, rows in CHANGES.items() if key != 'record'}
    for name, (mode, raw) in entries(lambda value: next(profile_paths(value), None) is not None).items():
        if name in skipped or name.startswith('object-'):
            continue
        value = c.decode(bytes.fromhex(raw))
        for path in profile_paths(value):
            for change, _, node, changed in mutations(replace_target(value, path), 'ProfileL2', classes):
                yield (f'{name}-{".".join(map(str, path))}-{change}-{node}', mode,
                       c.encode(replace(value, path, lambda _: changed)).hex())


def check_python_entry(name, label, mode, source):
    try:
        python_result(mode, source)
    except c.CodecError as error:
        while isinstance(error.__cause__, c.CodecError):  # Some entries wrap the decoder's own error.
            error = error.__cause__
        assert label != 'accepted' and str(error) in DECODER_ERRORS, (name, label, str(error))
    else:
        assert label == 'accepted', (name, label, 'accepted a non-canonical encoding')


def check_fixed(row):
    """The recorded outcome decides, not either implementation."""
    try:
        actual = python_result(row['mode'], row['input'])
    except c.CodecError:
        assert not row['valid'], row['id']
        return None
    assert row['valid'], (row['id'], 'accepted')
    if row['view'] is not None:
        assert same_view(actual['schema_view'], row['view']), row['id']
        raw = row.get('cbor_hex', row['input'])
        assert actual['cbor_hex'] == raw, row['id']
        back = python_result(('view-' if not row['mode'].startswith('view-') else '') + row['mode'],
                             json.dumps(row['view']))
        assert back['cbor_hex'] == raw, row['id']
    return actual


def same_view(a, b):
    """JSON data equality for the supported domain. In Python True == 1."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same_view(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same_view(x, y) for x, y in zip(a, b))
    return a == b


def tg8_cases():
    """Each request supplies the type out of band. Do not infer it from the view."""
    for kind, raw in [('uint', '0a'), ('bytes', '4110'), ('text', '623130')]:
        yield kind, raw, (raw, '10')
        yield 'view-' + kind, r' "\u0031\u0030" ', (raw, '10')
    for kind, raw, view in [
            ('uint', '1bffffffffffffffff', str(2**64 - 1)),
            ('int', '3b7fffffffffffffff', str(-(2**63))),
            ('rational', '822002', ['-1', '2']),
            ('version-range', 'a10083010000', {'min_inclusive': ['1', '0', '0']}),
            ('version-range', 'a200830100000183020000',
             {'max_exclusive': ['2', '0', '0'], 'min_inclusive': ['1', '0', '0']})]:
        yield kind, raw, (raw, view)
        yield 'view-' + kind, json.dumps(view), (raw, view)

    objects = [r for r in json.loads(VECTORS.read_text())['vectors']
               if r['valid'] and r['mode'].startswith('object-')]
    assert {row['mode'][7:] for row in objects} == set(o.B1_OBJECTS)
    for row in objects:
        # Change member order and whitespace without changing any JSON data.
        view = row['view']
        source = json.dumps(dict(reversed(view.items())), separators=(' , ', ' : '))
        yield row['mode'], row['input'], (row['input'], view)
        yield 'view-' + row['mode'], source, (row['input'], view)
        if row['mode'] == 'object-ReceiptIntent':
            # Exercise B1's opaque carrier, without interpreting the inner bytes.
            native = c.decode(bytes.fromhex(row['input']))
            del native['deadline']
            native['input_refs'] = [b'\xff', b'\x00', b'\xff']
            expected = dict(view, input_refs=['ff', '00', 'ff'])
            del expected['deadline']
            raw = c.encode(native).hex()
            yield row['mode'], raw, (raw, expected)
            yield 'view-' + row['mode'], json.dumps(expected), (raw, expected)
            yield 'view-' + row['mode'], json.dumps(dict(expected, deadline=None)), 'invalid'

    for method, value in profile_fixtures().items():
        if method != 'REEXEC_AUDIT_ONLY':
            # The old partial fixtures contain empty parameter and claim maps.
            yield 'object-VerificationProfile', c.encode(value).hex(), 'invalid'
            yield 'view-object-VerificationProfile', json.dumps({'verification_method': method}), 'invalid'
            legacy = dict(value, schema_version=1)
            yield 'object-VerificationProfile', c.encode(legacy).hex(), 'unsupported'
            yield 'view-object-VerificationProfile', json.dumps(dict(verification_method=method,
                                                                     schema_version='1')), 'unsupported'
    for mode, source in [('view-', '"10"'), ('object-', 'a0'), ('view-object-', '{}')]:
        yield mode, source, 'missing'
    for mode, source in [('view-unregistered', '"10"'), ('object-MethodParameters', 'a0'),
                         ('view-object-MethodParameters', '{}')]:
        yield mode, source, 'unsupported'
    # These now have declared views. Empty maps are invalid.
    yield 'object-ClaimTemplate', 'a0', 'invalid'
    yield 'view-object-ClaimTemplate', '{}', 'invalid'
    yield 'object-EventFrontierSnapshot', 'a0', 'invalid'
    yield 'view-object-EventFrontierSnapshot', '{}', 'invalid'
    for mode, source in [('view-object-VerificationProfile', '{"verification_method":"UNKNOWN"}'),
                         ('view-bool', '1'), ('view-uint', '"01"'), ('view-rational', '["2","4"]'),
                         ('view-version-range', '{"min_inclusive":[],"min_inclusive":["1","0","0"]}'),
                         ('view-text-set', '["A","A"]'), ('uint', '180a')]:
        yield mode, source, 'invalid'


def check_tg8(binary=None):
    rows = list(tg8_cases())
    rust = run_rust(binary, [(mode, data) for mode, data, _ in rows]) if binary else None
    categories = {'missing Schema View type': 'missing', 'unsupported Schema View version': 'unsupported',
                  'object has no frozen Schema View': 'unsupported', 'unknown kind': 'unsupported',
                  'wire form not frozen': 'unsupported'}
    for index, (mode, source, expected) in enumerate(rows):
        label = ('TG-8', index, mode)
        try:
            python = python_result(mode, source)
        except c.CodecError as error:
            python = {c.MissingTypeEvidence: 'missing', c.UnsupportedSchemaView: 'unsupported',
                      c.CodecError: 'invalid'}[type(error)]
        results = [('python', python)]
        if rust is not None:
            result = rust[index]
            if rejected(result):
                result = categories.get(result['error'], 'invalid')
            results.append(('rust', result))
        for language, answer in results:
            if isinstance(expected, str):
                assert answer == expected, (label, language, answer, expected)
            else:
                raw, view = expected
                assert isinstance(answer, dict), (label, language, answer)
                assert bytes.fromhex(answer['cbor_hex']) == bytes.fromhex(raw), (label, language)
                assert same_view(answer['schema_view'], view), (label, language)
    return len(rows)


def check(binary, *, views_only=False):
    recorded = json.loads(VECTORS.read_text())['vectors']

    def selected(row):
        return not views_only or row['mode'].startswith(('object-', 'view-object-'))

    recorded = [row for row in recorded if selected(row)]
    defined = [row for row in fixed_cases() if selected(row)]
    assert recorded == json.loads(json.dumps(defined)), 'recorded vectors differ from their definition'
    requests, expected, labels, groups = [], [], [], {}

    def add(group, label, mode, source, want):
        requests.append((mode, source))
        expected.append(want)
        labels.append((group, label))
        groups[group] = groups.get(group, 0) + 1

    for row in recorded:
        add('b1_vectors', row['id'], row['mode'], row['input'], check_fixed(row))
    for row in all_cases():
        if 'first' in row and selected(row):
            add('b1_declared_nodes', row['id'], row['mode'], row['input'], check_fixed(row))
    if not views_only:
        for name, label, mode, source in injections():
            check_python_entry(name, label, mode, source)
            add('b1_entry_injection', f'{name}-{label}', mode, source, label == 'accepted' or None)
        for label, mode, source in profile_entry_cases():
            check_fixed(dict(id=label, mode=mode, input=source, valid=False))
            add('b1_profile_entries', label, mode, source, None)
        for value in profile_fixtures().values():
            raw = c.encode(value)
            assert not any(issue.sv_id == 'PROFILE_INPUT' for issue in validate_profile_cbor(raw))
    for label, answer, want in zip(labels, run_rust(binary, requests), expected, strict=True):
        if want is True:
            assert not rejected(answer), (label, answer)
        elif want is None:
            assert rejected(answer), (label, answer)
        else:
            assert same_view(answer, json.loads(json.dumps(want))), (label, answer, want)
    groups['tg8_typed_views'] = check_tg8(binary)
    return groups


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--schema-view-only', action='store_true', help='check B1 object views and TG-8 cases')
    mode.add_argument('--freeze-vectors', type=Path, metavar='OUTPUT', help='write the fixed cases to a new path')
    args = parser.parse_args()
    if args.freeze_vectors:
        rows = list(fixed_cases())
        for row in rows:
            check_fixed(row)
        with args.freeze_vectors.open('x') as output:
            output.write(json.dumps(dict(scope=SCOPE, vectors=rows), indent=1) + '\n')
        print(len(rows), sum(row['valid'] for row in rows))
        return
    with tempfile.TemporaryDirectory(prefix='aclt-encoding-') as directory:
        binary = Path(directory) / 'codec'
        subprocess.run(['rustc', '--edition=2021', '-D', 'warnings', '-C', 'overflow-checks=yes', '-O',
                        str(ROOT / 'tools/verification_profile/rust/main.rs'), '-o', str(binary)], check=True)
        groups = check(binary, views_only=args.schema_view_only)
        print(json.dumps(dict(status='PASS', groups=groups, production_admission=False)))


if __name__ == '__main__':
    main()
