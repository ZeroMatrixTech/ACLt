# SPDX-License-Identifier: Apache-2.0
"""Read-only comparison of supplied records for one proposed use. Never issues authority."""
from tools.verification_profile import codec as c, commitments, registration
from tools.verification_profile.object_evidence import reference_key

# These names select fields of the typed MAP. A component name never selects its role.
LIST_ROLES = {'allowed_rpr_refs', 'allowed_validator_refs', 'required_conformance_refs'}
SINGLE_ROLES = {'log_backend_ref', 'execution_capability_contract_ref', 'assumption_verdict_reducer_ref',
                'correlation_policy_ref', 'loss_budget_ref'}
EXPOSURE = 'max_receipt_exposure_ref'
BASE = ('network_hex', 'issuer_hex', 'map', 'snapshot', 'source', 'checkpoint', 'evaluation_instant', 'component')
USE = ('profile', 'verification_method', 'path', 'role', 'purpose')


def identity(row):
    return row['id'], tuple(row['version'])


def view_identity(row, kind=None):
    c.fields(row, ('id', 'version'))
    name = registration.identifier(row['id'], kind) if kind else c.text(row['id'])
    c.need(bool(name), 'empty component ID')
    return name, tuple(c.project(row['version'], 'semver', True))


def scope_value(key, value):
    if key in ('network_hex', 'issuer_hex'):
        decoded = c.project(value, 'bytes', True)
        c.need(bool(decoded), 'empty context identifier')
        return decoded
    if key in ('map', 'snapshot', 'source', 'profile', 'component'):
        kinds = {'map': 'MAINNET_ASSURANCE_PROFILE', 'snapshot': 'REGISTRY_SNAPSHOT', 'profile': 'PROFILE'}
        return view_identity(value, kinds.get(key))
    if key == 'evaluation_instant':
        return c.project(value, c.SCHEMAS['instant'], True)
    c.need(bool(c.text(value)), 'empty context selector')
    return value


def comparison(ok):
    return 'MATCH' if ok else 'REJECT'


def window(pair, instant):
    return comparison(pair[0] <= instant < pair[1])


def registry_view(snapshot, imports):
    """Compare only active business fields. All digest fields stay record-only."""
    commitments.typed(snapshot, 'Registry', imports)
    registration.check_registry(snapshot)
    return (identity(snapshot['header']),
            {(row['object_kind'], identity(row)): row['state'] for row in snapshot['entries']})


def component_check(assurance, capability, role, component):
    if role in LIST_ROLES:
        candidates = assurance[role]
    elif role in SINGLE_ROLES:
        candidates = [assurance[role]]
    elif role == EXPOSURE:
        if capability is None:
            return 'UNVERIFIED'
        candidates = [capability[role]]
    else:
        return 'UNVERIFIED'
    return comparison(any(identity(row) == component for row in candidates))


def summarize(checks):
    if 'REJECT' in checks.values():
        return 'REJECT'
    return 'MATCH' if checks and all(x == 'MATCH' for x in checks.values()) else 'UNVERIFIED'


def check_record(row, target, binding, observations, grant):
    """Each row is submitted for this one target, not a search across unrelated grants."""
    selectors = BASE + USE if grant else BASE
    c.fields(row, (), selectors + ('content_hex', 'validity_window', 'state', 'revoked')
             + (('reference',) if grant else ()))
    checks = {key: comparison(scope_value(key, row[key]) == target[key]) if key in row else 'UNVERIFIED'
              for key in selectors}
    checks['validity_window'] = 'UNVERIFIED'
    if 'validity_window' in row:
        checks['validity_window'] = window(c.project(row['validity_window'], 'time-range', True),
                                           target['evaluation_instant'])
    state = c.text(row.get('state', 'UNKNOWN'))
    positive = ('AUTHORIZED',) if grant else ('REGISTERED', 'ACTIVE')
    checks['state'] = ('MATCH' if state in positive else
                       'REJECT' if state in ('DENIED', 'DEPRECATED', 'REVOKED') else 'UNVERIFIED')
    checks['revocation'] = ('UNVERIFIED' if 'revoked' not in row else
                            comparison(not c.project(row['revoked'], 'bool', True)))
    content = c.project(row['content_hex'], 'bytes', True) if 'content_hex' in row else None
    checks['content'] = 'UNVERIFIED'
    if content is not None and binding is not None and binding[1] is not None:
        checks['content'] = comparison(content == binding[1])
    checks['observed_content'] = 'UNVERIFIED'
    if content is not None and observations:
        checks['observed_content'] = comparison(observations == {content})
    if grant:
        checks['reference'] = 'UNVERIFIED'
        if 'reference' in row:
            ref = reference_key(row['reference'])
            if binding is not None:
                checks['reference'] = comparison(ref == binding[0])
    return checks, content


