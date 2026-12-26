# SPDX-License-Identifier: Apache-2.0
"""Isolated test projection for one MAP. No live registry, signing or admission API."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from tools.verification_profile import codec as c, commitments
from tools.verification_profile.authorization_evidence import AuthorizationEvidence
from tools.verification_profile.map_log import MapLogEvidence, log_cut
from tools.verification_profile.map_publication import PublicationEvidence


def _fault(stage):
    """Test seam. The writer never calls a client-supplied transition function."""


def _history(basis):
    # The confirmed log supplies operations; no submitted history or report is a write command.
    history = dict(basis['scope'], rotation=None, revocations=[])
    for entry in basis['current']['entries']:
        op, row = entry['operation'], entry['record']
        if op == 'PUBLISH':
            c.need('publication' not in history, 'multiple publications')
            history['publication'] = row
        elif op == 'ROTATE':
            c.need(history['rotation'] is None, 'multiple rotations')
            history['rotation'] = row
        else:
            c.need(op == 'REVOKE', 'unknown operation')
            history['revocations'].append(row)
    return json.dumps(history)


def _project(events):
    state = dict(processed=len(events), key_revocations=[], version_revoked=False)
    for raw in events:
        event = c.decode(raw)
        row = c.decode(event['record'])
        if event['operation'] == 'PUBLISH':
            state['published'] = dict(actor=row['actor'], at=row['at'])
        elif event['operation'] == 'ROTATE':
            state['rotation'] = row
        elif 'map' in row:
            state['version_revoked'] = True
        else:
            state['key_revocations'].append(row)
    return state


def apply_checkpoint(path, *, context, registration, assurance, policy, basis, frontier, create=False):
    """Revalidate raw inputs for every advance, retry or rebuild. Never read a cached grant."""
    result = dict(authorization_granted=False, production_admission=False, registry_write=False,
                  finality='NOT_VERIFIED', database='ISOLATED_TEST_ONLY')
    try:
        # Keep the byte inputs immutable between verification and projection.
        c.need(all(type(raw) is bytes for raw in (registration, assurance, basis, frontier)), 'expected CBOR bytes')
        envelope = c.decode(registration)
        imports = commitments.Imports(envelope['schema_lock'], envelope['schema_documents'], None)
        target = AuthorizationEvidence(context).target
        selected = c.decode(assurance)
        commitments.typed(selected, 'AssuranceR8', imports)
        c.need(selected['header']['schema_version'] == 1, 'MAP schema version')
        source = c.decode(basis)
        evidence = PublicationEvidence(policy, _history(source), MapLogEvidence(basis, frontier))
        inspected = evidence.inspect(target, assurance, imports)
        checks = inspected['checks']
        result['checks'] = checks
        if 'reason' in inspected:
            return dict(result, status='BLOCKED', reason=inspected['reason'])
        # Revocation effects on use are distinct from the authority to record those events.
        # An already revoked key cannot establish a valid publication at or after revocation.
        authority = inspected['operation_evidence']
        if authority != 'MATCH' or checks['log'] != 'MATCH' or checks['key_at_registration'] == 'REJECT':
            return dict(result, status='BLOCKED', reason='CHECKPOINT_OR_OPERATION_NOT_ACCEPTED')
        entries = log_cut(source['current'], imports)
        events = [c.encode(dict(event=event, operation=op, record=record)) for _, event, op, record in entries]
        scope = c.encode({key: source['scope'][key] for key in ('network_hex', 'issuer_hex', 'map', 'source')})
        current = source['current']['id']
        previous = source['previous']['id'], len(source['previous']['entries'])
        state = _project(events)
    except (ValueError, KeyError, TypeError, IndexError, RecursionError) as error:
        return dict(result, status='BLOCKED', reason='INVALID_INPUT', error=str(error))

    # Keep the SQL writer local to this validated input. There is no API for supplying
    # a computed state, a pre-normalized cut or a report marked MATCH.
    def commit_verified(database):
        # All comparisons and writes use a single serialized SQLite snapshot.
        with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=rw', uri=True,
                                     isolation_level=None)) as db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            if create:
                db.execute('CREATE TABLE map_events(pos INTEGER PRIMARY KEY, body BLOB NOT NULL)')
                db.execute('CREATE TABLE map_cuts(id TEXT PRIMARY KEY, processed INTEGER NOT NULL)')
                db.execute('CREATE TABLE map_head(single INTEGER PRIMARY KEY CHECK(single=1), scope BLOB NOT NULL,'
                           ' checkpoint TEXT NOT NULL, state BLOB NOT NULL)')
                size = 0
            else:
                head = db.execute('SELECT scope,checkpoint,state FROM map_head WHERE single=1').fetchone()
                c.need(head is not None and head[0] == scope, 'missing head or different MAP scope')
                rows = db.execute('SELECT pos,body FROM map_events ORDER BY pos').fetchall()
                size = len(rows)
                c.need(size <= len(events), 'checkpoint rollback')
                c.need(rows == list(enumerate(events[:size])), 'stored prefix differs from confirmed events')
                c.need(head[2] == c.encode(_project(events[:size])), 'local state differs from replay')
                tip = db.execute('SELECT id,processed FROM map_cuts ORDER BY rowid DESC LIMIT 1').fetchone()
                c.need(tip == (head[1], size), 'local checkpoint differs from stored position')
                if current == head[1]:
                    c.need(size == len(events), 'checkpoint reused for different content')
                    db.rollback()
                    return 'REPLAY', 0
                c.need(db.execute('SELECT 1 FROM map_cuts WHERE id=?', (current,)).fetchone() is None,
                       'checkpoint ID already used')
                c.need((head[1], size) == previous, 'previous checkpoint is not the local tip')
            db.executemany('INSERT INTO map_events VALUES(?,?)', enumerate(events[size:], size))
            _fault('AFTER_EVENTS')
            db.execute('INSERT INTO map_cuts VALUES(?,?)', (current, len(events)))
            expected = scope, current, c.encode(state)
            db.execute('INSERT INTO map_head VALUES(1,?,?,?) ON CONFLICT(single) DO UPDATE SET '
                       'checkpoint=excluded.checkpoint,state=excluded.state', expected)
            _fault('BEFORE_COMMIT')
            c.need(db.execute('SELECT pos,body FROM map_events ORDER BY pos').fetchall() == list(enumerate(events))
                   and db.execute('SELECT scope,checkpoint,state FROM map_head WHERE single=1').fetchone() == expected
                   and db.execute('SELECT id,processed FROM map_cuts ORDER BY rowid DESC LIMIT 1').fetchone()
                   == (current, len(events)), 'incomplete write before commit')
            db.commit()
            return 'COMMITTED', len(events) - size

    path = Path(path)
    try:
        if create:
            # Publish a new, fully initialized file without overwriting an existing projection.
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                draft = Path(tmp) / 'projection.sqlite'
                draft.touch(mode=0o600)
                status, added = commit_verified(draft)
                os.link(draft, path)
        else:
            c.need(path.is_file() and not path.is_symlink(), 'missing or invalid test database')
            status, added = commit_verified(path)
        _fault('AFTER_COMMIT')
    except c.CodecError as error:
        return dict(result, status='BLOCKED', reason=str(error))
    except (OSError, sqlite3.Error) as error:
        # A lost acknowledgement is not proof of rollback. Re-submit the same full cut to reconcile.
        return dict(result, status='RECHECK_REQUIRED', reason=str(error))
    return dict(result, status=status, checkpoint=current, appended=added, state=state,
                publication_for_new_use=inspected['status'])
