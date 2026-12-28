# SPDX-License-Identifier: Apache-2.0
"""Crash trial. One serialized receipt, independent FM reference and local test journal."""
from contextlib import ExitStack, closing, contextmanager
import os
from pathlib import Path
import runpy
import sqlite3

from tools.formal_migration import s2_evidence, s3_authority as s3
from tools.verification_profile import codec as c


prefix = runpy.run_path(str(Path(__file__).with_name('transition_entry_trial.py')))['prefix']
PHASES = {'S3_FINALIZE': 'FINALIZE', 'S3_SETTLE': 'SETTLE'}


def binding(events, raw, generation):
    return c.encode(dict(base=[list(row) for row in events], request=raw, generation=generation))


class RecoveryTrial:
    """The harness selects both databases and supplies the original checkpoint independently."""
    def __init__(self, path, backend, config, initial, *, create=False, hook=lambda point: None,
                 archive=None, replacement=False):
        self.path = Path(path).resolve()
        self.backend = backend
        self.config = config
        self.initial = initial
        self.hook = hook
        self.archive = archive
        routes = c.decode(backend.manifest)['routes']
        c.need(len(routes) == 1, 'one receipt per recovery stream')
        self.receipt = next(iter(routes))
        self.base = prefix(initial)
        self.origin = c.encode(dict(path=str(backend.path.resolve()), manifest=backend.manifest,
                                    base=[list(row) for row in self.base], state=initial['state']))
        if create:
            s3.verify_snapshot(config, initial, initial['checkpoint'])
            c.need(self.base and self.receipt in c.decode(initial['state'])['tasks'], 'missing task')
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(sqlite3.connect(self.path)) as db:
                db.execute('CREATE TABLE instance(id BLOB)')
                db.execute('INSERT INTO instance VALUES(?)', (os.urandom(16) if replacement else b'',))
                db.execute('CREATE TABLE projection(origin BLOB, seq INTEGER, state BLOB, seen BLOB, staged INTEGER, done INTEGER)')
                db.execute('CREATE TABLE intents(generation INTEGER PRIMARY KEY, proposal BLOB, fact BLOB)')
                db.execute('INSERT INTO projection VALUES(?,?,?,?,0,0)',
                           (self.origin, len(self.base), initial['state'], c.encode([])))
                db.commit()

    @contextmanager
    def _locked(self):
        # The same lock order is used by staging and recovery. No dispatch on a recovery read.
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True,
                                     isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            with self.backend._transaction() as (log, _):
                yield db, log
                db.commit()

    def _entry(self, db):
        rows = db.execute('SELECT id FROM instance').fetchall()
        c.need(len(rows) == 1 and type(rows[0][0]) is bytes, 'missing local instance')
        tag = rows[0][0]
        return c.encode(dict(path=str(self.path), tag=tag)) if tag else b''

    def _check(self, db, log, reference, *, rebuilding=False, inventory=None):
        heads = db.execute('SELECT * FROM projection').fetchall()
        c.need(len(heads) == 1 and heads[0][0] == self.origin, 'different recovery context')
        _, seq, state, seen, staged, done = heads[0]
        old = c.decode(seen)
        c.need(type(old) is list and log.records[:len(old)] == old, 'backend rollback or conflict')
        intents = db.execute('SELECT generation,proposal,fact FROM intents ORDER BY generation').fetchall()
        c.need(staged == len(intents) and done == sum(f is not None for _, _, f in intents),
               'missing intent or receipt')
        events = prefix(reference)
        n = len(self.base)
        c.need(events[:n] == self.base and n <= seq <= len(events)
               and (rebuilding or len(events) <= seq + 1), 'FM rollback or gap')
        captures = s2_evidence.verify(self.config, reference, self.initial['checkpoint'],
                                      transition=s3.Ledger.transition,
                                      capture=tuple(range(n+1, len(events)+1))).get('captures', {})

        def at(position):
            return reference['state'] if position == len(events) else captures[position+1][0]

        c.need(at(n) == self.initial['state'] and at(seq) == state, 'local projection conflict')
        # A REGISTER can have a separate final record. BOUNDARY is already final.
        commits, outcomes, early = [], {}, set()
        for pos, raw in enumerate(log.records, 1):
            row = c.decode(raw)
            if row['op'] in ('REGISTER', 'BOUNDARY'):
                commits.append((pos, raw))
            elif row['op'] == 'PRE_EXCLUDED':
                commits.append((pos, c.encode(row['proposal'])))
                early.add(pos)
            elif row['op'] in ('APPLIED', 'EXCLUDED'):
                outcomes[row['start']] = (pos, row['op'])
        if rebuilding:
            c.need(not intents and seq == n and not old, 'expected a fresh projection')
            rows = inventory if inventory is not None else [raw for _, raw in commits]
            intents = [(generation, raw, None) for generation, raw in enumerate(rows, 1)]
        c.need(len(commits) <= len(intents) <= len(commits)+1, 'unmatched backend or intent')
        cursor = n
        facts = []
        previous_end = 0
        for g, (generation, proposal, saved) in enumerate(intents, 1):
            c.need(g == generation and (rebuilding or saved is not None or g == len(intents)), 'intent order')
            row = c.decode(proposal)
            boundary = row['op'] == 'BOUNDARY'
            if not boundary:
                c.need(row['op'] == 'REGISTER' and c.uint(row['generation']) == g, 'proposal generation')
            when = c.uint(row['through'] if boundary else row['at'])
            bound = row['binding'] if boundary else row['request']
            raw = c.decode(bound)['request']
            request = c.decode(raw)
            c.need(row['receipt'] == request['body']['receipt'].hex() == self.receipt
                   and bound == binding(events[:cursor], raw, generation), 'different request base')
            c.need((boundary and PHASES.get(request['op']) == row['phase'])
                   or (not boundary and request['op'] in ('QUERY', 'S3_RESULT')), 'operation mismatch')
            if g > len(commits):
                c.need(saved is None and len(events) == cursor, 'missing registered proposal')
                break  # Sending may have stopped on either side of the network boundary.
            start, observed = commits[g-1]
            c.need(start > previous_end and proposal == observed, 'different registered proposal')
            if start in early:
                end, outcome = start, 'EXCLUDED'
            elif boundary:
                end, outcome = start, 'APPLIED'
            else:
                end, outcome = outcomes.get(start, (None, None))
            if outcome is None or (outcome == 'APPLIED' and cursor == len(events)):
                c.need(saved is None and len(events) == cursor and g == len(intents), 'missing confirmation')
                break
            if outcome == 'APPLIED':
                c.need(events[cursor] == (cursor+1, when, raw), 'wrong FM confirmation')
                c.need(at(cursor) != at(cursor+1), 'no effect for confirmed write')
                cursor += 1
            previous_end = end
            fact = c.encode(dict(generation=g, start=start, end=end, outcome=outcome,
                                 validated_at=when, checkpoint=cursor))
            if saved is not None:
                c.need(saved == fact and end <= len(old), 'stored receipt conflict')
            facts.append(fact)
        c.need(cursor == len(events) and seq == (c.decode(facts[done-1])['checkpoint'] if done else n),
               'unmatched FM position')
        return intents, facts, events

    def _retained(self, db, log, *, restore=False):
        layout = getattr(self.archive, 'layout', None)
        if log.retention is not None or layout is not None:
            # A replacement may reconcile before takeover, but cannot dispatch.
            candidate = (restore and log.active_entry is None and self._entry(db)
                         and getattr(self.archive, 'original_layout', None) == log.retention)
            c.need(log.retention is not None and (layout == log.retention or candidate),
                   'wrong retention layout')
            if not self._entry(db):
                c.need(self.archive.owner == str(self.path), 'wrong original entry')
        if self.archive is None:
            return
        local = tuple(row[0] for row in db.execute('SELECT proposal FROM intents ORDER BY generation'))
        if log.retention is not None and restore:
            rows = self.archive.observed(self.origin)
        else:
            with self.archive.locked(self.origin) as (_, rows):
                pass
        c.need(rows[:len(local)] == local, 'retention prefix conflict')
        if len(rows) == len(local):
            return
        c.need(restore and len(rows) == len(local)+1, 'reconcile retained proposal')
        # Import only an uncommitted intent. _check validates the binding before commit.
        n = len(rows)
        c.need(db.execute('SELECT staged,done FROM projection').fetchall() == [(n-1, n-1)],
               'unexpected local generation')
        db.execute('INSERT INTO intents VALUES(?,?,NULL)', (n, rows[-1]))
        db.execute('UPDATE projection SET staged=?', (n,))

    def submit(self, reference, request, now, writer, key):
        """One explicit new request. An ambiguous dispatch must be reconciled, never auto-retried."""
        with ExitStack() as locks, self._locked() as (db, log):
            entry = self._entry(db)
            log.require_entry(entry)
            authority = self.backend.authority(log)
            self._retained(db, log)
            intents, _, events = self._check(db, log, reference)
            c.need(not intents or intents[-1][2] is not None, 'reconcile outstanding proposal')
            c.need(request['body']['receipt'].hex() == self.receipt, 'wrong receipt')
            generation = len(intents) + 1
            op = request['op']
            c.need(op in (*PHASES, 'QUERY', 'S3_RESULT'), 'unsupported crash trial')
            nxt, _, when = s3.Ledger.transition(self.config, c.decode(reference['state']),
                                                request, now, reference['events'])
            c.need(c.encode(nxt) != reference['state'], 'no new write')
            bound = binding(events, c.encode(request), generation)
            if op in PHASES:
                phase = PHASES[op]
                # All prior effects for this one receipt were matched to the FM trace above.
                checked = log.coverage(self.receipt, phase, when, tuple(log.effects[self.receipt]), bound)
                c.need(checked.status == 'COVERED', 'boundary not covered')
                row = dict(op='BOUNDARY', receipt=self.receipt, phase=phase, through=when,
                           binding=bound, ticket=checked.ticket)
            else:
                c.need(writer in log.writers[self.receipt] and c.text(key), 'invalid writer or key')
                row = dict(op='REGISTER', receipt=self.receipt, writer=writer, key=key,
                           generation=generation, request=bound, at=when)
                log.apply(len(log.records)+1, row)  # preflight on the disposable replay only
            if authority is not None:
                previous = tuple(raw for _, raw, _ in intents)
                locks.enter_context(authority.writing(log, reference, self.archive, previous))
            db.execute('INSERT INTO intents VALUES(?,?,NULL)', (generation, c.encode(row)))
            db.execute('UPDATE projection SET seen=?,staged=?', (c.encode(log.records), generation))
            c.need(db.execute('SELECT * FROM intents ORDER BY generation').fetchall() ==
                   intents + [(generation, c.encode(row), None)]
                   and db.execute('SELECT seen,staged FROM projection').fetchall() ==
                   [(c.encode(log.records), generation)], 'incomplete staging')
            if self.archive is not None:
                self.archive.record(self.origin, generation, c.encode(row))
                self.hook('RETAINED')
        self.hook('STAGED')
        if op in PHASES:
            token = self.backend.commit(checked.ticket, entry=entry, archive=self.archive, reference=reference)
        else:
            token = self.backend.register(self.receipt, writer, key, generation, bound, when, entry=entry, archive=self.archive, reference=reference)
        self.hook('DISPATCHED')
        return token

    def recover(self, reference):
        """Read the selected journal and FM trace. Publish no new permission or payment."""
        with ExitStack() as locks, self._locked() as (db, log):
            self._retained(db, log, restore=True)
            intents, facts, events = self._check(db, log, reference)
            pending = len(facts) != len(intents)
            new = bool(facts and intents[len(facts)-1][2] is None)
            # Retain WAIT observations even in an outage. A new effect or a final
            # exclusion must not clear the old obligation without current evidence.
            if new and log.deployment is not None:
                rows = tuple(raw for _, raw, _ in intents)
                authority = self.backend.authority(log)
                check = locks.enter_context(authority.writing(log, reference, self.archive, rows))
            db.execute('UPDATE projection SET seq=?,state=?,seen=?,done=?',
                       (len(events), reference['state'], c.encode(log.records), len(facts)))
            self.hook('PROJECTION_WRITTEN')
            if new:
                db.execute('UPDATE intents SET fact=? WHERE generation=? AND fact IS NULL',
                           (facts[-1], len(facts)))
            expected = [(i, p, facts[i-1] if i <= len(facts) else None) for i, p, _ in intents]
            c.need(db.execute('SELECT * FROM intents ORDER BY generation').fetchall() == expected
                   and db.execute('SELECT * FROM projection').fetchall() ==
                   [(self.origin, len(events), reference['state'], c.encode(log.records), len(intents), len(facts))],
                   'incomplete recovery write')
            self.hook('BEFORE_COMMIT')
            if new and log.deployment is not None:
                check()
        self.hook('AFTER_COMMIT')
        status = 'WAIT' if pending else ('RECOVERED' if new else 'REPLAY')
        return dict(status=status, checkpoint=len(events), pending=pending,
                    authorization_granted=False, production_admission=False,
                    **({'last': c.decode(facts[-1])} if facts and not pending else {}))
