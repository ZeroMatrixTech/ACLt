# SPDX-License-Identifier: Apache-2.0
"""Exercise the proposed entry boundary with actual FM-S3 audit-only transitions."""
import copy
from pathlib import Path
import runpy
import unittest

from tools.formal_migration import s2, s2_evidence, s3_authority as s3, s3_revocation
from tools.verification_profile import codec as c

HERE = Path(__file__).parent
trial = runpy.run_path(str(HERE / 'transition_entry_trial.py'))
EntryTrial, closure, exclusion, prefix = (trial[k] for k in ('EntryTrial', 'TestClosure', 'TestExclusion', 'prefix'))


class TransitionEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.authority = runpy.run_path(str(HERE / 'test_s3_authority.py'))['AuthorityTests']
        cls.authority.setUpClass()
        cls.addClassCleanup(cls.authority.doClassCleanups)

    def setUp(self):
        self.fm = self.authority()
        self.fm.setUp()
        self.addCleanup(self.fm.doCleanups)
        self.reset_trial()

    def reset_trial(self):
        self.base = s2_evidence.export(self.fm.ledger)
        self.entry = EntryTrial(self.fm.cfg, self.base)

    def ask(self, op):
        return self.fm.request('requester', op, dict(receipt=self.fm.rid))

    def task(self):
        return self.entry.confirmed()['tasks'][self.fm.rid.hex()]

    def apply(self, req, delay=0):
        self.fm.send(req)
        self.base = s2_evidence.export(self.fm.ledger)
        report = self.entry.reconcile(self.base, observed_at=self.fm.now + delay)
        self.assertEqual(report['status'], 'APPLIED')
        self.assertFalse(report['authorization_granted'] or report['production_admission'])
        return report

    def covered(self):
        return closure(self.fm.rid, prefix(self.base), self.fm.now)

    def result(self, lead=1):
        fm = self.fm
        start = fm.start('AUDITOR')
        self.reset_trial()
        fm.now = fm.deadline - lead
        return fm.request('auditor', 'S3_RESULT', fm.result_body('AUDITOR', start))

    def test_inventory_and_effects(self):
        self.assertEqual(set(s2.BOUND_CREATE_ACTIONS), {'CREATE', 'CREATE_BOUND', 'ACTIVATE',
                                                        'CONSUME', 'QUERY', 'FENCE'})
        self.assertEqual(set(s3.ACTIONS) | {s3_revocation.OPERATION},
                         {'S3_START', 'S3_ENTRY', 'S3_RESULT', 'S3_HOST_FAULT', 'S3_REVOKE',
                          'S3_CLOSE_EXECUTION', 'S3_FINALIZE', 'S3_SETTLE', 'S3_SETTLEMENT_STATUS',
                          'S3_REVOKE_DEPLOYMENT'})
        req = self.ask('QUERY')
        view = self.entry.propose(req, self.fm.now)
        self.assertEqual(view['status'], 'PENDING')
        self.assertFalse(self.task()['queries'])
        self.assertEqual(self.entry.propose(req, self.fm.now), view)
        status = self.entry.propose(self.ask('S3_SETTLEMENT_STATUS'), self.fm.now)
        self.assertEqual((status['status'], status['checkpoint'], status['settlement_status']),
                         ('READ', len(self.base['events']), 'AWAITING_TERMINAL'))
        self.apply(req)
        self.assertEqual(list(self.task()['queries'].values()), [1])
        self.assertEqual(self.entry.propose(req, self.fm.now)['status'], 'NO_CHANGE')
        self.assertEqual(list(self.task()['queries'].values()), [1])

    def test_staged_start_never_issues_execution_permission(self):
        req = self.fm.request('auditor', 'S3_START', self.fm.bindings['AUDITOR'])
        view = self.entry.propose(req, self.fm.now)
        self.assertEqual(view['status'], 'PENDING')
        self.assertNotIn('start', view)
        self.assertFalse(view['authorization_granted'])
        self.assertEqual(self.task()['leases']['AUDITOR']['state'], 'CONSUMED')
        self.assertNotIn('AUDITOR', self.task()['audit']['starts'])
        self.apply(req)
        self.assertIn('AUDITOR', self.task()['audit']['starts'])
        self.assertEqual(self.entry.propose(req, self.fm.now)['status'], 'NO_CHANGE')

    def test_before_deadline_late_confirmation(self):
        req = self.result()
        fm = self.fm
        before = self.entry.confirmed()
        self.assertEqual(self.entry.propose(req, fm.now)['status'], 'PENDING')
        self.assertEqual(self.entry.reconcile(observed_at=fm.deadline)['status'], 'WAIT_FOR_RECONCILIATION')
        self.assertEqual(self.entry.reconcile(self.base, observed_at=fm.deadline)['status'], 'WAIT_FOR_RECONCILIATION')
        for op in ('S3_FINALIZE', 'S3_SETTLE'):
            self.assertEqual(self.entry.propose(self.ask(op), fm.deadline)['status'], 'WAIT_FOR_RECONCILIATION')
        self.assertEqual(before, self.entry.confirmed())
        report = self.apply(req, delay=2)
        self.assertEqual((report['validated_at'], report['observed_at']), (fm.deadline - 1, fm.deadline + 1))
        slot = self.task()['audit']['slots']['AUDITOR']
        self.assertEqual(slot['received_at'], fm.deadline - 1)
        self.assertGreater(slot['cost'], 0)
        self.assertEqual(self.task()['audit']['accepted_cost'], slot['cost'])
        self.assertEqual(self.entry.reconcile(self.base, observed_at=fm.deadline + 1)['status'], 'NO_CHANGE')
        self.assertEqual(self.task()['audit']['accepted_cost'], slot['cost'])

    def test_verification_at_deadline_is_too_late(self):
        req = self.result()
        with self.assertRaisesRegex(c.CodecError, 'deadline'):
            self.entry.propose(req, self.fm.now, clock=lambda: self.fm.deadline)
        self.assertFalse(self.task()['audit']['slots'])
        self.assertEqual(self.task()['audit']['accepted_cost'], 0)

    def test_unknown_and_exclusion_are_distinct(self):
        req = self.ask('QUERY')
        view = self.entry.propose(req, self.fm.now)
        ticket = exclusion(prefix(self.base), view['generation'], c.encode(req))
        for evidence in (None, True, exclusion((), view['generation'], c.encode(req)),
                         exclusion(prefix(self.base), view['generation'], c.encode(self.ask('QUERY')))):
            self.assertEqual(self.entry.exclude(evidence)['status'], 'WAIT_FOR_RECONCILIATION')
        self.assertEqual(self.entry.exclude(ticket)['status'], 'NOT_APPLIED')
        self.assertFalse(self.task()['queries'])
        self.assertNotEqual(self.entry.propose(req, self.fm.now)['generation'], view['generation'])
        self.assertEqual(self.entry.exclude(ticket)['status'], 'WAIT_FOR_RECONCILIATION')
        self.apply(req)

    def test_exclusion_does_not_extend_deadline(self):
        req = self.result()
        view = self.entry.propose(req, self.fm.now)
        self.entry.exclude(exclusion(prefix(self.base), view['generation'], c.encode(req)))
        with self.assertRaisesRegex(c.CodecError, 'deadline'):
            self.entry.propose(req, self.fm.deadline)
        self.assertEqual(self.task()['audit']['accepted_cost'], 0)

    def test_conflicting_confirmation_cannot_replace_staged_request(self):
        req = self.ask('QUERY')
        self.entry.propose(req, self.fm.now)
        self.fm.send(self.ask('QUERY'))
        other = s2_evidence.export(self.fm.ledger)
        with self.assertRaisesRegex(c.CodecError, 'different operation'):
            self.entry.reconcile(other, observed_at=self.fm.now)
        self.assertFalse(self.task()['queries'])
        self.assertTrue(self.entry.propose(req, self.fm.now)['pending'])

    def test_timing_or_projection_mismatch(self):
        req = self.result(lead=2)
        self.fm.now += 1
        self.entry.propose(req, self.fm.now - 1, clock=lambda: self.fm.now)
        self.fm.send(req)
        final = s2_evidence.export(self.fm.ledger)
        wrong = copy.deepcopy(final)
        wrong['state'] = self.base['state']
        with self.assertRaises(c.CodecError):
            self.entry.reconcile(wrong, observed_at=self.fm.now)
        with self.assertRaisesRegex(c.CodecError, 'before validation'):
            self.entry.reconcile(final, observed_at=self.fm.now - 1)
        self.assertFalse(self.task()['audit']['slots'])
        self.assertEqual(self.entry.reconcile(final, observed_at=self.fm.deadline)['status'], 'APPLIED')

    def test_terminal_coverage_then_settlement_lost_reply(self):
        fm = self.fm
        fm.now = fm.deadline
        final = self.ask('S3_FINALIZE')
        held = self.entry.confirmed()['held']
        self.assertGreater(held, 0)
        for missing in (None, closure(fm.rid, (), fm.now), closure(fm.rid, prefix(self.base), fm.now-1),
                        closure(b'other', prefix(self.base), fm.now)):
            self.assertEqual(self.entry.propose(final, fm.now, closure=missing)['status'], 'WAIT_FOR_COVERAGE')
        old = self.covered()
        self.assertEqual(self.entry.propose(final, fm.now, closure=old)['status'], 'PENDING')
        self.assertFalse(self.task()['audit']['decision'])
        self.assertEqual(self.entry.propose(self.ask('S3_SETTLE'), fm.now)['status'], 'WAIT_FOR_RECONCILIATION')
        self.apply(final)
        self.assertTrue(self.task()['audit']['decision'])
        settle = self.ask('S3_SETTLE')
        self.assertEqual(self.entry.propose(settle, fm.now, closure=old)['status'], 'WAIT_FOR_COVERAGE')
        self.assertEqual(self.entry.propose(settle, fm.now, closure=self.covered())['status'], 'PENDING')
        def lose_reply(point):
            if point == 'AFTER_COMMIT':
                raise OSError('simulated lost reply')
        fm.ledger.hook = lose_reply
        with self.assertRaisesRegex(OSError, 'lost reply'):
            fm.send(settle)
        self.assertEqual(self.entry.confirmed()['held'], held)
        view = self.entry.propose(self.ask('S3_SETTLEMENT_STATUS'), fm.now)
        self.assertEqual(view['settlement_status'], 'READY')
        self.assertTrue(view['pending'])
        snapshot = s2_evidence.export(fm.ledger)
        self.assertEqual(self.entry.reconcile(snapshot, observed_at=fm.now)['status'], 'APPLIED')
        self.assertEqual(self.entry.confirmed()['held'], 0)
        self.assertEqual(self.entry.propose(settle, fm.now)['status'], 'NO_CHANGE')
        self.assertEqual(self.entry.propose(self.ask('S3_SETTLEMENT_STATUS'), fm.now)['settlement_status'], 'COMMITTED')
        self.assertEqual(self.entry.reconcile(snapshot, observed_at=fm.now)['status'], 'NO_CHANGE')


class ActivationEntryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.authority = runpy.run_path(str(HERE / 'test_s3_terminals.py'))['TerminalTests']
        cls.authority.setUpClass()
        cls.addClassCleanup(cls.authority.doClassCleanups)

    def setUp(self):
        self.fm = self.authority()
        self.fm.setUp()
        self.addCleanup(self.fm.doCleanups)
        self.entry = EntryTrial(self.fm.cfg, s2_evidence.export(self.fm.ledger))

    def advance(self, role, operation, body):
        fm = self.fm
        req = fm.request(role, operation, body)
        before = self.entry.confirmed()
        waiting = self.entry.propose(req, fm.now)
        self.assertEqual(waiting['status'], 'PENDING')
        self.assertNotIn('capability', waiting)
        self.assertNotIn('result', waiting)
        fm.send(req)
        self.assertEqual(before, self.entry.confirmed())
        report = self.entry.reconcile(s2_evidence.export(fm.ledger), observed_at=fm.now)
        self.assertEqual(report['status'], 'APPLIED')
        return self.entry.confirmed()['tasks'][fm.rid.hex()]

    def create(self):
        fm = self.fm
        self.advance('requester', 'CREATE', dict(bundle=fm.bundle, receipt_signature=fm.signatures[fm.index]))

    def test_creation_reservation_consume_and_entry(self):
        self.create()
        fm = self.fm
        lease = fm.lease_body('EXECUTOR')
        self.assertEqual(self.entry.confirmed()['held'], 0)
        task = self.advance('executor', 'ACTIVATE', lease)
        self.assertEqual(self.entry.confirmed()['held'], fm.bundle['funding']['total_limit'])
        cap = task['leases']['EXECUTOR']['capability']
        task = self.advance('executor', 'CONSUME', dict(lease, intent=b'i' * 32, capability=cap))
        self.assertEqual(task['leases']['EXECUTOR']['state'], 'CONSUMED')
        self.assertFalse(task['audit']['starts'])
        body = dict(fm.binding('EXECUTOR'), entry=fm.descriptor('EXECUTOR'))
        task = self.advance('executor', 'S3_ENTRY', body)
        self.assertIn('EXECUTOR', task['audit']['starts'])

    def test_underfunded_activation_is_still_a_write(self):
        self.create()
        self.advance('executor', 'ACTIVATE', self.fm.lease_body('EXECUTOR'))
        held = self.entry.confirmed()['held']
        self.fm.use(1)
        self.create()
        task = self.advance('executor', 'ACTIVATE', self.fm.lease_body('EXECUTOR'))
        self.assertEqual(self.entry.confirmed()['held'], held)
        self.assertEqual(task['funding_held'], 0)
        self.assertNotIn('capability', task['leases']['EXECUTOR'])
        self.assertIn('funding_boundary', task['audit'])


if __name__ == '__main__':
    unittest.main()
