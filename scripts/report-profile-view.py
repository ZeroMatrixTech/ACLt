#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Report Profile round trip, available registration checks and opaque parameters separately."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.verification_profile import codec as c, commitments, object_codec as o, profile as p, registration as reg
from tools.verification_profile.object_evidence import ObjectEvidence
from tools.verification_profile.authorization_evidence import AuthorizationEvidence
from tools.verification_profile.map_publication import PublicationEvidence
from tools.verification_profile.map_log import MapLogEvidence
from tools.verification_profile.external_schema import (
    ExternalSchemas, check_measurements, compare_bound, declared_imports, validator_risk_record,
)


def example(method):
    path = ROOT / 'tests/verification_profile/codec/commitment-bindings-vectors.json'
    row = next(r for r in json.loads(path.read_text())['vectors']
               if r['valid'] and r['id'] == 'method-registration-' + method)
    return bytes.fromhex(row['cbor_hex'])


def import_context(envelope):
    imports = None
    status = 'NO_CONTEXT'
    if envelope is not None:
        try:
            imports = commitments.Imports(envelope['schema_lock'], envelope['schema_documents'], None)
        except c.UnsupportedSchemaView:
            status = 'UNSUPPORTED_CONTEXT'
        except (c.CodecError, KeyError, TypeError, IndexError):
            status = 'INVALID_CONTEXT'
    return imports, status


def parameter_evidence(profile, context, parameters):
    """Distinguish a declared ID, an available import, and a checked static value."""
    imports, status = context
    proof = profile['verification_method'] == 'PROOF_VERIFIED'
    evidence = {}
    for path, (alias, value) in parameters.items():
        row = dict(alias=alias, fixed_schema_id=reg.FIXED_IMPORTS.get(alias), carrier=status)
        evidence[path] = row
        if imports is None:
            continue
        if alias not in imports.refs:
            row['carrier'] = 'MISSING_ALIAS'
            continue
        doc = imports.resolve(alias)
        row.update(schema_id=doc['id'], version=doc['version'], representation=doc['representation'])
        try:
            imports.check(alias, value)
            row['carrier'] = 'PASS'
        except c.CodecError:
            row['carrier'] = 'REJECT'
            continue
        slot = commitments.PROOF_STATIC_SLOTS.get(path.removeprefix('method_parameters.')) if proof else None
        if slot:
            bindings = profile['verified_claim_spec']['static_bindings']
            matches = [item['value'] for item in bindings if item['slot'] == slot]
            row.update(slot=slot, static_value='MISSING_OR_AMBIGUOUS')
            if len(matches) == 1:
                try:
                    native = commitments.external_value(matches[0], imports)
                    row['static_schema'] = commitments.proof_wrapper(matches[0], alias, imports)
                    row['static_value'] = 'MATCH' if c.encode(native) == c.encode(value) else 'MISMATCH'
                except c.CodecError:
                    row['static_value'] = 'INVALID_BINDING'
    return evidence


