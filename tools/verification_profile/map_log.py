# SPDX-License-Identifier: Apache-2.0
"""Read-only local MAP log adapter. The caller supplies both full checkpoint cuts."""
from collections import Counter

from tools.verification_profile import codec as c, commitments, registration
from tools.verification_profile.authorization_evidence import comparison, identity, summarize
from tools.verification_profile.map_publication import SCOPE, business_fields, instant, map_binding, scope_check

ADAPTER = 'aclt-test-map-log-v1'
NATIVE = ('acl.schema.r8-native-value@1', (1, 0, 0))


def record_value(operation, row, imports):
    """Match the actual operations, never the serialized MAP's recorded digests."""
    c.need(type(row) is dict, 'log record')
    if operation == 'PUBLISH' and 'map_cbor_hex' in row:
        value = c.decode(c.project(row['map_cbor_hex'], 'bytes', True))
        commitments.typed(value, 'AssuranceR8', imports)
        return c.encode(dict(row, map_cbor_hex=list(map_binding(value))))
    return c.encode(row)


def log_cut(cut, imports):
    c.fields(cut, ('id', 'entries'))
    c.need(c.text(cut['id']) and type(cut['entries']) is list, 'checkpoint')
    entries = []
    seen = set()
    for entry in cut['entries']:
        c.fields(entry, ('event', 'operation', 'record'))
        event = entry['event']
        commitments.typed(event, 'Event', imports)
        ref = event['event_ref']
        subject = event['subject_ref']
        c.need(ref and ref not in seen and event['event_kind'] == 'OTHER', 'local log event')
        c.need(subject['tag'] == 'OPAQUE_IMPORTED' and subject['id'] == ref.hex()
               and identity(subject['schema_ref']) == NATIVE, 'local event subject')
        c.need(event['parent_refs'] == ([entries[-1][0]] if entries else []), 'local log parent')
        seen.add(ref)
        op, row = entry['operation'], entry['record']
        c.need(op in ('PUBLISH', 'ROTATE', 'REVOKE'), 'log operation')
        entries.append((ref, business_fields(event), op, record_value(op, row, imports)))
    return entries


def prefix_status(previous, current, previous_id, current_id):
    if previous_id == current_id and len(previous) != len(current):
        return 'REJECT'
    return comparison(current[:len(previous)] == previous)


def native_payload(obj):
    c.need(identity(obj['schema_ref']) == NATIVE, 'local log payload schema')
    return c.decode(obj['canonical_bytes'])


def check_inclusions(frontier, entries, checkpoint):
    proofs = frontier['log_binding']['event_inclusion_proofs']
    results = []
    for event, obj in zip(frontier['event_records'], proofs, strict=True):
        proof = native_payload(obj)
        c.fields(proof, ('checkpoint', 'position', 'event_ref'))
        index = proof['position']
        c.uint(index)
        ref = event['event_ref']
        ok = (proof['checkpoint'] == checkpoint and index < len(entries)
              and proof['event_ref'] == ref == entries[index][0]
              and business_fields(event) == entries[index][1])
        results.append(dict(event_ref_hex=ref.hex(), position=index, status=comparison(ok)))
    return results


def history_checks(entries, history, imports, covered):
    """Match occurrences, including repeats. Do not select one record and discard the rest."""
    results, unmatched = {}, []
    groups = [('PUBLISH', 'publication'), ('ROTATE', 'rotation'), ('REVOKE', 'revocations')]
    for op, name in groups:
        rows = history.get(name, [] if op == 'REVOKE' else None)
        if op != 'REVOKE':
            rows = [] if rows is None else [rows]
        c.need(type(rows) is list, 'history records')
        remaining = Counter(record_value(op, row, imports) for row in rows)
        missing = False
        for position, (ref, _, kind, value) in enumerate(entries):
            if kind != op:
                continue
            if remaining[value]:
                remaining[value] -= 1
            else:
                missing = True
                unmatched.append(dict(position=position, event_ref_hex=ref.hex(), operation=op))
        if not history:
            results[name] = 'UNVERIFIED'
        elif missing:
            results[name] = 'REJECT'
        elif name not in history:
            results[name] = 'UNVERIFIED'
        elif any(remaining.values()):
            results[name] = 'REJECT' if covered else 'UNVERIFIED'
        else:
            results[name] = 'MATCH'
    return results, unmatched


