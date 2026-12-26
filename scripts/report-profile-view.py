#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Report Profile round trip, available registration checks and opaque parameters separately."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.verification_profile import codec as c, commitments, object_codec as o, profile as p


def example(method):
    path = ROOT / 'tests/verification_profile/codec/commitment-bindings-vectors.json'
    row = next(r for r in json.loads(path.read_text())['vectors']
               if r['valid'] and r['id'] == 'method-registration-' + method)
    return bytes.fromhex(row['cbor_hex'])


def opaque_parameters(value, schema, path):
    """Report only carriers actually present in the selected parameter blocks."""
    if isinstance(schema, str):
        if schema in o.TYPES:
            yield from opaque_parameters(value, o.TYPES[schema], path)
    elif 'import_' in schema:
        if schema['import_'] != o.STRUCTURED_IMPORT:
            yield path, schema['import_']
    elif 'fields' in schema:
        fields = schema['fields'] | schema['optional']
        for key, child in value.items():
            yield from opaque_parameters(child, fields[key], path + '.' + key)
    elif 'array' in schema or 'set' in schema:
        for i, item in enumerate(value):
            yield from opaque_parameters(item, schema.get('array', schema.get('set')), f'{path}[{i}]')


def report(raw, registration=False):
    """A diagnostic, with no combined validity or admission verdict."""
    result = dict(round_trip='NOT_RUN', registration='NOT_RUN' if registration else 'NO_CONTEXT',
                  external_semantics='NOT_VERIFIED')
    try:
        value = c.decode(raw)
        if registration:
            c.need(type(value) is dict and value.get('operation') == 'registration', 'expected R8 registration')
            payload = value.get('payload')
            c.need(type(payload) is dict and 'profile' in payload, 'expected registration profile')
            value = payload['profile']
    except c.CodecError as error:
        if registration:
            result.update(registration='REJECT', registration_error=str(error))
        else:
            result.update(round_trip='INVALID', round_trip_error=str(error))
        return result

    try:
        original = c.encode(value) if registration else raw
        view = o.inspect('VerificationProfile', original)['schema_view']
        restored = o.from_view_json('VerificationProfile', json.dumps(view))
        result['round_trip'] = 'PASS' if restored == original else 'BYTE_MISMATCH'
        result['verification_method'] = value['verification_method']
        fields = o.profile_view_schema(value, False)['fields']
        result['opaque_parameters'] = {
            path: alias for key in ('method_parameters', 'safety_parameters', 'liveness_parameters')
            if key in value for path, alias in opaque_parameters(value[key], fields[key], key)}
    except c.CodecError as error:
        result['round_trip'] = {c.MissingTypeEvidence: 'MISSING_TYPE', c.UnsupportedSchemaView: 'UNSUPPORTED',
                                c.CodecError: 'INVALID'}.get(type(error), 'ERROR')
        result['round_trip_error'] = str(error)

    if registration:
        try:
            c.need(commitments.inspect(raw, None)['operation'] == 'registration', 'expected R8 registration')
            result['registration'] = 'PASS'
        except c.CodecError as error:
            result.update(registration='REJECT', registration_error=str(error))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--profile', type=Path, help='standalone Profile CBOR')
    source.add_argument('--registration', type=Path, help='R8 registration envelope CBOR')
    source.add_argument('--example', choices=p.METHODS, help='published R8 registration fixture')
    args = parser.parse_args()
    raw = example(args.example) if args.example else (args.profile or args.registration).read_bytes()
    print(json.dumps(report(raw, args.profile is None), indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
