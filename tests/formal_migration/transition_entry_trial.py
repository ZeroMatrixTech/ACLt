# SPDX-License-Identifier: Apache-2.0
"""Offline design trial. No RPC, ledger write, executable capability or production finality."""
from dataclasses import dataclass

from tools.formal_migration import s2, s2_evidence, s3_authority as s3
from tools.verification_profile import codec as c


def prefix(snapshot):
    """Retain the ordered request and recorded validation time. Ignore ledger digest fields."""
    return tuple((e['seq'], e['now'], c.encode(e['request']))
                 for e in map(c.decode, snapshot['events']))


@dataclass(frozen=True)
class TestClosure:
    """External test premise: all relevant earlier submissions for this receipt are resolved."""
    receipt: bytes
    base: tuple
    through: int


@dataclass(frozen=True)
class TestExclusion:
    """External test premise: this specific proposal cannot take effect, including later."""
    base: tuple
    generation: int
    request: bytes


@dataclass(frozen=True)
class _Pending:
    generation: int
    request: bytes
    validated_at: int
    candidate: bytes
    result: bytes


class EntryTrial:
    """One serialized stream. The fixture controls delivery of confirmed test snapshots."""

    def __init__(self, config, initial, *, backend=None):
        self._backend = backend
        self._registration = None
        self._boundary_ticket = None
        self._config = c.encode(config)
        self._snapshot = c.encode(initial)
        s3.verify_snapshot(c.decode(self._config), c.decode(self._snapshot), initial['checkpoint'])
        self._generation = 0
        self._pending = None

    def _view(self, status, **facts):
        return dict(status=status, checkpoint=len(c.decode(self._snapshot)['events']),
                    pending=self._pending is not None, authorization_granted=False,
                    production_admission=False, **facts)

    def confirmed(self):
        # For trial assertions only. This copy cannot modify the stored projection.
        return c.decode(c.decode(self._snapshot)['state'])

    def propose(self, request, now, clock=None, closure=None):
        raw = c.encode(request)
        op = request['op']
        if self._pending is not None:
            if raw == self._pending.request:
                return self._view('PENDING', generation=self._pending.generation)
            if op != 'S3_SETTLEMENT_STATUS':
                return self._view('WAIT_FOR_RECONCILIATION')
        snapshot = c.decode(self._snapshot)
        old = snapshot['state']
        nxt, result, at = s3.Ledger.transition(c.decode(self._config), c.decode(old), c.decode(raw),
                                              now, snapshot['events'], clock)
        candidate = c.encode(nxt)
        if candidate == old:
            # Even a successful retry must not reissue an execution permission.
            if op == 'S3_SETTLEMENT_STATUS':
                return self._view('READ', settlement_status=result['status'])
            return self._view('NO_CHANGE')
        if self._pending is not None:
            return self._view('WAIT_FOR_RECONCILIATION')
        if op in ('S3_FINALIZE', 'S3_SETTLE'):
            if (not isinstance(closure, TestClosure) or closure.receipt != request['body']['receipt']
                    or closure.base != prefix(snapshot) or type(closure.through) is not int
                    or closure.through < at):
                return self._view('WAIT_FOR_COVERAGE')
        self._generation += 1
        self._pending = _Pending(self._generation, raw, at, candidate, c.encode(result))
        return self._view('PENDING', generation=self._generation)

    def exclude(self, evidence):
        pending = self._pending
        if pending is None:
            return self._view('NO_CHANGE')
        if not isinstance(evidence, TestExclusion) or type(evidence.generation) is not int or evidence != TestExclusion(
                prefix(c.decode(self._snapshot)), pending.generation, pending.request):
            return self._view('WAIT_FOR_RECONCILIATION')
        self._pending = None
        return self._view('NOT_APPLIED')

    def reconcile(self, confirmed=None, *, observed_at):
        """One confirmed event at a time. An old snapshot cannot prove non-application."""
        s2.uint(observed_at)
        if confirmed is None:
            return self._view('WAIT_FOR_RECONCILIATION')
        old = c.decode(self._snapshot)
        raw = c.encode(confirmed)
        cut = c.decode(raw)
        n = len(old['events'])
        size = len(cut['events'])
        c.need(size in (n, n + 1), 'rollback or gap')
        verified = s2_evidence.verify(c.decode(self._config), cut, old['checkpoint'],
                                      transition=s3.Ledger.transition, capture=(size,) if size > n else ())
        records = prefix(cut)
        c.need(records[:n] == prefix(old), 'different history')
        if size == n:
            c.need(cut['state'] == old['state'], 'different committed state')
            return self._view('WAIT_FOR_RECONCILIATION' if self._pending else 'NO_CHANGE')
        staged = self._pending
        c.need(staged is not None, 'no corresponding proposal')
        c.need(observed_at >= staged.validated_at, 'observation before validation')
        c.need(records[n] == (size, staged.validated_at, staged.request), 'different operation or validation time')
        before, result = verified['captures'][size]
        c.need(before == old['state'] and cut['state'] == staged.candidate and result == staged.result,
               'projection differs from recorded transition')
        self._snapshot, self._pending = raw, None
        return self._view('APPLIED', validated_at=staged.validated_at, observed_at=observed_at)

    # Integration with the ordered test backend. Only opaque, checkpoint-bound requests cross this boundary.
    def _binding(self, request):
        base = prefix(c.decode(self._snapshot))
        return c.encode(dict(base=[list(row) for row in base], request=request))

    def _require_backend(self, log):
        c.need(log is not None and log is self._backend, 'different test backend')

    def register_pending(self, log, writer, key):
        self._require_backend(log)
        p = self._pending
        c.need(p is not None, 'no proposal')
        request = c.decode(p.request)
        c.need(request['op'] not in ('S3_FINALIZE', 'S3_SETTLE'), 'use the boundary entry')
        if self._registration and self._registration[0] == p.generation:
            registered = c.decode(self._registration[1])['proposal']
            c.need((registered['writer'], registered['key']) == (writer, key), 'different registration')
        handle = log.register(request['body']['receipt'].hex(), writer, key, p.generation,
                              self._binding(p.request), p.validated_at)
        self._registration = p.generation, handle
        return handle

    def exclude_from_log(self, log, writer, key, handle):
        self._require_backend(log)
        p = self._pending
        if p is None:
            return self._view('NO_CHANGE')
        row = dict(op='REGISTER', receipt=c.decode(p.request)['body']['receipt'].hex(),
                   writer=writer, key=key, generation=p.generation, request=self._binding(p.request),
                   at=p.validated_at)
        if (self._registration != (p.generation, handle)
                or c.encode(c.decode(handle)['proposal']) != c.encode(row) or log.resolve(handle) != 'EXCLUDED'):
            return self._view('WAIT_FOR_RECONCILIATION')
        return self.exclude(TestExclusion(prefix(c.decode(self._snapshot)), p.generation, p.request))

    def prepare_boundary(self, log, request, now, effects):
        self._require_backend(log)
        phase = {'S3_FINALIZE': 'FINALIZE', 'S3_SETTLE': 'SETTLE'}[request['op']]
        rid = request['body']['receipt']
        check = log.check(rid.hex(), phase, now, effects, binding=self._binding(c.encode(request)))
        if check.status != 'COVERED':
            return self._view(check.status), None
        evidence = TestClosure(rid, prefix(c.decode(self._snapshot)), now)
        report = self.propose(request, now, closure=evidence)
        if report['status'] != 'PENDING':
            return report, None
        c.need(now == self._pending.validated_at, 'changed validation time')
        self._boundary_ticket = check.ticket
        return report, check.ticket

    def commit_boundary(self, log, ticket, reference, observed_at):
        # The FM snapshot is a separate reference trace. Do not publish even its
        # test projection until the journal has atomically rechecked the ticket.
        import copy
        self._require_backend(log)
        c.need(ticket and ticket == self._boundary_ticket, 'different coverage ticket')
        p = self._pending
        c.need(p is not None, 'no corresponding proposal')
        data = c.decode(ticket)
        request = c.decode(p.request)
        c.need(request['op'] == 'S3_' + data['phase'] and data['phase'] in ('FINALIZE', 'SETTLE')
               and data['receipt'] == request['body']['receipt'].hex() and data['through'] == p.validated_at
               and data['binding'] == self._binding(p.request), 'different boundary request')
        trial = copy.copy(self)
        report = trial.reconcile(reference, observed_at=observed_at)
        if report['status'] != 'APPLIED':
            return report
        log.commit(ticket)
        self._snapshot, self._pending = trial._snapshot, trial._pending
        return report