def report(raw, registration=False, rules=None, usage=None, objects=None, authorization=None):
    """A diagnostic, with no combined validity or admission verdict."""
    observations = check_measurements(usage, observations=True) if usage is not None else {}
    result = dict(round_trip='NOT_RUN', registration='NOT_RUN' if registration else 'NO_CONTEXT',
                  external_semantics='NOT_VERIFIED')
    if authorization is not None:
        result['new_authorization'] = dict(status='NOT_RUN', authorization_granted=False)
    lookup_aliases = rules.lookup_aliases if rules is not None else set()
    if objects is not None or lookup_aliases:
        result['object_resolution'] = dict(status='NOT_RUN', fields={})
    if rules is not None:
        result['schema_resolution'] = dict(status='NOT_RUN', fields={})
    try:
        value = c.decode(raw)
        envelope = value if registration else None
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
        if (type(value) is dict and type(value.get('schema_version')) is int and value['schema_version'] == 2
                and value.get('verification_method') == 'DIRECT_VERIFIED'):
            try:
                p.check_direct_signature(value)
                result['signature_declaration'] = 'MATCH'
            except c.CodecError:
                result['signature_declaration'] = 'INVALID'
        original = c.encode(value) if registration else raw
        view = o.inspect('VerificationProfile', original)['schema_view']
        restored = o.from_view_json('VerificationProfile', json.dumps(view))
        result['round_trip'] = 'PASS' if restored == original else 'BYTE_MISMATCH'
        result['verification_method'] = value['verification_method']
        declarations = dict(declared_imports(value, o.profile_view_schema(value, False), ''))
        context = import_context(envelope)
        if rules is not None:
            imports, status = context
            result['schema_resolution'] = (rules.inspect_profile(value, imports) if imports is not None
                                           else dict(status=status, fields={}))
        result['dv5_risk_record'] = validator_risk_record(value, result.get('schema_resolution', {}).get('fields', {}))
        parameters = {path: item for path, item in declarations.items()
                      if path.startswith(('method_parameters.', 'safety_parameters.', 'liveness_parameters.'))
                      and item[0] not in (None, o.STRUCTURED_IMPORT)}
        bounds = {path: item for path, item in declarations.items() if item[0] == 'ResourceBounds'}
        evidence = parameter_evidence(value, context, parameters | bounds)
        result['parameter_evidence'] = {path: evidence[path] for path in parameters}
        resolved = result.get('schema_resolution', {}).get('fields', {})
        result['resource_bounds'] = {
            path: dict(row, **compare_bound(path, resolved.get(path, {}), observations))
            for path, row in evidence.items() if row['alias'] == 'ResourceBounds'}
        if 'object_resolution' in result:
            if rules is None or context[0] is None:
                result['object_resolution']['status'] = 'NO_RULES' if rules is None else context[1]
            else:
                result['object_resolution'] = (objects or ObjectEvidence()).inspect_profile(
                    value, declarations, result['schema_resolution'], evidence, lookup_aliases)
        result['opaque_parameters'] = {path: alias for path, (alias, _) in parameters.items()
                                       if path != 'method_parameters.predicate_signature'}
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
    if authorization is not None:
        result['new_authorization'] = authorization.inspect(envelope, result, objects)
    return result