class AuthorizationEvidence:
    """The caller supplies the target, approved MAP and snapshot separately from the evidence."""

    def __init__(self, context, assurance=None, snapshot=None, records='{}', publication=None):
        context = c.parse_view_json(context)
        c.fields(context, BASE + USE)
        self.target = {key: scope_value(key, value) for key, value in context.items()}
        self.assurance = assurance
        self.snapshot = snapshot
        self.publication = publication
        self.records = c.parse_view_json(records)
        c.fields(self.records, (), ('registrations', 'authorizations'))
        for rows in self.records.values():
            c.need(type(rows) is list, 'external records array')

    def check_registry(self, bundled, imports, checks, result):
        target = self.target
        bundled_id, bundled_states = registry_view(bundled, imports)
        checks['registry_id'] = comparison(bundled_id == target['snapshot'])
        checks['independent_snapshot'] = 'UNVERIFIED'
        if self.snapshot is not None:
            independent = registry_view(c.decode(self.snapshot), imports)
            checks['independent_snapshot'] = comparison(independent == (bundled_id, bundled_states))
        for kind, field in [('VERIFICATION_PROFILE', 'profile'), ('MAINNET_ASSURANCE_PROFILE', 'map')]:
            state = bundled_states.get((kind, target[field]))
            result[field + '_state'] = state or 'NOT_LISTED'
            checks[field + '_registration'] = ('UNVERIFIED' if state is None else
                                               comparison(state in ('REGISTERED', 'ACTIVE')))

    def check_map(self, imports, checks, result):
        if self.assurance is None:
            checks['assurance'] = 'UNVERIFIED'
            return
        target = self.target
        assurance = c.decode(self.assurance)
        commitments.typed(assurance, 'AssuranceR8', imports)
        c.need(assurance['header']['schema_version'] == 1, 'MAP schema version')
        checks['map'] = comparison(identity(assurance['header']) == target['map'])
        checks['network'] = comparison(assurance['network_id'] == target['network_hex'])
        checks['issuer'] = comparison(assurance['issuer_ref'] == target['issuer_hex'])
        checks['source'] = comparison(identity(assurance['log_backend_ref']) == target['source'])
        checks['map_window'] = window(assurance['validity_window'], target['evaluation_instant'])
        matches = [cap for cap in assurance['profile_capabilities'] if identity(cap['profile_ref']) == target['profile']]
        capability = matches[0] if len(matches) == 1 else None
        result['disposition'] = capability['disposition'] if capability else 'ABSENT_OR_AMBIGUOUS'
        # This comparison is for a new ENABLED use only. It never grants an audit-only disposition.
        checks['capability'] = comparison(result['disposition'] == 'ENABLED')
        if capability is not None:
            result['required_assumption_ids'] = capability['required_assumption_ids']
        checks['role'] = component_check(assurance, capability, target['role'], target['component'])

    def inspect(self, envelope, report, objects):
        target = self.target
        result = dict(authorization_granted=False, source_authentication='NOT_VERIFIED',
                      log_finality='NOT_VERIFIED', production_admission=False,
                      path=target['path'], role=target['role'], purpose=target['purpose'],
                      evaluation_instant=target['evaluation_instant'], checkpoint=target['checkpoint'],
                      full_map8_check='NOT_PERFORMED')
        checks = result['checks'] = {}
        if envelope is None:
            return dict(result, status='UNVERIFIED', reason='NO_REGISTRATION_CONTEXT')
        try:
            payload = envelope['payload']
            profile = payload['profile']
            imports = commitments.Imports(envelope['schema_lock'], envelope['schema_documents'], None)
            checks['registration_input'] = comparison(report['registration'] == 'PASS')
            checks['profile'] = comparison((profile['profile_id'], tuple(profile['profile_version'])) == target['profile'])
            checks['method'] = comparison(profile['verification_method'] == target['verification_method'])
            self.check_registry(payload['registry_snapshot'], imports, checks, result)
            self.check_map(imports, checks, result)
            if self.publication is not None:
                details = self.publication.inspect(target, self.assurance, imports)
                result['map_publication'] = details
                checks['map_publication'] = details['status']
            for name in ('schema_resolution', 'object_resolution'):
                status = report.get(name, {}).get('status')
                checks[name] = ('MATCH' if status in ('DECLARED_CHECKS_PASSED', 'EXACT_MATCH') else
                                'REJECT' if status in ('REJECT', 'INVALID_CONTEXT') else 'UNVERIFIED')
            field = report.get('object_resolution', {}).get('fields', {}).get(target['path'], {})
            # A contradiction with the independent expectation survives a missing observation.
            binding = objects.expected_binding(profile, target['path']) if objects is not None else None
            exact = field.get('status') == 'EXACT_MATCH' and binding is not None and binding[1] is not None
            checks['field_object'] = ('REJECT' if field.get('status') == 'REJECT' else
                                      'MATCH' if exact else 'UNVERIFIED')
            observations = set()
            if binding is not None:
                observations = {raw for _, raw in objects.observed.get(binding[0], ()) if raw is not None}
            contents = set()
            for group in ('registrations', 'authorizations'):
                rows = result[group] = []
                for row in self.records.get(group, []):
                    detail, content = check_record(row, target, binding, observations, group == 'authorizations')
                    if content is not None:
                        contents.add(content)
                    rows.append(dict(status=summarize(detail), checks=detail))
                checks[group] = summarize({i: row['status'] for i, row in enumerate(rows)})
            if len(contents) > 1:
                checks['record_content_conflict'] = 'REJECT'
        except (c.CodecError, KeyError, TypeError, IndexError, RecursionError) as error:
            return dict(result, status='REJECT', reason='INVALID_MATERIAL', error=str(error))
        status = summarize(checks)
        return dict(result, status='MATERIALS_MATCH' if status == 'MATCH' else status)
