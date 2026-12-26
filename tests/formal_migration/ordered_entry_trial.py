# SPDX-License-Identifier: Apache-2.0
"""Offline trial only. One serialized test backend, explicit routes and trusted final writes."""
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3

from tools.verification_profile import codec as c


def labels(values):
    c.need(type(values) is list and values and all(c.text(v) for v in values), 'missing scope')
    c.need(len(set(values)) == len(values), 'duplicate scope label')
    return frozenset(values)


@dataclass(frozen=True)
class Coverage:
    status: str
    missing: tuple
    pending: tuple
    effects: tuple
    ticket: bytes = b''


class _Replay:
    """Derive the required writers from the independent route table, never from observed traffic."""
    def __init__(self, manifest):
        c.fields(manifest, ('stream', 'routes'), ('deployment',))
        self.deployment = None
        if 'deployment' in manifest:
            self.deployment = c.text(manifest['deployment'])
            c.need(self.deployment, 'empty recognition deployment')
        self.stream = c.text(manifest['stream'])
        c.need(self.stream and type(manifest['routes']) is dict and manifest['routes'], 'empty stream')
        self.routes = manifest['routes']
        self.writers = {}
        resources = {}
        for receipt, route in self.routes.items():
            c.need(c.text(receipt), 'receipt')
            c.fields(route, ('slots', 'funds', 'writers'))
            self.writers[receipt] = labels(route['writers'])
            resources[receipt] = {(name, item) for name in ('slots', 'funds') for item in labels(route[name])}
        self.related = {r: {other for other in resources if resources[other] & resources[r]} for r in resources}
        self.records = []
        self.retention = None
        self.active_entry = b''  # original test entry, then None while retired

        self.pre_exclusions = set()
        self.excluded_generations = set()
        self.excluded_boundaries = set()
        self.proposals = {}
        self.latest = {}
        self.outcomes = {}
        self.seals = {}
        self.revision = dict.fromkeys(self.routes, 0)
        self.permissions = dict.fromkeys(self.routes, 0)
        self.effects = {r: [] for r in self.routes}
        self.committed = {}

    def require_entry(self, entry):
        c.need(type(entry) is bytes and self.active_entry == entry, 'inactive submission entry')

    def required(self, receipt):
        return set().union(*(self.writers[r] for r in self.related[receipt]))

    def coverage(self, receipt, phase, through, expected, binding):
        c.uint(through)
        c.need(phase in ('FINALIZE', 'SETTLE') and receipt in self.routes, 'unknown boundary')
        c.need((receipt, phase) not in self.committed, 'boundary already committed')
        if phase == 'SETTLE':
            c.need((receipt, 'FINALIZE') in self.committed, 'terminal not committed')
            c.need(through >= self.committed[receipt, 'FINALIZE']['through'], 'boundary rollback')
        related = self.related[receipt]
        missing = []
        for writer in sorted(self.required(receipt)):
            seal = self.seals.get((receipt, phase, writer))
            if not seal or seal[0] < through or seal[1] != self.permissions[receipt]:
                missing.append(writer)
        pending = tuple(pos for pos, row in self.proposals.items()
                        if row['receipt'] in related and pos not in self.outcomes)
        effects = tuple(self.effects[receipt])
        if missing or pending:
            return Coverage('WAIT', tuple(missing), pending, effects)
        if expected != effects:
            return Coverage('REPLAY_REQUIRED', (), (), effects)
        ticket = c.encode(dict(stream=self.stream, receipt=receipt, phase=phase, through=through,
                               revision=self.revision[receipt], effects=list(effects), binding=binding))
        return Coverage('COVERED', (), (), effects, ticket)

    def apply(self, pos, row):
        op, receipt = row['op'], row['receipt']
        c.need(receipt in self.routes, 'unknown receipt')
        if op == 'RETENTION':
            c.need(pos == 1 and len(self.routes) == 1 and type(row['layout']) is bytes,
                   'retention must be configured at the start')
            self.retention = row['layout']
        elif op == 'RETIRE_ENTRY':
            c.need(len(self.routes) == 1 and self.active_entry == b'', 'original entry not active')
            self.active_entry = None
        elif op == 'ENABLE_ENTRY':
            c.need(self.active_entry is None and row['through'] == pos - 1
                   and type(row['entry']) is bytes and row['entry']
                   and len(self.proposals) == len(self.outcomes), 'invalid entry handover')
            if self.retention is not None:
                c.need(type(row['layout']) is bytes, 'missing successor layout')
                self.retention = row['layout']
            self.active_entry = row['entry']
        elif op == 'PRE_EXCLUDED':
            # Backend fixture only. An absent request has no registration position.
            proposal = row['proposal']
            c.need(proposal['receipt'] == receipt, 'wrong exclusion receipt')
            if proposal['op'] == 'REGISTER':
                c.fields(proposal, ('op', 'receipt', 'writer', 'key', 'generation', 'request', 'at'))
                c.need(c.text(proposal['writer']) and c.text(proposal['key']) and
                       type(proposal['request']) is bytes and proposal['request'], 'missing binding')
                c.uint(proposal['at'])
                key = receipt, proposal['key']
                generation = c.uint(proposal['generation'])
                last = self.latest.get(key)
                if last:
                    c.need(self.outcomes.get(last) == 'EXCLUDED'
                           and self.proposals[last]['generation'] < proposal['generation'],
                           'already registered')
                c.need(generation and (key, generation) not in self.excluded_generations,
                       'conflicting pre-exclusion')
                self.excluded_generations.add((key, generation))
            else:
                c.fields(proposal, ('op', 'receipt', 'phase', 'through', 'binding', 'ticket'))
                phase = proposal['phase']
                c.need(proposal['op'] == 'BOUNDARY' and phase in ('FINALIZE', 'SETTLE')
                       and (receipt, phase) not in self.committed, 'invalid or committed boundary')
                bound = c.decode(proposal['binding'])
                c.fields(bound, ('base', 'generation', 'request'))
                c.need(c.uint(bound['generation']) and type(bound['request']) is bytes and bound['request'],
                       'missing boundary proposal identity')
                ticket = c.decode(proposal['ticket'])
                c.need(ticket['stream'] == self.stream and ticket['receipt'] == receipt
                       and ticket['phase'] == phase and ticket['binding'] == proposal['binding']
                       and ticket['through'] == c.uint(proposal['through']), 'different boundary binding')
                identity = receipt, phase, proposal['binding']
                c.need(identity not in self.excluded_boundaries, 'conflicting pre-exclusion')
                self.excluded_boundaries.add(identity)
            self.pre_exclusions.add(c.encode(proposal))
        elif op == 'REGISTER':
            c.need(self.active_entry is not None, 'entry retired')
            writer, at = row['writer'], row['at']
            c.uint(at)
            c.uint(row['generation'])
            c.need(writer in self.writers[receipt], 'writer not authorized')
            c.need(type(row['request']) is bytes and row['request'] and c.text(row['key']), 'request binding')
            c.need((receipt, 'FINALIZE') not in self.committed, 'receipt already closed')
            key = receipt, row['key']
            last = self.latest.get(key)
            if last:
                c.need(self.outcomes.get(last) == 'EXCLUDED', 'unresolved or already applied')
            c.need((key, row['generation']) not in self.excluded_generations, 'excluded before registration')
            prior_generation = self.proposals[last]['generation'] if last else 0
            c.need(row['generation'] > prior_generation, 'wrong generation')
            for (target, _, author), (through, _) in self.seals.items():
                if receipt in self.related[target] and writer == author:
                    c.need(at > through, 'past writer seal')
            for (target, _), boundary in self.committed.items():
                if receipt in self.related[target]:
                    c.need(at > boundary['through'], 'past committed boundary')
            self.proposals[pos] = row
            self.latest[key] = pos
        elif op in ('APPLIED', 'EXCLUDED'):
            start = row['start']
            c.uint(start)
            proposal = self.proposals.get(start)
            c.need(proposal and proposal['receipt'] == receipt, 'unknown proposal')
            c.need(start not in self.outcomes, 'conflicting final outcome')
            if op == 'APPLIED':
                c.need(proposal['writer'] in self.writers[receipt], 'writer no longer authorized')
            self.outcomes[start] = op
        elif op == 'WRITERS':
            self.writers[receipt] = labels(row['writers'])
            for target in self.related[receipt]:
                self.permissions[target] = pos
        elif op == 'SEAL':
            phase, writer, through = row['phase'], row['writer'], row['through']
            c.uint(through)
            c.need(phase in ('FINALIZE', 'SETTLE') and writer in self.required(receipt), 'invalid seal')
            if phase == 'SETTLE':
                c.need((receipt, 'FINALIZE') in self.committed, 'terminal not committed')
            key = receipt, phase, writer
            c.need(key not in self.seals or through >= self.seals[key][0], 'seal rollback')
            self.seals[key] = through, self.permissions[receipt]
        elif op == 'BOUNDARY':
            c.need(self.active_entry is not None, 'entry retired')
            phase = row['phase']
            c.need((receipt, phase) not in self.committed, 'boundary already committed')
            c.need((receipt, phase, row['binding']) not in self.excluded_boundaries,
                   'excluded before boundary')
            coverage = self.coverage(receipt, phase, row['through'], tuple(self.effects[receipt]), row['binding'])
            c.need(coverage.status == 'COVERED' and row['ticket'] == coverage.ticket, 'recheck boundary')
            self.committed[receipt, phase] = row
        else:
            raise c.CodecError('unknown event')
        targets = {receipt} if op == 'SEAL' else self.related[receipt]
        for target in targets:
            self.revision[target] = pos
            if op in ('APPLIED', 'BOUNDARY'):
                self.effects[target].append(c.encode([pos, self.proposals[row['start']] if op == 'APPLIED'
                                                      else dict(receipt=receipt, phase=row['phase'], through=row['through'],
                                                                binding=row['binding'])]))