def compare_proof_references(raw, reference):
    """Compare two independently supplied R8 inputs. Neither is a trust anchor."""
    results = [report(source, registration=True) for source in (raw, reference)]
    comparison = dict(external_identity='NOT_VERIFIED')
    if any(item['registration'] != 'PASS' or item['round_trip'] != 'PASS' for item in results):
        return dict(comparison, status='INVALID_INPUT')
    if any(item['verification_method'] != 'PROOF_VERIFIED' for item in results):
        return dict(comparison, status='NOT_PROOF')
    current, other = (c.decode(source)['payload']['profile'] for source in (raw, reference))
    if any(current[key] != other[key] for key in ('profile_id', 'profile_version')):
        return dict(comparison, status='DIFFERENT_PROFILE')
    fields = {}
    for field in commitments.PROOF_STATIC_SLOTS:
        path = 'method_parameters.' + field
        left, right = (item['parameter_evidence'][path] for item in results)
        same_schema = all(left[key] == right[key] for key in ('schema_id', 'version', 'representation'))
        same_bytes = current['method_parameters'][field] == other['method_parameters'][field]
        fields[field] = dict(same_schema_declaration=same_schema, same_reference_bytes=same_bytes)
    return dict(comparison, status='COMPARED', fields=fields)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--profile', type=Path, help='standalone Profile CBOR')
    source.add_argument('--registration', type=Path, help='R8 registration envelope CBOR')
    source.add_argument('--example', choices=p.METHODS, help='published R8 registration fixture')
    parser.add_argument('--compare-registration', type=Path, help='second R8 envelope for Proof reference comparison')
    parser.add_argument('--schema-rules', type=Path, help='independent JSON import rules for the primary input')
    parser.add_argument('--resource-usage', type=Path, help='caller observations for this input by bound path')
    parser.add_argument('--expected-objects', type=Path, help='independent field bindings and expected bytes')
    parser.add_argument('--observed-objects', type=Path, help='objects supplied for this comparison')
    parser.add_argument('--object-file', action='append', default=[], metavar='KEY=FILE',
                        help='raw object bytes for a named observation, repeatable')
    parser.add_argument('--authorization-context', type=Path, help='independently selected new-use context (JSON)')
    parser.add_argument('--assurance-profile', type=Path, help='caller-selected MainnetAssuranceProfile CBOR')
    parser.add_argument('--registry-snapshot', type=Path, help='independent RegistrySnapshot CBOR')
    parser.add_argument('--map-log-basis', type=Path, help='independent local MAP log cuts and coverage (CBOR)')
    parser.add_argument('--map-frontier', type=Path, help='local MAP EventFrontierSnapshot (CBOR)')
    parser.add_argument('--map-policy', type=Path, help='independently selected MAP operation grants (JSON)')
    parser.add_argument('--map-history', type=Path, help='MAP registration, rotation and revocations (JSON)')
    parser.add_argument('--external-records', type=Path, help='records for this specific registration and use (JSON)')
    args = parser.parse_args()
    if args.compare_registration and args.profile:
        parser.error('--compare-registration requires --registration or --example')
    raw = example(args.example) if args.example else (args.profile or args.registration).read_bytes()
    try:
        rules = ExternalSchemas(args.schema_rules.read_text(encoding='utf-8')) if args.schema_rules else None
    except (OSError, UnicodeError, c.CodecError) as error:
        parser.error(f'invalid schema rules: {error}')
    try:
        usage = c.parse_view_json(args.resource_usage.read_text(encoding='utf-8')) if args.resource_usage else {}
        check_measurements(usage, observations=True)
    except (OSError, UnicodeError, c.CodecError) as error:
        parser.error(f'invalid resource usage: {error}')
    objects = None
    if args.expected_objects or args.observed_objects or args.object_file:
        try:
            files = {}
            for entry in args.object_file:
                name, sep, path = entry.partition('=')
                c.need(name and sep and path and name not in files, 'expected unique KEY=FILE')
                files[name] = Path(path).read_bytes()
            objects = ObjectEvidence(
                args.expected_objects.read_text(encoding='utf-8') if args.expected_objects else '[]',
                args.observed_objects.read_text(encoding='utf-8') if args.observed_objects else '[]', files)
        except (OSError, UnicodeError, c.CodecError) as error:
            parser.error(f'invalid object evidence: {error}')
    authorization = None
    if args.authorization_context:
        try:
            publication = None
            log = None
            if args.map_log_basis or args.map_frontier:
                log = MapLogEvidence(
                    args.map_log_basis.read_bytes() if args.map_log_basis else None,
                    args.map_frontier.read_bytes() if args.map_frontier else None)
            if args.map_policy or args.map_history or log is not None:
                publication = PublicationEvidence(
                    args.map_policy.read_text(encoding='utf-8') if args.map_policy else None,
                    args.map_history.read_text(encoding='utf-8') if args.map_history else None, log=log)
            authorization = AuthorizationEvidence(
                args.authorization_context.read_text(encoding='utf-8'),
                args.assurance_profile.read_bytes() if args.assurance_profile else None,
                args.registry_snapshot.read_bytes() if args.registry_snapshot else None,
                args.external_records.read_text(encoding='utf-8') if args.external_records else '{}', publication=publication)
        except (OSError, UnicodeError, c.CodecError) as error:
            parser.error(f'invalid authorization evidence: {error}')
    elif (args.assurance_profile or args.registry_snapshot or args.external_records or args.map_policy
          or args.map_history or args.map_log_basis or args.map_frontier):
        parser.error('authorization inputs require --authorization-context')
    result = report(raw, args.profile is None, rules, usage, objects, authorization)
    if args.compare_registration:
        result['proof_comparison'] = compare_proof_references(raw, args.compare_registration.read_bytes())
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
