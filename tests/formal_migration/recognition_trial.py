# SPDX-License-Identifier: Apache-2.0
"""Offline comparison of independently supplied recognition records. No live trust service."""
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from types import SimpleNamespace

from tools.verification_profile import codec as c


@dataclass(frozen=True)
class Scope:
    deployment: str
    origin: bytes
    layout: bytes
    purpose: str


@dataclass(frozen=True)
class Grant:
    source: str
    scope: Scope
    start: int
    end: int
    revoked_at: int | None = None


@dataclass(frozen=True)
class Record:
    source: str
    scope: Scope
    at: int
    evidence: object
    current: bool = True


@dataclass(frozen=True)
class Confirmation:
    """Independent confirmation for this evaluation, with earlier accepted positions, oldest first."""
    scope: Scope
    at: int
    history: tuple


@dataclass(frozen=True)
class Assessment:
    status: str
    details: tuple


def image(cut):
    # Compare complete positions and actual content, preserving the difference between
    # a missing inventory and a confirmed empty inventory. No digest comparisons.
    c.need(cut.inventory is not None and cut.layout is not None, 'incomplete cut')
    return c.encode(dict(origin=cut.origin, layout=cut.layout, journal=list(cut.journal),
                         events=[list(row) for row in cut.events], state=cut.state,
                         inventory=list(cut.inventory)))


def extends(new, old):
    for name in ('journal', 'events', 'inventory'):
        before, after = getattr(old, name), getattr(new, name)
        if after[:len(before)] != before:
            return False
    return new.events != old.events or new.state == old.state


def compare(scope, expected, now, required, grants, records, latest):
    """Inputs named by the deployment fixture, not selected by a record's self-description."""
    c.uint(now)
    c.need(scope.purpose in ('REPAIR', 'ENABLE', 'WRITE') and c.text(scope.deployment), 'scope')
    c.need(required and len(set(required)) == len(required) and all(c.text(s) for s in required),
           'source roster')
    errors, unknown, past = [], [], []
    if expected.origin != scope.origin or expected.layout != scope.layout:
        errors.append('operation outside scope')
    if expected.inventory is None:
        unknown.append('no proposal coverage')
    accepted = []
    if latest is None:
        unknown.append('no independent confirmation')
    elif latest.scope != scope:
        errors.append('different confirmation scope')
    elif c.uint(latest.at) != now or not latest.history:
        unknown.append('confirmation does not cover evaluation')
    else:
        for i, cut in enumerate(latest.history):
            if cut.origin != scope.origin or cut.layout != scope.layout:
                errors.append('different history scope')
            if cut.inventory is None:
                unknown.append('incomplete confirmation history')
                break
            if i and not extends(cut, latest.history[i-1]):
                errors.append('confirmation history fork')
            accepted.append(image(cut))
        if accepted and expected.inventory is not None and image(expected) != accepted[-1]:
            errors.append('operation differs from latest confirmation')

    reports, supplied = set(), set()
    observed = []
    for channel, values in records.items():
        if channel not in required:
            continue
        for claim in values:
            if claim.source != channel or claim.scope != scope:
                errors.append(f'{channel} wrong source or purpose')
                continue
            cut = claim.evidence
            if cut.origin != scope.origin or cut.layout != scope.layout:
                errors.append(f'{channel} wrong content scope')
                continue
            if cut.inventory is None:
                unknown.append(f'{channel} missing inventory')
                continue
            raw = image(cut)
            if any(not extends(cut, other) and not extends(other, cut) for other in observed):
                errors.append('incompatible source histories')
            observed.append(cut)
            c.uint(claim.at)
            c.need(type(claim.current) is bool, 'current flag')
            if not claim.current or claim.at < now:
                if claim.at > now:
                    errors.append(f'{channel} future record')
                elif raw in accepted:
                    past.append(f'{channel} historical')
                elif accepted:
                    errors.append(f'{channel} unconfirmed history')
                else:
                    unknown.append(f'{channel} no history confirmation')
                continue
            if claim.at > now:
                errors.append(f'{channel} future record')
                continue
            reports.add(raw)
            supplied.add(channel)
            if accepted and raw != accepted[-1]:
                errors.append(f'{channel} differs from latest confirmation')

    for source in required:
        grant = grants.get(source)
        if grant is None:
            unknown.append(f'{source} no independent grant')
        elif grant.source != source or grant.scope != scope:
            errors.append(f'{source} outside grant')
        elif not (c.uint(grant.start) <= now < c.uint(grant.end)) or (
                grant.revoked_at is not None and c.uint(grant.revoked_at) <= now):
            errors.append(f'{source} inactive grant')
        if source not in supplied:
            unknown.append(f'{source} missing current record')
    if len(reports) > 1:
        errors.append('current records disagree')
    if reports and expected.inventory is not None and image(expected) not in reports:
        errors.append('different current contents')
    return Assessment('CONFLICT' if errors else 'UNVERIFIED' if unknown else 'MATCH',
                      tuple(sorted(errors + unknown + past)))


class Recognition:
    """One local evaluation lock. The harness supplies time, grants and independent sources."""
    def __init__(self, deployment, required, clock, grants, records, confirmation):
        self.deployment = deployment
        self.required = tuple(required)
        self.clock = clock
        self.grants = grants
        self.records = records
        self.confirmation = confirmation
        self.lock = Lock()

    @contextmanager
    def guard(self, purpose, cut):
        # The fixture serializes changes to its inputs with this lock. The independent
        # channel is queried again at use; an earlier successful check is not a lease.
        with self.lock:
            scope = Scope(self.deployment, cut.origin, cut.layout, purpose)

            def recheck():
                try:
                    now = self.clock()
                    grants = self.grants(scope)
                    records = self.records(scope)
                    latest = self.confirmation(scope)
                except OSError as exc:
                    raise c.CodecError('UNVERIFIED unavailable recognition input') from exc
                c.need(now is not None, 'UNVERIFIED missing evaluation time')
                verdict = compare(scope, cut, now, self.required, grants or {}, records or {}, latest)
                c.need(verdict.status == 'MATCH', verdict.status + ' ' + ', '.join(verdict.details))

            recheck()
            yield recheck

    def writing(self, state, reference, archive, inventory):
        c.need(reference is not None and archive is not None and state.retention == archive.layout,
               'missing write context')
        events = tuple((e['seq'], e['now'], c.encode(e['request']))
                       for e in map(c.decode, reference['events']))
        cut = SimpleNamespace(origin=archive.origin, journal=tuple(state.records), events=events,
                              state=reference['state'], inventory=inventory, layout=archive.layout)
        return self.guard('WRITE', cut)