class MapLogEvidence:
    def __init__(self, basis=None, frontier=None):
        self.basis = basis
        self.frontier = frontier

    def inspect(self, target, assurance, imports, history):
        result = dict(finality='NOT_VERIFIED', source_authentication='NOT_VERIFIED',
                      protocol_decision_emitted=False, production_admission=False)
        checks = result['checks'] = {}
        if self.basis is None:
            return dict(result, status='UNVERIFIED', reason='MISSING_LOG_BASIS')
        try:
            basis = c.decode(self.basis)
            c.fields(basis, (), ('adapter', 'scope', 'current', 'previous', 'test_finalized', 'covered_through'))
            if basis.get('adapter') != ADAPTER:
                return dict(result, status='UNVERIFIED', reason='UNSUPPORTED_LOG_ADAPTER')
            scope = basis.get('scope', {})
            c.fields(scope, (), SCOPE)
            checks['scope'] = scope_check(scope, target)
            if 'current' not in basis:
                checks['current'] = 'UNVERIFIED'
                return dict(result, status=summarize(checks))
            current = basis['current']
            entries = log_cut(current, imports)
            checks['current'] = comparison(current['id'] == target['checkpoint'])
            checks['test_finality'] = (comparison(c.project(basis['test_finalized'], 'bool', True))
                                       if 'test_finalized' in basis else 'UNVERIFIED')
            through = instant(basis['covered_through']) if 'covered_through' in basis else None
            result['covered_through'] = through
            covered = through is not None and through >= target['evaluation_instant']
            covered = covered and checks['scope'] == checks['current'] == 'MATCH'
            checks['coverage'] = 'MATCH' if covered else 'UNVERIFIED'
            checks['consistency'] = 'UNVERIFIED'
            if 'previous' in basis:
                old = basis['previous']
                previous = log_cut(old, imports)
                checks['consistency'] = prefix_status(previous, entries, old['id'], current['id'])
            result['records'], result['unmatched_events'] = history_checks(entries, history, imports, covered)
            checks['records'] = summarize(result['records'])
            if self.frontier is None:
                checks['frontier'] = 'UNVERIFIED'
                return dict(result, status=summarize(checks))
            frontier = c.decode(self.frontier)
            commitments.typed(frontier, 'ReferencesFrontier', imports)
            registration.check_frontier(frontier, imports)
            binding = frontier['log_binding']
            backend = identity(binding['backend_ref'])
            checks['backend'] = comparison(backend == target['source'])
            checks['map_backend'] = ('UNVERIFIED' if assurance is None else
                                     comparison(backend == identity(c.decode(assurance)['log_backend_ref'])))
            cp = native_payload(binding['finalized_checkpoint'])
            c.fields(cp, ('adapter', 'checkpoint', 'previous', 'count', 'frontier_id'))
            c.uint(cp['count'])
            checks['checkpoint'] = comparison(cp['adapter'] == ADAPTER and cp['checkpoint'] == current['id']
                                              and cp['count'] == len(entries)
                                              and cp['frontier_id'] == frontier['header']['id'])
            if 'previous' in basis:
                checks['previous'] = comparison(cp['previous'] == basis['previous']['id'])
            checks['full_cut'] = comparison(len(entries) == len(frontier['event_records'])
                                            and bool(entries) and frontier['frontier_event_ref'] == entries[-1][0])
            rows = result['events'] = check_inclusions(frontier, entries, current['id'])
            checks['inclusion'] = summarize({i: row['status'] for i, row in enumerate(rows)})
        except (c.CodecError, KeyError, TypeError, IndexError, RecursionError) as error:
            return dict(result, status='REJECT', reason='INVALID_LOG_MATERIAL', error=str(error))
        return dict(result, status=summarize(checks))
