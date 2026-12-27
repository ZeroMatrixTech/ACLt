# SPDX-License-Identifier: Apache-2.0
"""Conditional MAP publication checks for one scoped history, without Registry writes."""
from tools.verification_profile import codec as c, commitments
from tools.verification_profile.authorization_evidence import comparison, identity, scope_value, summarize

SCOPE = ('network_hex', 'issuer_hex', 'map', 'snapshot', 'source', 'checkpoint', 'evaluation_instant')
ACTIONS = ('PUBLISH', 'ROTATE', 'REVOKE')


def instant(value):
    return c.project(value, c.SCHEMAS['instant'], True)


def key_ref(value):
    c.need(bool(c.text(value)), 'empty key reference')
    return value


def schedule(change):
    if change is None:
        return None
    c.fields(change, ('old', 'new', 'at'))
    old, new = key_ref(change['old']), key_ref(change['new'])
    c.need(old != new, 'rotation to same key')
    return old, new, instant(change['at'])


def business_fields(value):
    """Only for typed R8 MAPs. Digest fields are records, including in nested refs."""
    if type(value) is list:
        return [business_fields(item) for item in value]
    if type(value) is dict:
        return {name: business_fields(item) for name, item in value.items() if name != 'digest'}
    return value


def map_binding(value):
    header = value['header']
    content = commitments.projection(value, 'MainnetAssuranceProfile')
    return header['id'], header['version'], business_fields(content)


def scope_check(data, target):
    return summarize({name: comparison(scope_value(name, data[name]) == target[name])
                      if name in data else 'UNVERIFIED' for name in SCOPE})


