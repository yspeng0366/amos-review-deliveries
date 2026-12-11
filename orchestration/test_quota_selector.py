"""P1-B quota selector tests.  Run: python3 -m unittest test_quota_selector -v
(or pytest).  Stdlib only; all data is Mock, no real account is touched.

Coverage maps to taskbook section 3 test list:
 1 quota expired/unknown/zero/reset boundary -> QuotaBoundaryTests
 2 cooldown effective/expiry                 -> CooldownTests
 3 provider error classification             -> ErrorClassificationTests
 4 primary fixed, no rotation                -> PrimaryFixedTests
 5 same-account concurrency mutex            -> ConcurrencyTests
 6 submission_unknown: no switch/resend      -> SubmissionUnknownTests
 7 explainable, auditable selection          -> AuditTests
"""

import json
import threading
import unittest
from datetime import datetime, timedelta, timezone

from quota_selector import (
    AccountKind,
    AccountQuota,
    ErrorClass,
    OutcomeAction,
    QuotaSelector,
    QuotaSource,
    QuotaState,
    SelectorPolicy,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def acct(account_id="worker-1", *, provider="mock-provider",
         kind=AccountKind.WORKER, remaining=10.0, unit="requests",
         reset_at=NOW + timedelta(hours=1), observed_at=NOW,
         cooldown_until=None, confidence=1.0, source=QuotaSource.MOCK):
    return AccountQuota(
        provider=provider, account_id=account_id, kind=kind,
        remaining=remaining, quota_unit=unit, reset_at=reset_at,
        cooldown_until=cooldown_until, observed_at=observed_at,
        confidence=confidence, source=source,
    )


def reasons_for(result, account_id):
    for c in result.candidates:
        if c.account_id == account_id:
            return c.reasons
    raise AssertionError(f"no candidate {account_id}")


class QuotaBoundaryTests(unittest.TestCase):
    def test_unknown_missing_remaining_is_not_unlimited(self):
        sel = QuotaSelector([acct(remaining=None)])
        r = sel.select_and_reserve("t1", now=NOW)
        self.assertFalse(r.selected)
        self.assertIn("quota_unknown:missing_is_not_unlimited",
                      reasons_for(r, "worker-1"))
        self.assertIn("quota_unknown:excluded_by_policy", reasons_for(r, "worker-1"))

    def test_unknown_missing_unit_or_observation(self):
        for kwargs in ({"unit": None}, {"observed_at": None}):
            sel = QuotaSelector([acct(**kwargs)])
            self.assertFalse(sel.peek_select("t", now=NOW).selected, kwargs)

    def test_zero_remaining_excluded(self):
        sel = QuotaSelector([acct(remaining=0.0)])
        r = sel.peek_select("t", now=NOW)
        self.assertFalse(r.selected)
        self.assertTrue(any(x.startswith("quota_insufficient")
                            for x in reasons_for(r, "worker-1")))

    def test_remaining_exactly_cost_is_eligible_below_is_not(self):
        sel = QuotaSelector([acct(remaining=3.0)])
        self.assertTrue(sel.peek_select("t", now=NOW, cost=3.0).selected)
        self.assertFalse(sel.peek_select("t", now=NOW, cost=3.5).selected)

    def test_reset_boundary_pre_reset_observation_becomes_stale(self):
        reset = NOW + timedelta(hours=1)
        a = acct(remaining=5.0, reset_at=reset, observed_at=NOW)
        sel = QuotaSelector([a], SelectorPolicy(stale_after=timedelta(days=1)))
        self.assertTrue(sel.peek_select("t", now=reset - timedelta(seconds=1)).selected)
        at_reset = sel.peek_select("t", now=reset)  # exactly at reset: stale
        self.assertFalse(at_reset.selected)
        self.assertEqual(at_reset.candidates[0].quota_state, QuotaState.STALE.value)
        after = sel.peek_select("t", now=reset + timedelta(hours=2))
        self.assertFalse(after.selected)  # not assumed replenished/unlimited

    def test_fresh_observation_after_reset_is_known_again(self):
        reset = NOW + timedelta(hours=1)
        sel = QuotaSelector([acct(remaining=0.0, reset_at=reset, observed_at=NOW)],
                            SelectorPolicy(stale_after=timedelta(days=1)))
        self.assertFalse(sel.peek_select("t", now=reset + timedelta(minutes=1)).selected)
        sel.update_quota("mock-provider", "worker-1", remaining=20.0,
                         quota_unit="requests", reset_at=reset + timedelta(days=1),
                         observed_at=reset + timedelta(minutes=1))
        r = sel.peek_select("t", now=reset + timedelta(minutes=2))
        self.assertTrue(r.selected)
        self.assertEqual(r.candidates[0].quota_state, QuotaState.KNOWN.value)

    def test_stale_by_age_boundary(self):
        policy = SelectorPolicy(stale_after=timedelta(minutes=15))
        sel = QuotaSelector([acct(observed_at=NOW)], policy)
        self.assertTrue(sel.peek_select("t", now=NOW + timedelta(minutes=15)).selected)
        r = sel.peek_select("t", now=NOW + timedelta(minutes=15, seconds=1))
        self.assertFalse(r.selected)
        self.assertEqual(r.candidates[0].quota_state, QuotaState.STALE.value)

    def test_future_observation_not_trusted(self):
        sel = QuotaSelector([acct(observed_at=NOW + timedelta(hours=1))])
        self.assertFalse(sel.peek_select("t", now=NOW).selected)

    def test_unit_mismatch_excluded(self):
        sel = QuotaSelector([acct(unit="tokens")])
        r = sel.peek_select("t", now=NOW, quota_unit="requests")
        self.assertFalse(r.selected)
        self.assertTrue(any(x.startswith("quota_unit_mismatch")
                            for x in reasons_for(r, "worker-1")))

    def test_unknown_opt_in_is_explicit_and_ranked_last(self):
        sel = QuotaSelector(
            [acct("unknown-1", remaining=None), acct("known-1", remaining=1.0)],
            SelectorPolicy(allow_unknown_quota=True))
        r = sel.peek_select("t", now=NOW)
        self.assertEqual(r.selected_account_id, "known-1")
        sel2 = QuotaSelector([acct("unknown-1", remaining=None)],
                             SelectorPolicy(allow_unknown_quota=True))
        r2 = sel2.peek_select("t", now=NOW)
        self.assertEqual(r2.selected_account_id, "unknown-1")
        self.assertIn("quota_state=unknown", " ".join(r2.reason_chain))


class CooldownTests(unittest.TestCase):
    def test_cooldown_active_then_expires_at_boundary(self):
        until = NOW + timedelta(minutes=5)
        sel = QuotaSelector([acct(cooldown_until=until)])
        r = sel.peek_select("t", now=until - timedelta(seconds=1))
        self.assertFalse(r.selected)
        self.assertTrue(any(x.startswith("cooldown_active")
                            for x in reasons_for(r, "worker-1")))
        self.assertTrue(sel.peek_select("t", now=until).selected)  # == expiry
        self.assertTrue(sel.peek_select("t", now=until + timedelta(minutes=1)).selected)

    def test_cooldown_account_skipped_for_next_candidate(self):
        sel = QuotaSelector([
            acct("worker-1", remaining=100.0, cooldown_until=NOW + timedelta(hours=1)),
            acct("worker-2", remaining=1.0),
        ])
        self.assertEqual(sel.peek_select("t", now=NOW).selected_account_id, "worker-2")


class ErrorClassificationTests(unittest.TestCase):
    def _run(self, error, **kw):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
        r = sel.select_and_reserve("t1", now=NOW)
        self.assertTrue(r.selected)
        return sel, r.selected_account_id, sel.record_outcome(
            "t1", error_class=error, now=NOW, **kw)

    def test_rate_limited_cooldown_and_switch_allowed(self):
        sel, used, d = self._run(ErrorClass.RATE_LIMITED, retry_after_s=90)
        self.assertEqual(d.action, OutcomeAction.RETRY_OTHER_ACCOUNT)
        self.assertTrue(d.may_switch_account and d.may_resend_task)
        self.assertEqual(d.cooldown_until, NOW + timedelta(seconds=90))
        snap = sel.account_snapshot("mock-provider", used)
        self.assertEqual(snap.last_error_class, ErrorClass.RATE_LIMITED)
        nxt = sel.select_and_reserve("t2", now=NOW)
        self.assertNotEqual(nxt.selected_account_id, used)

    def test_quota_exhausted_zeroes_and_cools_until_reset(self):
        sel, used, d = self._run(ErrorClass.QUOTA_EXHAUSTED)
        self.assertEqual(d.cooldown_until, NOW + timedelta(hours=1))  # reset_at
        snap = sel.account_snapshot("mock-provider", used)
        self.assertEqual(snap.remaining, 0.0)
        # Even at/after reset, no fresh observation => stale, still excluded.
        later = NOW + timedelta(hours=1)
        sel.record_outcome  # noqa - keep linters quiet about unused path
        r = sel.peek_select("t9", now=later, provider="mock-provider")
        cand = [c for c in r.candidates if c.account_id == used][0]
        self.assertFalse(cand.eligible)

    def test_auth_and_forbidden_eliminate_until_reinstated(self):
        for error in (ErrorClass.AUTH_FAILED, ErrorClass.FORBIDDEN):
            sel, used, d = self._run(error)
            self.assertEqual(d.action, OutcomeAction.ELIMINATE_AND_RETRY_OTHER)
            self.assertTrue(d.eliminated and d.may_switch_account)
            r = sel.peek_select("t2", now=NOW + timedelta(days=30))
            cand = [c for c in r.candidates if c.account_id == used][0]
            self.assertFalse(cand.eligible)
            self.assertTrue(any(x.startswith("eliminated:") for x in cand.reasons))
            sel.reinstate("mock-provider", used)
            sel.update_quota("mock-provider", used, remaining=10.0,
                             quota_unit="requests",
                             reset_at=NOW + timedelta(days=31),
                             observed_at=NOW + timedelta(days=30))
            r2 = sel.peek_select("t3", now=NOW + timedelta(days=30))
            cand2 = [c for c in r2.candidates if c.account_id == used][0]
            self.assertTrue(cand2.eligible)

    def test_transient_family_short_cooldown_switch_allowed(self):
        for error in (ErrorClass.TRANSIENT, ErrorClass.PROVIDER_UNAVAILABLE,
                      ErrorClass.NETWORK_PRE_SUBMIT, ErrorClass.TIMEOUT_PRE_SUBMIT):
            _, _, d = self._run(error)
            self.assertEqual(d.action, OutcomeAction.RETRY_OTHER_ACCOUNT, error)
            self.assertEqual(d.cooldown_until, NOW + timedelta(seconds=30), error)
            self.assertFalse(d.eliminated)

    def test_invalid_request_fails_task_without_cooldown_or_switch(self):
        sel, used, d = self._run(ErrorClass.INVALID_REQUEST)
        self.assertEqual(d.action, OutcomeAction.FAIL_TASK)
        self.assertFalse(d.may_switch_account or d.may_resend_task)
        self.assertIsNone(sel.account_snapshot("mock-provider", used).cooldown_until)

    def test_unknown_error_fails_closed(self):
        _, _, d = self._run(ErrorClass.UNKNOWN_ERROR)
        self.assertEqual(d.action, OutcomeAction.MANUAL_RECONCILE)
        self.assertFalse(d.may_switch_account or d.may_resend_task)
        self.assertEqual(d.cooldown_until, NOW + timedelta(seconds=120))

    def test_success_updates_last_success_and_decrements(self):
        sel = QuotaSelector([acct(remaining=10.0)])
        sel.select_and_reserve("t1", now=NOW, cost=2.5)
        d = sel.record_outcome("t1", error_class=ErrorClass.NONE, now=NOW)
        self.assertEqual(d.action, OutcomeAction.COMPLETED)
        snap = sel.account_snapshot("mock-provider", "worker-1")
        self.assertEqual(snap.remaining, 7.5)
        self.assertEqual(snap.last_success_at, NOW)
        self.assertEqual(sel.active_count(), 0)


class PrimaryFixedTests(unittest.TestCase):
    def test_primary_never_auto_rotated_even_if_best_or_only(self):
        sel = QuotaSelector([
            acct("primary-1", kind=AccountKind.PRIMARY, remaining=1000.0),
            acct("worker-1", remaining=1.0),
        ])
        r = sel.peek_select("t", now=NOW)
        self.assertEqual(r.selected_account_id, "worker-1")
        self.assertIn("primary_fixed:excluded_from_auto_rotation",
                      reasons_for(r, "primary-1"))
        only = QuotaSelector([acct("primary-1", kind=AccountKind.PRIMARY)])
        self.assertFalse(only.peek_select("t", now=NOW).selected)

    def test_disposable_and_worker_both_auto_eligible(self):
        sel = QuotaSelector([acct("disp-1", kind=AccountKind.DISPOSABLE)])
        self.assertEqual(sel.peek_select("t", now=NOW).selected_account_id, "disp-1")

    def test_pinned_primary_no_fallback_when_ineligible(self):
        sel = QuotaSelector([
            acct("primary-1", kind=AccountKind.PRIMARY, remaining=0.0),
            acct("worker-1", remaining=100.0),
        ])
        r = sel.select_and_reserve("t", now=NOW, pinned_account_id="primary-1")
        self.assertFalse(r.selected)  # does NOT fall back to worker-1
        self.assertIn("not_pinned_target:no_fallback", reasons_for(r, "worker-1"))

    def test_pinned_primary_selected_when_eligible(self):
        sel = QuotaSelector([
            acct("primary-1", kind=AccountKind.PRIMARY, remaining=5.0),
            acct("worker-1", remaining=100.0),
        ])
        r = sel.select_and_reserve("t", now=NOW, pinned_account_id="primary-1")
        self.assertEqual(r.selected_account_id, "primary-1")
        self.assertTrue(r.reserved)


class ConcurrencyTests(unittest.TestCase):
    def test_same_account_serial_mutex_under_threads(self):
        sel = QuotaSelector([acct("worker-1")],
                            SelectorPolicy(max_parallel=10))
        results, barrier = [], threading.Barrier(8)

        def grab(i):
            barrier.wait()
            results.append(sel.select_and_reserve(f"t{i}", now=NOW))

        threads = [threading.Thread(target=grab, args=(i,)) for i in range(8)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        winners = [r for r in results if r.selected]
        self.assertEqual(len(winners), 1)
        losers = [r for r in results if not r.selected]
        self.assertTrue(all(any(x.startswith("account_busy")
                                for x in reasons_for(r, "worker-1"))
                            for r in losers))
        self.assertEqual(sel.active_count(), 1)

    def test_cross_account_parallel_cap(self):
        sel = QuotaSelector([acct(f"worker-{i}") for i in range(5)],
                            SelectorPolicy(max_parallel=2))
        self.assertTrue(sel.select_and_reserve("t1", now=NOW).selected)
        self.assertTrue(sel.select_and_reserve("t2", now=NOW).selected)
        r3 = sel.select_and_reserve("t3", now=NOW)
        self.assertFalse(r3.selected)
        self.assertIn("blocked_by:parallel_cap", r3.reason_chain)
        # Releasing one slot admits the next task on a free account.
        sel.record_outcome("t1", error_class=ErrorClass.NONE, now=NOW)
        self.assertTrue(sel.select_and_reserve("t3", now=NOW).selected)

    def test_started_task_never_migrates(self):
        sel = QuotaSelector([acct("worker-1", remaining=1.0),
                             acct("worker-2", remaining=100.0)])
        first = sel.select_and_reserve("t1", now=NOW)
        # Quota/cooldown landscape changes completely after start.
        sel.update_quota("mock-provider", first.selected_account_id,
                         remaining=0.0, quota_unit="requests",
                         reset_at=NOW + timedelta(hours=2), observed_at=NOW)
        again = sel.select_and_reserve("t1", now=NOW + timedelta(minutes=1))
        self.assertTrue(again.already_started)
        self.assertEqual(again.selected_account_id, first.selected_account_id)
        self.assertIn("no_migration_no_reselect", again.reason_chain)


class SubmissionUnknownTests(unittest.TestCase):
    def _unknown(self):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
        r = sel.select_and_reserve("t1", now=NOW)
        d = sel.record_outcome("t1", error_class=ErrorClass.SUBMISSION_UNKNOWN,
                               now=NOW)
        return sel, r.selected_account_id, d

    def test_no_switch_no_resend_and_mutex_held(self):
        sel, used, d = self._unknown()
        self.assertEqual(d.action, OutcomeAction.MANUAL_RECONCILE)
        self.assertFalse(d.may_switch_account)
        self.assertFalse(d.may_resend_task)
        self.assertEqual(sel.active_count(), 1)  # slot held pending reconcile
        # Re-selecting the same task returns the original, never another acct.
        again = sel.select_and_reserve("t1", now=NOW)
        self.assertTrue(again.already_started)
        self.assertEqual(again.selected_account_id, used)
        self.assertIn("assignment_status:submission_unknown", again.reason_chain)
        # A different task cannot take the held account either.
        other = sel.select_and_reserve("t2", now=NOW)
        self.assertNotEqual(other.selected_account_id, used)

    def test_reconcile_confirmed_not_submitted_unlocks_reselection(self):
        sel, used, _ = self._unknown()
        d = sel.reconcile_submission_unknown(
            "t1", confirmed_not_submitted=True, now=NOW)
        self.assertTrue(d.may_switch_account and d.may_resend_task)
        self.assertEqual(sel.active_count(), 0)
        retry = sel.select_and_reserve("t1", now=NOW)
        self.assertTrue(retry.selected and retry.reserved)

    def test_reconcile_unproven_is_terminal(self):
        sel, used, _ = self._unknown()
        d = sel.reconcile_submission_unknown(
            "t1", confirmed_not_submitted=False, now=NOW)
        self.assertFalse(d.may_switch_account or d.may_resend_task)
        again = sel.select_and_reserve("t1", now=NOW)
        self.assertTrue(again.already_started)
        self.assertEqual(again.selected_account_id, used)


class AuditTests(unittest.TestCase):
    def test_reason_chain_covers_every_candidate_and_is_json(self):
        sel = QuotaSelector([
            acct("primary-1", kind=AccountKind.PRIMARY, remaining=999.0),
            acct("worker-1", remaining=None),
            acct("worker-2", remaining=5.0),
            acct("worker-3", remaining=0.0),
        ])
        r = sel.select_and_reserve("t1", now=NOW)
        self.assertEqual(r.selected_account_id, "worker-2")
        audit = r.to_audit_dict()
        blob = json.dumps(audit)  # must be JSON-serializable
        self.assertEqual({c["account_id"] for c in audit["candidates"]},
                         {"primary-1", "worker-1", "worker-2", "worker-3"})
        for c in audit["candidates"]:
            self.assertTrue(c["reasons"], c)
        self.assertTrue(any(x.startswith("selected:mock-provider/worker-2")
                            for x in audit["reason_chain"]))
        self.assertIn("quota_state=known", blob)
        # No credential-shaped material anywhere in the audit record.
        for bad in ("password", "api_key", "bearer", "sk-"):
            self.assertNotIn(bad, blob.lower())

    def test_audit_log_records_selection_and_outcome(self):
        sel = QuotaSelector([acct("worker-1")])
        sel.select_and_reserve("t1", now=NOW)
        sel.record_outcome("t1", error_class=ErrorClass.RATE_LIMITED, now=NOW)
        log = sel.audit_log()
        self.assertEqual([e["event"] for e in log], ["selection", "outcome"])
        json.dumps(log)
        self.assertEqual(log[1]["action"], "retry_other_account")

    def test_ranking_deterministic_earliest_reset_then_remaining(self):
        sel = QuotaSelector([
            acct("worker-b", remaining=50.0, reset_at=NOW + timedelta(hours=2)),
            acct("worker-a", remaining=5.0, reset_at=NOW + timedelta(hours=1)),
        ])
        # Earliest reset (expiring quota) wins over larger remaining.
        self.assertEqual(sel.peek_select("t", now=NOW).selected_account_id,
                         "worker-a")
        sel2 = QuotaSelector([
            acct("worker-b", remaining=50.0), acct("worker-a", remaining=5.0)])
        self.assertEqual(sel2.peek_select("t", now=NOW).selected_account_id,
                         "worker-b")

    def test_credential_shaped_account_id_rejected(self):
        for bad in ("sk-live-123", "api_key=abc", "Bearer xyz"):
            with self.assertRaises(ValueError):
                acct(bad)

    def test_naive_datetime_rejected(self):
        with self.assertRaises(ValueError):
            acct(observed_at=datetime(2026, 12, 11, 12, 0))
        sel = QuotaSelector([acct()])
        with self.assertRaises(ValueError):
            sel.peek_select("t", now=datetime(2026, 12, 11, 12, 0))


class SameTaskRetryTests(unittest.TestCase):
    """Rev2 P0: retryable pre-submit failure -> same task_id reselects."""

    RETRYABLE = (
        ErrorClass.RATE_LIMITED, ErrorClass.QUOTA_EXHAUSTED,
        ErrorClass.AUTH_FAILED, ErrorClass.FORBIDDEN,
        ErrorClass.TRANSIENT, ErrorClass.PROVIDER_UNAVAILABLE,
        ErrorClass.NETWORK_PRE_SUBMIT, ErrorClass.TIMEOUT_PRE_SUBMIT,
    )

    def test_same_task_reselects_other_account_after_retryable_failure(self):
        for error in self.RETRYABLE:
            with self.subTest(error=error):
                sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
                first = sel.select_and_reserve("t1", now=NOW)
                self.assertEqual(first.selected_account_id, "worker-1")
                self.assertEqual(first.attempt_no, 1)
                d = sel.record_outcome("t1", error_class=error, now=NOW)
                self.assertTrue(d.may_switch_account and d.may_resend_task)
                self.assertEqual(d.attempt_no, 1)
                # Same task_id (not a new one) must get the other account:
                # cooldown / elimination / zeroed quota excludes worker-1.
                retry = sel.select_and_reserve("t1", now=NOW)
                self.assertTrue(retry.selected and retry.reserved, retry)
                self.assertFalse(retry.already_started)
                self.assertEqual(retry.selected_account_id, "worker-2")
                self.assertEqual(retry.attempt_no, 2)
                self.assertEqual(sel.active_count(), 1)
                # Attempt history is preserved and auditable, not overwritten.
                hist = sel.task_attempt_history("t1")
                self.assertEqual(len(hist), 2)
                self.assertEqual(hist[0].attempt_no, 1)
                self.assertEqual(hist[0].account_id, "worker-1")
                self.assertEqual(hist[0].error_class, error.value)
                self.assertEqual(hist[0].started_at, NOW)
                self.assertEqual(hist[0].outcome_at, NOW)
                self.assertTrue(hist[0].selection_reasons)
                self.assertTrue(any("selected:" in r
                                    for r in hist[0].selection_reasons))
                self.assertEqual(hist[1].attempt_no, 2)
                self.assertEqual(hist[1].account_id, "worker-2")
                self.assertEqual(hist[1].status, "running")
                audit = retry.to_audit_dict()
                self.assertEqual(audit["attempt_no"], 2)
                self.assertEqual(len(audit["attempt_history"]), 2)
                self.assertEqual(audit["attempt_history"][0]["error_class"],
                                 error.value)
                json.dumps(audit)
                # Second attempt can complete; history still intact.
                d2 = sel.record_outcome("t1", error_class=ErrorClass.NONE,
                                        now=NOW)
                self.assertEqual(d2.attempt_no, 2)
                self.assertEqual(len(sel.task_attempt_history("t1")), 2)
                self.assertEqual(sel.task_attempt_history("t1")[1].status,
                                 "completed")

    def test_retry_never_returns_to_failed_account_even_zero_cooldown(self):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
        sel.select_and_reserve("t1", now=NOW)
        sel.record_outcome("t1", error_class=ErrorClass.RATE_LIMITED,
                           now=NOW, retry_after_s=0)
        retry = sel.select_and_reserve("t1", now=NOW)
        self.assertEqual(retry.selected_account_id, "worker-2")
        self.assertTrue(any(x.startswith("previous_attempt_excluded")
                            for x in reasons_for(retry, "worker-1")))

    def test_repeated_failures_walk_accounts_and_keep_history(self):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2"),
                             acct("worker-3")])
        for expected in ("worker-1", "worker-2", "worker-3"):
            r = sel.select_and_reserve("t1", now=NOW)
            self.assertEqual(r.selected_account_id, expected)
            sel.record_outcome("t1", error_class=ErrorClass.TRANSIENT, now=NOW)
        # All accounts tried for this task: no silent reuse of any of them.
        r = sel.select_and_reserve("t1", now=NOW + timedelta(hours=1))
        self.assertFalse(r.selected)
        self.assertFalse(r.reserved)
        self.assertEqual(len(sel.task_attempt_history("t1")), 3)
        self.assertEqual([h.account_id for h in sel.task_attempt_history("t1")],
                         ["worker-1", "worker-2", "worker-3"])

    def test_peek_retry_does_not_create_attempt(self):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
        sel.select_and_reserve("t1", now=NOW)
        sel.record_outcome("t1", error_class=ErrorClass.RATE_LIMITED, now=NOW)
        peek = sel.peek_select("t1", now=NOW)
        self.assertEqual(peek.selected_account_id, "worker-2")
        self.assertEqual(peek.attempt_no, 2)
        self.assertFalse(peek.reserved)
        self.assertEqual(len(sel.task_attempt_history("t1")), 1)
        self.assertEqual(sel.active_count(), 0)
        retry = sel.select_and_reserve("t1", now=NOW)
        self.assertEqual(retry.selected_account_id, "worker-2")
        self.assertEqual(len(sel.task_attempt_history("t1")), 2)

    def test_completed_never_reselects_or_resends(self):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
        sel.select_and_reserve("t1", now=NOW)
        sel.record_outcome("t1", error_class=ErrorClass.NONE, now=NOW)
        again = sel.select_and_reserve("t1", now=NOW)
        self.assertTrue(again.already_started)
        self.assertFalse(again.reserved)
        self.assertEqual(again.selected_account_id, "worker-1")
        self.assertIn("assignment_status:completed", again.reason_chain)
        self.assertEqual(len(sel.task_attempt_history("t1")), 1)
        self.assertEqual(sel.active_count(), 0)

    def test_submission_unknown_and_unknown_error_never_reselect(self):
        for error in (ErrorClass.SUBMISSION_UNKNOWN, ErrorClass.UNKNOWN_ERROR):
            with self.subTest(error=error):
                sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
                sel.select_and_reserve("t1", now=NOW)
                sel.record_outcome("t1", error_class=error, now=NOW)
                again = sel.select_and_reserve("t1", now=NOW)
                self.assertTrue(again.already_started)
                self.assertEqual(again.selected_account_id, "worker-1")
                self.assertIn("assignment_status:submission_unknown",
                              again.reason_chain)
                self.assertEqual(len(sel.task_attempt_history("t1")), 1)

    def test_invalid_request_terminal_never_reselects(self):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
        sel.select_and_reserve("t1", now=NOW)
        sel.record_outcome("t1", error_class=ErrorClass.INVALID_REQUEST,
                           now=NOW)
        again = sel.select_and_reserve("t1", now=NOW)
        self.assertTrue(again.already_started)
        self.assertFalse(again.reserved)
        self.assertEqual(len(sel.task_attempt_history("t1")), 1)

    def test_pinned_retry_has_no_fallback(self):
        sel = QuotaSelector([
            acct("primary-1", kind=AccountKind.PRIMARY, remaining=5.0),
            acct("worker-1", remaining=100.0),
        ])
        sel.select_and_reserve("t1", now=NOW, pinned_account_id="primary-1")
        sel.record_outcome("t1", error_class=ErrorClass.RATE_LIMITED, now=NOW)
        retry = sel.select_and_reserve("t1", now=NOW,
                                       pinned_account_id="primary-1")
        self.assertFalse(retry.selected)  # pinned: no fallback to worker-1
        self.assertEqual(len(sel.task_attempt_history("t1")), 1)

    def test_reconciled_retry_preserves_history(self):
        sel = QuotaSelector([acct("worker-1"), acct("worker-2")])
        sel.select_and_reserve("t1", now=NOW)
        sel.record_outcome("t1", error_class=ErrorClass.SUBMISSION_UNKNOWN,
                           now=NOW)
        sel.reconcile_submission_unknown("t1", confirmed_not_submitted=True,
                                         now=NOW)
        retry = sel.select_and_reserve("t1", now=NOW)
        self.assertTrue(retry.selected and retry.reserved)
        self.assertEqual(retry.attempt_no, 2)
        hist = sel.task_attempt_history("t1")
        self.assertEqual(len(hist), 2)
        self.assertEqual(hist[0].error_class, "submission_unknown")