class OrderedLog:
    """SQLite COMMIT stands for a final test record. No RPC, clock, consensus or live writes."""
    def __init__(self, path, manifest, *, create=False, recognition=None):
        self.recognition = recognition
        self.path = Path(path)
        self.manifest = c.encode(manifest)
        _Replay(c.decode(self.manifest))
        if create:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(sqlite3.connect(self.path)) as db:
                db.execute('CREATE TABLE control(manifest BLOB, last INTEGER)')
                db.execute('CREATE TABLE journal(pos INTEGER PRIMARY KEY, entry BLOB NOT NULL)')
                db.execute('INSERT INTO control VALUES(?,0)', (self.manifest,))
                db.commit()

    @contextmanager
    def _transaction(self):
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=rw', uri=True,
                                     isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            state = _Replay(c.decode(self.manifest))
            rows = db.execute('SELECT pos,entry FROM journal ORDER BY pos').fetchall()
            c.need(db.execute('SELECT manifest,last FROM control').fetchall() == [(self.manifest, len(rows))],
                   'different scope or missing log records')
            for pos, (sequence, raw) in enumerate(rows, 1):
                c.need(sequence == pos, 'gap in ordered log')
                state.apply(pos, c.decode(raw))
                state.records.append(raw)

            def append(row):
                pos = len(rows) + 1
                raw = c.encode(row)
                state.apply(pos, c.decode(raw))
                db.execute('INSERT INTO journal VALUES(?,?)', (pos, raw))
                db.execute('UPDATE control SET last=?', (pos,))
                c.need(db.execute('SELECT entry FROM journal WHERE pos=?', (pos,)).fetchall() == [(raw,)]
                       and db.execute('SELECT last FROM control').fetchall() == [(pos,)], 'incomplete write')
                return pos

            yield state, append
            db.commit()

    def authority(self, state):
        # Unmarked manifests retain the historical external-premise experiment.
        if state.deployment is None:
            c.need(self.recognition is None, 'deployment not configured')
            return None
        c.need(self.recognition is not None and self.recognition.deployment == state.deployment,
               'missing or wrong recognition deployment')
        return self.recognition

    def configure_retention(self, layout):
        with self._transaction() as (state, append):
            append(dict(op='RETENTION', receipt=next(iter(state.routes)), layout=layout))

    @contextmanager
    def _dispatch(self, entry, archive, row, reference):
        # Keep the retained copies locked through the actual ordered commit.
        with ExitStack() as locks, self._transaction() as (state, append):
            state.require_entry(entry)
            authority = self.authority(state)
            c.need(authority is None or state.retention is not None, 'missing retention scope')
            c.need(getattr(archive, 'layout', None) == state.retention, 'wrong retention layout')
            if state.retention is not None:
                _, rows = locks.enter_context(archive.locked(archive.origin))
                g = row['generation'] if row['op'] == 'REGISTER' else c.decode(row['binding'])['generation']
                c.need(0 < c.uint(g) <= len(rows) and rows[g-1] == c.encode(row), 'not retained')
                if authority is not None:
                    check = locks.enter_context(authority.writing(state, reference, archive, rows))
            yield state, append
            if authority is not None:
                check()

    def retire_original(self):
        """Backend fixture for a single takeover. Dispositions of old proposals remain possible."""
        with self._transaction() as (state, append):
            c.need(len(state.routes) == 1, 'single recovery stream only')
            if state.active_entry is not None:
                append(dict(op='RETIRE_ENTRY', receipt=next(iter(state.routes))))

    def register(self, receipt, writer, key, generation, request, at, *, entry=b'', archive=None, reference=None):
        row = dict(op='REGISTER', receipt=receipt, writer=writer, key=key, generation=generation,
                   request=request, at=at)
        with self._dispatch(entry, archive, row, reference) as (state, append):
            last = state.latest.get((receipt, key))
            if last and c.encode(state.proposals[last]) == c.encode(row):
                pos = last
            else:
                pos = append(row)
            return c.encode(dict(stream=state.stream, position=pos, proposal=row))

    def exclude_before_registration(self, identity):
        """Backend-only final decision for the exact independently specified unregistered proposal."""
        with self._transaction() as (state, append):
            token = c.decode(identity)
            c.fields(token, ('stream', 'proposal'))
            c.need(token['stream'] == state.stream, 'wrong exclusion stream')
            proposal = token['proposal']
            if c.encode(proposal) not in state.pre_exclusions:
                append(dict(op='PRE_EXCLUDED', receipt=proposal['receipt'], proposal=proposal))
            return 'EXCLUDED'

    def resolve(self, handle):
        """Independent read of the outcome, without accepting a client conclusion."""
        return self._outcome(handle, None)

    def finalize_proposal(self, handle, outcome):
        """Backend-only fixture for the final disposition, not a requester operation."""
        c.need(outcome in ('APPLIED', 'EXCLUDED'), 'invalid resolution')
        return self._outcome(handle, outcome)

    def _outcome(self, handle, outcome):
        with self._transaction() as (state, append):
            token = c.decode(handle)
            pos = token['position']
            c.uint(pos)
            record = state.proposals.get(pos)
            if not record or handle != c.encode(dict(stream=state.stream, position=pos, proposal=record)):
                c.need(outcome is None, 'wrong proposal binding')
                return 'UNKNOWN'
            previous = state.outcomes.get(pos)
            if outcome is None:
                return previous or 'PENDING'
            if previous:
                c.need(previous == outcome, 'conflicting final outcome')
                return previous
            append(dict(op=outcome, receipt=record['receipt'], start=pos))
            return outcome

    def change_writers(self, receipt, writers):
        with self._transaction() as (_, append):
            append(dict(op='WRITERS', receipt=receipt, writers=writers))

    def seal(self, receipt, phase, writer, through):
        with self._transaction() as (_, append):
            append(dict(op='SEAL', receipt=receipt, phase=phase, writer=writer, through=through))

    def check(self, receipt, phase, through, expected, binding=b''):
        c.need(type(binding) is bytes, 'boundary input')
        with self._transaction() as (state, _):
            return state.coverage(receipt, phase, through, expected, binding)

    def commit(self, ticket, *, entry=b'', archive=None, reference=None):
        """Recompute the scoped cut inside the same transaction that records the test boundary."""
        data = c.decode(ticket)
        receipt, phase = data['receipt'], data['phase']
        row = dict(op='BOUNDARY', receipt=receipt, phase=phase, through=data['through'],
                   binding=data['binding'], ticket=ticket)
        with self._dispatch(entry, archive, row, reference) as (state, append):
            old = state.committed.get((receipt, phase))
            if old:
                c.need(old['ticket'] == ticket, 'different boundary')
                return 'REPLAY'
            append(row)
            return 'COMMITTED'