class PublicationEvidence:
    """Independent caller policy and records. Key references do not authenticate signers."""

    def __init__(self, policy=None, history=None, log=None):
        self.log = log
        self.policy = c.parse_view_json(policy) if policy is not None else {}
        self.history = c.parse_view_json(history) if history is not None else {}
        c.fields(self.policy, (), SCOPE + ('initial_key', 'grants', 'rotation', 'history_complete'))
        c.fields(self.history, (), SCOPE + ('publication', 'rotation', 'revocations'))
        self.grants = {}
        rows = self.policy.get('grants', [])
        c.need(type(rows) is list, 'operation grants array')
        for row in rows:
            c.fields(row, ('actor', 'operation', 'validity_window'))
            actor, op = key_ref(row['actor']), c.text(row['operation'])
            c.need(op in ACTIONS, 'unknown MAP operation')
            interval = c.project(row['validity_window'], 'time-range', True)
            self.grants.setdefault((actor, op), []).append(interval)

    def permitted(self, actor, op, at):
        # A supplied grant list is exhaustive for the scoped operations.
        if 'grants' not in self.policy:
            return 'UNVERIFIED'
        return comparison(any(start <= at < end for start, end in self.grants.get((actor, op), ())))

    def rotation(self, now, checks):
        policy, history = self.policy, self.history
        initial = key_ref(policy['initial_key']) if 'initial_key' in policy else None
        planned = schedule(policy.get('rotation'))
        checks['initial_key'] = 'MATCH' if initial else 'UNVERIFIED'
        if planned is not None and initial is not None:
            checks['predecessor'] = comparison(planned[0] == initial)
        checks['rotation'] = 'UNVERIFIED'
        if 'rotation' in history:
            event = history['rotation']
            actual = None
            if event is not None:
                c.fields(event, ('old', 'new', 'at'), ('actor',))
                actual = schedule({k: event[k] for k in ('old', 'new', 'at')})
                checks['rotation_time'] = comparison(actual[2] <= now)
                checks['rotate_permission'] = (self.permitted(key_ref(event['actor']), 'ROTATE', actual[2])
                                               if 'actor' in event else 'UNVERIFIED')
            if 'rotation' in policy:
                checks['rotation'] = comparison(actual == planned)
        return initial, planned

    def publication(self, target, assurance, imports, initial, planned, checks):
        event = self.history.get('publication', {})
        c.fields(event, (), ('actor', 'at', 'map_cbor_hex'))
        actor = key_ref(event['actor']) if 'actor' in event else None
        at = instant(event['at']) if 'at' in event else None
        checks['registered_by_evaluation'] = ('UNVERIFIED' if at is None else
                                              comparison(at <= target['evaluation_instant']))
        checks['publish_permission'] = checks['scheduled_publisher'] = 'UNVERIFIED'
        if actor is not None and at is not None:
            checks['publish_permission'] = self.permitted(actor, 'PUBLISH', at)
            if initial is not None and 'rotation' in self.policy:
                selected = planned[1] if planned and at >= planned[2] else initial
                checks['scheduled_publisher'] = comparison(actor == selected)
        checks['registered_map'] = checks['registered_scope'] = 'UNVERIFIED'
        if 'map_cbor_hex' in event:
            recorded = c.decode(c.project(event['map_cbor_hex'], 'bytes', True))
            commitments.typed(recorded, 'AssuranceR8', imports)
            checks['registered_scope'] = comparison(
                identity(recorded['header']) == target['map'] and recorded['issuer_ref'] == target['issuer_hex']
                and recorded['network_id'] == target['network_hex']
                and identity(recorded['log_backend_ref']) == target['source'])
            if assurance is not None:
                checks['registered_map'] = comparison(map_binding(recorded) == map_binding(c.decode(assurance)))
        return actor, at

    def revocations(self, target, actor, published, scoped):
        rows = self.history.get('revocations', [])
        c.need(type(rows) is list, 'revocations array')
        details = []
        for event in rows:
            c.fields(event, (), ('actor', 'at', 'key', 'map', 'impact'))
            c.need(('key' in event) != ('map' in event), 'one revocation subject required')
            at = instant(event['at']) if 'at' in event else None
            signer = key_ref(event['actor']) if 'actor' in event else None
            permission = self.permitted(signer, 'REVOKE', at) if signer and at is not None else 'UNVERIFIED'
            item = dict(permission=permission, time=comparison(at <= target['evaluation_instant'])
                        if at is not None else 'UNVERIFIED')
            kind = 'key' if 'key' in event else 'map'
            if kind == 'key':
                subject = key_ref(event['key'])
                impact = c.text(event.get('impact', 'UNKNOWN'))
                c.need(impact in ('PROSPECTIVE', 'UNKNOWN'), 'key impact')
            else:
                c.need('impact' not in event, 'impact only for keys')
                item['version'] = comparison(scope_value('map', event['map']) == target['map'])
            validity = summarize(item)
            # Do not apply a purported revocation whose authority has not been established.
            effect = 'UNVERIFIED'
            if validity == 'MATCH' and scoped:
                if kind == 'map':
                    effect = 'REJECT'
                elif actor is not None and subject != actor:
                    effect = 'MATCH'
                elif published is not None and actor is not None:
                    if at <= published:
                        effect = 'REJECT'
                    elif impact == 'PROSPECTIVE':
                        effect = 'MATCH'
            details.append(dict(kind=kind, at=at, checks=item, evidence=validity, effect=effect))
        return details

    def inspect(self, target, assurance, imports):
        checks = {}
        result = dict(checks=checks, signature='NOT_VERIFIED', log_finality='NOT_VERIFIED',
                      registry_write=False, authorization_granted=False)
        try:
            checks['policy_scope'] = scope_check(self.policy, target)
            checks['history_scope'] = scope_check(self.history, target)
            covered = c.project(self.policy.get('history_complete', False), 'bool', True)
            checks['coverage'] = 'MATCH' if covered and 'revocations' in self.history else 'UNVERIFIED'
            if self.log is not None:
                log = result['log'] = self.log.inspect(target, assurance, imports, self.history)
                checks['log'] = log['status']
                if log['status'] != 'MATCH':
                    checks['coverage'] = 'UNVERIFIED'
            initial, change = self.rotation(target['evaluation_instant'], checks)
            actor, at = self.publication(target, assurance, imports, initial, change, checks)
            result.update(publisher=actor, registered_at=at)
            scoped = checks['policy_scope'] == checks['history_scope'] == 'MATCH'
            items = result['revocations'] = self.revocations(target, actor, at, scoped)
            if items:
                checks['revocation_evidence'] = summarize({i: row['evidence'] for i, row in enumerate(items)})
            # Operation authority is separate from effects on a proposed use.
            if self.log is not None:
                result['operation_evidence'] = summarize(checks)
            for kind, field in [('key', 'key_at_registration'), ('map', 'version_at_evaluation')]:
                effects = {i: row['effect'] for i, row in enumerate(items) if row['kind'] == kind}
                coverage = checks['coverage']
                if not scoped or (kind == 'key' and (actor is None or at is None)):
                    coverage = 'UNVERIFIED'
                checks[field] = summarize(dict(effects, coverage=coverage))
        except (c.CodecError, KeyError, TypeError, IndexError, RecursionError) as error:
            return dict(result, status='REJECT', reason='INVALID_PUBLICATION_MATERIAL', error=str(error))
        return dict(result, status=summarize(checks))