class QuotaUnitComparabilityTests(unittest.TestCase):
    """Rev2 P1: quota_unit comparability is enforced even when omitted."""

    def test_mixed_units_default_refused_not_compared(self):
        sel = QuotaSelector([
            acct("req-1", remaining=1.0, unit="requests"),
            acct("tok-1", remaining=100000.0, unit="tokens"),
        ])
        r = sel.peek_select("t", now=NOW)  # no quota_unit given
        self.assertFalse(r.selected)
        self.assertTrue(any(x.startswith("blocked_by:mixed_quota_units")
                            for x in r.reason_chain), r.reason_chain)
        for aid in ("req-1", "tok-1"):
            self.assertTrue(any(x.startswith("quota_unit_mixed")
                                for x in reasons_for(r, aid)), aid)
        # Reserving must refuse too, and reserve nothing.
        r2 = sel.select_and_reserve("t", now=NOW)
        self.assertFalse(r2.selected or r2.reserved)
        self.assertEqual(sel.active_count(), 0)

    def test_mixed_units_explicit_unit_splits_and_cost_boundary(self):
        sel = QuotaSelector([
            acct("req-1", remaining=3.0, unit="requests"),
            acct("tok-1", remaining=100000.0, unit="tokens"),
        ])
        r = sel.peek_select("t", now=NOW, cost=3.0, quota_unit="requests")
        self.assertEqual(r.selected_account_id, "req-1")
        # cost is in requests: 3.5 > 3 requests even though tokens are huge.
        r2 = sel.peek_select("t", now=NOW, cost=3.5, quota_unit="requests")
        self.assertFalse(r2.selected)
        r3 = sel.peek_select("t", now=NOW, cost=3.5, quota_unit="tokens")
        self.assertEqual(r3.selected_account_id, "tok-1")

    def test_unknown_unit_not_compared_with_known_even_if_opted_in(self):
        sel = QuotaSelector([
            acct("known-1", remaining=1.0, unit="requests"),
            acct("unknown-unit-1", remaining=999999.0, unit=None),
        ], SelectorPolicy(allow_unknown_quota=True))
        r = sel.peek_select("t", now=NOW)  # default unit
        self.assertEqual(r.selected_account_id, "known-1")
        cand = [c for c in r.candidates
                if c.account_id == "unknown-unit-1"][0]
        self.assertFalse(cand.eligible)
        self.assertTrue(any(x.startswith("quota_unit_unknown")
                            for x in cand.reasons), cand.reasons)
        # Explicit unit excludes unknown unit as well.
        r2 = sel.peek_select("t", now=NOW, quota_unit="requests")
        self.assertEqual(r2.selected_account_id, "known-1")
        cand2 = [c for c in r2.candidates
                 if c.account_id == "unknown-unit-1"][0]
        self.assertFalse(cand2.eligible)

    def test_unknown_quota_other_unit_excluded_not_blocking_known(self):
        sel = QuotaSelector([
            acct("known-1", remaining=1.0, unit="requests"),
            acct("unknown-tok-1", remaining=None, unit="tokens"),
        ], SelectorPolicy(allow_unknown_quota=True))
        r = sel.peek_select("t", now=NOW)
        self.assertEqual(r.selected_account_id, "known-1")
        cand = [c for c in r.candidates
                if c.account_id == "unknown-tok-1"][0]
        self.assertFalse(cand.eligible)

    def test_only_unknown_unit_opt_in_ranking_ignores_remaining(self):
        sel = QuotaSelector([
            acct("unknown-b", remaining=100000.0, unit=None),
            acct("unknown-a", remaining=1.0, unit=None),
        ], SelectorPolicy(allow_unknown_quota=True))
        r = sel.peek_select("t", now=NOW)
        # remaining numbers have no unit: must not drive ranking.
        self.assertEqual(r.selected_account_id, "unknown-a")

    def test_blocked_candidate_unit_does_not_poison_pool(self):
        # Primary (fixed, excluded) in tokens must not block requests worker.
        sel = QuotaSelector([
            acct("primary-1", kind=AccountKind.PRIMARY, remaining=999.0,
                 unit="tokens"),
            acct("worker-1", remaining=1.0, unit="requests"),
        ])
        self.assertEqual(sel.peek_select("t", now=NOW).selected_account_id,
                         "worker-1")
        # Cooldown candidate in another unit likewise.
        sel2 = QuotaSelector([
            acct("tok-1", remaining=999.0, unit="tokens",
                 cooldown_until=NOW + timedelta(hours=1)),
            acct("req-1", remaining=1.0, unit="requests"),
        ])
        self.assertEqual(sel2.peek_select("t", now=NOW).selected_account_id,
                         "req-1")

    def test_mixed_stale_opt_in_vs_known_default_refused(self):
        sel = QuotaSelector([
            acct("req-1", remaining=1.0, unit="requests", observed_at=NOW),
            acct("tok-1", remaining=999.0, unit="tokens",
                 observed_at=NOW - timedelta(hours=2)),
        ], SelectorPolicy(allow_stale_quota=True))
        r = sel.peek_select("t", now=NOW)
        self.assertFalse(r.selected)
        self.assertTrue(any(x.startswith("blocked_by:mixed_quota_units")
                            for x in r.reason_chain))


