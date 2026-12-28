# SPDX-License-Identifier: Apache-2.0
"""Single-receipt rebuild experiment. The harness independently selects the evidence."""
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import runpy
import sqlite3
import tempfile

from tools.verification_profile import codec as c


trial = runpy.run_path(str(Path(__file__).with_name('recovery_entry_trial.py')))
RecoveryTrial, prefix = trial['RecoveryTrial'], trial['prefix']


class Archive:
    """Separate test recorder. Completeness requires the independently supplied inventory."""
    def __init__(self, path, *, create_for=None):
        self.path = Path(path).resolve()
        if create_for is not None:
            os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with closing(sqlite3.connect(self.path)) as db:
                db.execute('CREATE TABLE scope(origin BLOB)')
                db.execute('CREATE TABLE proposals(g INTEGER PRIMARY KEY, proposal BLOB NOT NULL)')
                db.execute('INSERT INTO scope VALUES(?)', (create_for,))
                db.commit()

    @contextmanager
    def locked(self, origin):
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True,
                                     isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            c.need(db.execute('SELECT origin FROM scope').fetchall() == [(origin,)], 'wrong archive scope')
            rows = db.execute('SELECT * FROM proposals ORDER BY g').fetchall()
            c.need(all(g == i for i, (g, _) in enumerate(rows, 1)), 'archive gap')
            yield db, tuple(raw for _, raw in rows)
            db.commit()

    def record(self, origin, generation, proposal):
        # Called before dispatch, while the entry holds the test journal lock.
        with self.locked(origin) as (db, rows):
            c.need(generation == len(rows) + 1, 'archive generation')
            db.execute('INSERT INTO proposals VALUES(?,?)', (generation, proposal))
            c.need(db.execute('SELECT proposal FROM proposals WHERE g=?', (generation,)).fetchall()
                   == [(proposal,)], 'archive write failed')


@dataclass(frozen=True)
class Evidence:
    """Independent closed positions. None means no assurance about unregistered proposals."""
    origin: bytes
    journal: tuple
    events: tuple
    state: bytes
    inventory: tuple | None = None
    layout: bytes | None = None

    def check(self, entry, log, reference):
        c.need(self.origin == entry.origin, 'wrong reconstruction scope')
        c.need(self.events == prefix(reference) and self.state == reference['state'], 'wrong FM position')
        c.need(tuple(log.records[:len(self.journal)]) == self.journal, 'journal rollback or conflict')


def rebuild(destination, backend, config, initial, reference, evidence, *, hook=lambda point: None):
    """No old projection argument. Never publish a partial file or replace another file."""
    destination = Path(destination).absolute()
    c.need(not os.path.lexists(destination), 'destination already exists')
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        temp = Path(scratch) / 'candidate'
        entry = RecoveryTrial(temp, backend, config, initial, create=True, replacement=True)
        with entry._locked() as (db, log):
            evidence.check(entry, log, reference)
            # Later records cannot be used to fill missing information at an earlier cut.
            history = type(log)(c.decode(backend.manifest))
            for pos, raw in enumerate(evidence.journal, 1):
                history.apply(pos, c.decode(raw))
                history.records.append(raw)
            intents, facts, events = entry._check(db, history, reference, rebuilding=True,
                                                 inventory=evidence.inventory)
            for i, raw, _ in intents:
                db.execute('INSERT INTO intents VALUES(?,?,?)',
                           (i, raw, facts[i-1] if i <= len(facts) else None))
            hook('AFTER_INTENTS')
            db.execute('UPDATE projection SET seq=?,state=?,seen=?,staged=?,done=?',
                       (len(events), reference['state'], c.encode(history.records), len(intents), len(facts)))
            entry._check(db, history, reference)
            current = history.records == log.records
        hook('BEFORE_PUBLICATION')
        os.link(temp, destination)
    return dict(status='REBUILT' if current else 'HISTORICAL', checkpoint=len(events),
                log_position=len(evidence.journal), known_pending=len(intents)-len(facts),
                inventory_supplied=evidence.inventory is not None, writable=False)


def activate(entry, reference, evidence, archive, *, current=None, hook=lambda point: None):
    """Backend-only fixture. Keep all three test locks until the handover record commits."""
    with closing(sqlite3.connect(entry.path.as_uri() + '?mode=rw', uri=True,
                                 isolation_level=None)) as db:
        db.execute('BEGIN IMMEDIATE')
        instance = entry._entry(db)
        c.need(instance and evidence.inventory is not None and archive is not None, 'coverage required')
        with ExitStack() as locks, entry.backend._transaction() as (log, append):
            evidence.check(entry, log, reference)
            through = len(evidence.journal)
            if log.active_entry is None:
                c.need(len(log.records) == through, 'changed journal position')
            else:
                c.need(log.active_entry == instance and len(log.records) == through + 1
                       and c.decode(log.records[-1])['op'] == 'ENABLE_ENTRY', 'not retired or already replaced')
            if log.retention is not None:
                c.need(evidence.layout == getattr(archive, 'layout', None) and evidence.layout,
                       'wrong approved layout')
                c.need(log.retention in (archive.original_layout, archive.layout), 'different original layout')
            _, rows = locks.enter_context(archive.locked(entry.origin))
            c.need(rows == evidence.inventory, 'archive changed or incomplete')
            intents, facts, _ = entry._check(db, log, reference)
            c.need(tuple(raw for _, raw, _ in intents) == rows, 'different proposal inventory')
            c.need(len(intents) == len(facts) and all(f is not None for _, _, f in intents),
                   'unresolved or unreconciled proposal')
            seen, = db.execute('SELECT seen FROM projection').fetchone()
            c.need(tuple(c.decode(seen)) == evidence.journal, 'projection not at requested position')
            # The deployment fixture independently supplies its current accepted cut under lock.
            # A saved historical cut alone cannot authorize takeover, even if both stores rolled back.
            authority = entry.backend.authority(log)
            if authority is None:
                c.need(callable(current) and current() == evidence, 'no matching current evidence')
            else:
                check = locks.enter_context(authority.guard('ENABLE', evidence))
            if log.active_entry == instance:
                return 'REPLAY'
            switch = dict(op='ENABLE_ENTRY', receipt=entry.receipt, through=through, entry=instance)
            if log.retention is not None:
                switch['layout'] = evidence.layout
            append(switch)
            hook('BEFORE_ENABLE_COMMIT')
            if authority is not None:
                check()
        hook('AFTER_ENABLE_COMMIT')
        return 'ENABLED'