class ValidationHardeningTests(unittest.TestCase):
    """Rev2 minor: finite/non-negative cooldowns, Enum type checks."""

    def test_policy_cooldowns_must_be_finite_non_negative(self):
        for field_name in ("rate_limit_cooldown_s", "transient_cooldown_s",
                           "unknown_error_cooldown_s",
                           "quota_exhausted_fallback_cooldown_s"):
            for bad in (-1.0, float("nan"), float("inf"), float("-inf")):
                with self.subTest(field=field_name, bad=bad):
                    with self.assertRaises(ValueError):
                        SelectorPolicy(**{field_name: bad})
        SelectorPolicy(rate_limit_cooldown_s=0)  # zero is allowed

    def test_retry_after_must_be_finite_non_negative(self):
        for bad in (-1.0, float("nan"), float("inf")):
            with self.subTest(bad=bad):
                sel = QuotaSelector([acct("worker-1")])
                sel.select_and_reserve("t1", now=NOW)
                with self.assertRaises(ValueError):
                    sel.record_outcome("t1",
                                       error_class=ErrorClass.RATE_LIMITED,
                                       now=NOW, retry_after_s=bad)
                # Failed validation must not consume the running attempt.
                d = sel.record_outcome("t1", error_class=ErrorClass.NONE,
                                       now=NOW)
                self.assertEqual(d.action, OutcomeAction.COMPLETED)

    def test_account_quota_enum_fields_type_checked(self):
        base = dict(provider="mock-provider", account_id="worker-1",
                    remaining=1.0, quota_unit="requests", observed_at=NOW)
        with self.assertRaises(TypeError):
            AccountQuota(kind="worker", **base)
        with self.assertRaises(TypeError):
            AccountQuota(kind=AccountKind.WORKER, source="mock", **base)
        with self.assertRaises(TypeError):
            AccountQuota(kind=AccountKind.WORKER,
                         last_error_class="none", **base)

    def test_record_outcome_error_class_type_checked(self):
        sel = QuotaSelector([acct("worker-1")])
        sel.select_and_reserve("t1", now=NOW)
        with self.assertRaises(TypeError):
            sel.record_outcome("t1", error_class="rate_limited", now=NOW)

    def test_blank_quota_unit_rejected(self):
        with self.assertRaises(ValueError):
            acct(unit="")
        sel = QuotaSelector([acct("worker-1")])
        with self.assertRaises(ValueError):
            sel.peek_select("t", now=NOW, quota_unit="")


if __name__ == "__main__":
    unittest.main()
