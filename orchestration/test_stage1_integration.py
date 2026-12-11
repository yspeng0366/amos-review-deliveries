#!/usr/bin/env python3
"""Stage1 lane A contract tests: P1 dedup+quota composed with P2 bounded.

Offline/deterministic: every test runs with socket creation, DNS and
connect patched to raise, a fixed clock, tmp-dir context ledger, and
the deterministic fake adapter.  Run:

    PYTHONDONTWRITEBYTECODE=1 python3 -m unittest \
        test_stage1_integration -v
"""

import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path.home() / "workspace" / "amos-review-deliveries"))

from orchestration.adapter_contract import (  # noqa: E402
    AdapterErrorClass,
    AdapterResult,
    AdapterState,
    Evidence,
    EvidenceKind,
    TransportKind,
)
from orchestration.bounded import (  # noqa: E402
    BoundedOrchestrator,
    CancelToken,
    MemberStatus,
    ReviewOpinion,
    RunStatus,
    TaskContract,
)
from orchestration.context_fingerprint import (  # noqa: E402
    ContextDeduper,
    SendNotDeliveredError,
    fingerprint as context_fingerprint,
)
from orchestration.quota_selector import (  # noqa: E402
    AccountKind,
    AccountQuota,
    QuotaSelector,
    SelectorPolicy,
)

from stage1_integration import (  # noqa: E402
    MemberPlan,
    Stage1ConflictError,
    Stage1ExpiredError,
    Stage1Integration,
    Stage1ValidationError,
)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
PROVIDER = "mock-provider"
SNAPSHOT = {"goal": "stage1", "items": [1, 2, 3]}


def bundle(role="worker", revision=1, summary="do the thing"):
    return {
        "shared_context": "shared facts",
        "role": role,
        "skills": ["review", "code"],
        "task_summary": summary,
        "version": {"context_revision": revision},
    }


def account(account_id, remaining=10.0, unit="requests", kind=AccountKind.WORKER,
            observed_at=NOW, **kw):
    return AccountQuota(
        provider=PROVIDER, account_id=account_id, kind=kind,
        remaining=remaining, quota_unit=unit, observed_at=observed_at, **kw)


def workers(n=4, remaining=10.0):
    # Decreasing remaining makes selection order worker-1, worker-2, ...
    return [account(f"worker-{i + 1}", remaining=remaining - i)
            for i in range(n)]


def plan(member_id, output=None, **kw):
    kw.setdefault("bundle", bundle(role=member_id))
    if output is None and "responder" not in kw:
        output = {"value": member_id}
    return MemberPlan(member_id=member_id, session_id=f"s-{member_id}",
                      output=output, **kw)


def opinion(recommendation="approve", findings=("ok",), **extra):
    data = {"recommendation": recommendation, "comments": "looks fine",
            "findings": list(findings)
            if isinstance(findings, (list, tuple)) else findings}
    data.update(extra)
    return data


class Stage1TestCase(unittest.TestCase):
    def setUp(self):
        # Zero-network proof: any socket/DNS/connect attempt fails loudly.
        self._patchers = [
            mock.patch.object(socket, "socket",
                              side_effect=AssertionError("socket blocked")),
            mock.patch.object(socket, "create_connection",
                              side_effect=AssertionError("connect blocked")),
            mock.patch.object(socket, "getaddrinfo",
                              side_effect=AssertionError("dns blocked")),
            mock.patch.object(socket, "socketpair",
                              side_effect=AssertionError("socketpair blocked")),
        ]
        for patcher in self._patchers:
            patcher.start()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        for patcher in self._patchers:
            self.addCleanup(patcher.stop)
        self._counter = 0

    def make(self, accounts=None, policy=None, orchestrator=None,
             adapter_factory=None, context_sender=None, clock=None,
             max_polls=8):
        self._counter += 1
        deduper = ContextDeduper(
            str(Path(self._tmp.name) / f"ledger-{self._counter}.sqlite3"))
        selector = QuotaSelector(
            accounts if accounts is not None else workers(), policy)
        integration = Stage1Integration(
            deduper=deduper, quota_selector=selector,
            orchestrator=orchestrator or BoundedOrchestrator(max_parallel=4),
            adapter_factory=adapter_factory,
            context_sender=context_sender,
            clock=clock or (lambda: NOW), max_polls=max_polls)
        return integration, deduper, selector

    def events_for(self, integration, member_id, kind=None):
        return [e for e in integration.adapter_events
                if e["member_id"] == member_id
                and (kind is None or e["kind"] == kind)]

    def assert_no_side_effects(self, integration, selector):
        self.assertEqual(integration.adapter_events, ())
        self.assertEqual(integration.delivered_contexts, ())
        self.assertEqual(selector.active_count(), 0)


class OfflineAndSuccessTests(Stage1TestCase):
    def test_socket_blocked_and_parallel_success(self):
        with self.assertRaises(AssertionError):
            socket.socket()
        integration, _, selector = self.make()
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a"), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertTrue(result.succeeded)
        for member in ("a", "b"):
            record = result.record_for(member)
            self.assertEqual(record.status, "succeeded")
            self.assertEqual(record.context_action, "full")
            self.assertEqual(record.adapter_states,
                             ("submitted", "response_observed", "completed"))
            self.assertEqual(record.submit_calls, 1)
            self.assertEqual(record.poll_calls, 2)
            self.assertEqual(record.quota_outcome, "none")
            self.assertEqual(
                result.bounded.outcome_for(member).output,
                {"value": member})
        # Distinct accounts, cost decremented exactly once each.
        accounts = {result.record_for(m).account_id for m in ("a", "b")}
        self.assertEqual(accounts, {"worker-1", "worker-2"})
        self.assertEqual(
            selector.account_snapshot(PROVIDER, "worker-1").remaining, 9.0)
        json.dumps(result.to_dict())  # audit view is JSON-serialisable

    def test_deterministic_replay_across_fresh_instances(self):
        dicts = []
        for _ in range(2):
            integration, _, _ = self.make()
            result = integration.run_parallel(
                task_id="task-det", members=[plan("a"), plan("b")],
                input_snapshot=SNAPSHOT, now=NOW)
            dicts.append(result.to_dict())
        self.assertEqual(dicts[0], dicts[1])

    def test_cost_decremented_in_quota_unit(self):
        integration, _, selector = self.make(
            accounts=[account("worker-1", remaining=10.0)])
        result = integration.run_parallel(
            task_id="task-cost", members=[plan("a", cost=2.5)],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertTrue(result.succeeded)
        self.assertEqual(
            selector.account_snapshot(PROVIDER, "worker-1").remaining, 7.5)


class IdempotencyTests(Stage1TestCase):
    def test_duplicate_same_key_returns_cached_no_new_side_effects(self):
        integration, _, selector = self.make()
        kwargs = dict(task_id="task-1", members=[plan("a")],
                      input_snapshot=SNAPSHOT, now=NOW,
                      idempotency_key="key-1")
        first = integration.run_parallel(**kwargs)
        events = integration.adapter_events
        second = integration.run_parallel(**kwargs)
        self.assertIs(first, second)
        self.assertEqual(integration.adapter_events, events)
        self.assertEqual(len(integration.delivered_contexts), 1)
        self.assertEqual(
            selector.account_snapshot(PROVIDER, "worker-1").remaining, 9.0)

    def test_duplicate_default_key_is_idempotent(self):
        integration, _, _ = self.make()
        kwargs = dict(task_id="task-1", members=[plan("a")],
                      input_snapshot=SNAPSHOT, now=NOW)
        first = integration.run_parallel(**kwargs)
        second = integration.run_parallel(**kwargs)
        self.assertIs(first, second)
        self.assertEqual(len(self.events_for(integration, "a", "submit")), 1)

    def test_concurrent_duplicate_submits_provider_once(self):
        started, release = threading.Event(), threading.Event()

        def responder(request, adapter_result):
            started.set()
            release.wait(5)
            return {"value": "a"}

        integration, _, _ = self.make()
        kwargs = dict(task_id="task-1",
                      members=[plan("a", responder=responder)],
                      input_snapshot=SNAPSHOT, now=NOW,
                      idempotency_key="key-concurrent")
        box = {}
        threads = [threading.Thread(
            target=lambda i=i: box.setdefault(
                i, integration.run_parallel(**kwargs)))
            for i in range(2)]
        for thread in threads:
            thread.start()
        self.assertTrue(started.wait(5))
        time.sleep(0.2)  # second caller is queued behind the first
        release.set()
        for thread in threads:
            thread.join(5)
        self.assertIs(box[0], box[1])
        self.assertEqual(len(self.events_for(integration, "a", "submit")), 1)
        self.assertEqual(len(integration.delivered_contexts), 1)

    def test_same_key_different_payload_conflicts_closed(self):
        integration, _, _ = self.make()
        integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW, idempotency_key="key-1")
        events = integration.adapter_events
        with self.assertRaises(Stage1ConflictError):
            integration.run_parallel(
                task_id="task-1", members=[plan("a", output={"value": "x"})],
                input_snapshot=SNAPSHOT, now=NOW, idempotency_key="key-1")
        self.assertEqual(integration.adapter_events, events)

    def test_task_identity_change_on_retry_conflicts(self):
        integration, _, _ = self.make()
        integration.run_parallel(task_id="task-1", members=[plan("a")],
                                 input_snapshot=SNAPSHOT, now=NOW)
        with self.assertRaises(Stage1ConflictError):
            integration.run_parallel(
                task_id="task-1", members=[plan("a")],
                input_snapshot={"goal": "changed"}, now=NOW, attempt=2)
        self.assertEqual(len(self.events_for(integration, "a", "submit")), 1)

    def test_attempt_sequence_enforced(self):
        integration, _, selector = self.make()
        with self.assertRaises(Stage1ConflictError):
            integration.run_parallel(task_id="task-1", members=[plan("a")],
                                     input_snapshot=SNAPSHOT, now=NOW,
                                     attempt=2)
        self.assert_no_side_effects(integration, selector)
        integration.run_parallel(task_id="task-1", members=[plan("a")],
                                 input_snapshot=SNAPSHOT, now=NOW)
        with self.assertRaises(Stage1ConflictError):
            integration.run_parallel(task_id="task-1", members=[plan("a")],
                                     input_snapshot=SNAPSHOT, now=NOW,
                                     attempt=3,
                                     idempotency_key="skip-attempt")

    def test_completed_member_replayed_not_resubmitted_on_retry(self):
        integration, _, _ = self.make()
        failing = plan("b", adapter_outcome=AdapterState.FAILED,
                       adapter_error_class=AdapterErrorClass.RATE_LIMITED,
                       retry_after_s=60)
        first = integration.run_parallel(
            task_id="task-1", members=[plan("a"), failing],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(first.status, RunStatus.PARTIAL)
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a"), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(seconds=61),
            attempt=2)
        self.assertEqual(second.status, RunStatus.SUCCEEDED)
        self.assertEqual(second.record_for("a").status, "already_completed")
        self.assertEqual(second.record_for("a").submit_calls, 0)
        self.assertEqual(len(self.events_for(integration, "a", "submit")), 1)
        self.assertEqual(second.bounded.outcome_for("a").output,
                         {"value": "a"})
        # b retried on a different account than its failed attempt.
        self.assertNotEqual(first.record_for("b").account_id,
                            second.record_for("b").account_id)

    def test_fingerprint_change_after_completion_fails_closed(self):
        integration, _, _ = self.make()
        failing = plan("b", adapter_outcome=AdapterState.FAILED,
                       adapter_error_class=AdapterErrorClass.RATE_LIMITED)
        integration.run_parallel(task_id="task-1",
                                 members=[plan("a"), failing],
                                 input_snapshot=SNAPSHOT, now=NOW)
        second = integration.run_parallel(
            task_id="task-1",
            members=[plan("a", bundle=bundle(role="a-changed")), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(seconds=61),
            attempt=2)
        self.assertEqual(second.status, RunStatus.PARTIAL)
        self.assertEqual(second.record_for("a").status, "already_started")
        self.assertEqual(len(self.events_for(integration, "a", "submit")), 1)
        self.assertEqual(second.record_for("b").status, "succeeded")


class FingerprintTests(Stage1TestCase):
    def _rate_limited_first(self, integration, member_plan):
        return integration.run_parallel(
            task_id="task-1", members=[member_plan],
            input_snapshot=SNAPSHOT, now=NOW)

    def test_fingerprint_change_sends_incremental_only(self):
        integration, _, _ = self.make()
        first_plan = plan(
            "a", bundle=bundle(role="a-v1"),
            adapter_outcome=AdapterState.FAILED,
            adapter_error_class=AdapterErrorClass.RATE_LIMITED,
            retry_after_s=60)
        first = self._rate_limited_first(integration, first_plan)
        self.assertEqual(first.record_for("a").context_action, "full")
        changed = bundle(role="a-v2")
        self.assertNotEqual(context_fingerprint(first_plan.bundle),
                            context_fingerprint(changed))
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a", bundle=changed)],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(seconds=61),
            attempt=2)
        record = second.record_for("a")
        self.assertTrue(second.succeeded)
        self.assertEqual(record.context_action, "incremental")
        self.assertEqual(record.changed_sections, ("role",))
        self.assertNotEqual(first.record_for("a").account_id,
                            record.account_id)
        actions = [d["action"] for d in integration.delivered_contexts]
        self.assertEqual(actions, ["full", "incremental"])

    def test_unchanged_fingerprint_retry_is_reference_no_resend(self):
        integration, _, _ = self.make()
        first_plan = plan(
            "a", adapter_outcome=AdapterState.FAILED,
            adapter_error_class=AdapterErrorClass.RATE_LIMITED)
        self._rate_limited_first(integration, first_plan)
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(seconds=61),
            attempt=2)
        self.assertTrue(second.succeeded)
        self.assertEqual(second.record_for("a").context_action, "reference")
        # Context body sent exactly once across both attempts.
        self.assertEqual(len(integration.delivered_contexts), 1)

    def test_context_not_reused_across_tasks(self):
        integration, _, _ = self.make()
        integration.run_parallel(task_id="task-1", members=[plan("a")],
                                 input_snapshot=SNAPSHOT, now=NOW)
        second = integration.run_parallel(task_id="task-2",
                                          members=[plan("a")],
                                          input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(second.record_for("a").context_action, "full")
        self.assertEqual(len(integration.delivered_contexts), 2)


class QuotaTests(Stage1TestCase):
    def test_explicit_quota_unit_selects_only_that_unit(self):
        integration, _, _ = self.make(accounts=[
            account("token-rich", remaining=10 ** 9, unit="tokens"),
            account("request-poor", remaining=5, unit="requests")])
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a", quota_unit="requests")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertTrue(result.succeeded)
        self.assertEqual(result.record_for("a").account_id, "request-poor")

    def test_mixed_units_without_unit_fail_closed(self):
        integration, _, selector = self.make(accounts=[
            account("worker-1", unit="requests"),
            account("worker-2", unit="tokens")])
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a", quota_unit=None)],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(result.record_for("a").status, "no_quota")
        self.assertTrue(any("mixed" in r for r in
                            result.record_for("a").selection_reasons))
        self.assert_no_side_effects(integration, selector)

    def test_unknown_unit_never_compared_with_known(self):
        integration, _, selector = self.make(accounts=[
            account("worker-1", remaining=100, unit=None)])
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a", quota_unit="requests")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "no_quota")
        self.assert_no_side_effects(integration, selector)

    def test_over_quota_member_isolated_no_provider_no_context(self):
        integration, _, _ = self.make(
            accounts=[account("worker-1", remaining=5),
                      account("worker-2", remaining=5)])
        result = integration.run_parallel(
            task_id="task-1",
            members=[plan("a", cost=99), plan("b", cost=1)],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(result.record_for("a").status, "no_quota")
        self.assertEqual(result.record_for("b").status, "succeeded")
        self.assertEqual(self.events_for(integration, "a"), [])
        self.assertEqual(
            [d["member_id"] for d in integration.delivered_contexts], ["b"])

    def test_unknown_quota_is_not_unlimited(self):
        integration, _, selector = self.make(
            accounts=[account("worker-1", remaining=None)])
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "no_quota")
        self.assert_no_side_effects(integration, selector)

    def test_stale_boundary_exactly_stale_after_is_fresh(self):
        fresh, _, _ = self.make(accounts=[account(
            "worker-1", observed_at=NOW - timedelta(minutes=15))])
        result = fresh.run_parallel(task_id="task-1", members=[plan("a")],
                                    input_snapshot=SNAPSHOT, now=NOW)
        self.assertTrue(result.succeeded)
        stale, _, selector = self.make(accounts=[account(
            "worker-1",
            observed_at=NOW - timedelta(minutes=15, seconds=1))])
        result = stale.run_parallel(task_id="task-1", members=[plan("a")],
                                    input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "no_quota")
        self.assert_no_side_effects(stale, selector)

    def test_reset_boundary_makes_pre_reset_observation_stale(self):
        integration, _, selector = self.make(accounts=[account(
            "worker-1", observed_at=NOW - timedelta(minutes=10),
            reset_at=NOW)])
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "no_quota")
        self.assert_no_side_effects(integration, selector)

    def test_cooldown_boundary_expires_exactly_at_until(self):
        integration, _, _ = self.make(accounts=[account(
            "worker-1", cooldown_until=NOW + timedelta(seconds=60))])
        first = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(seconds=59))
        self.assertEqual(first.record_for("a").status, "no_quota")
        self.assertEqual(integration.adapter_events, ())
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(seconds=60),
            attempt=2)
        self.assertTrue(second.succeeded)
        self.assertEqual(second.record_for("a").context_action, "full")

    def test_primary_never_auto_rotated_but_pinnable(self):
        primary = account("primary-1", kind=AccountKind.PRIMARY)
        integration, _, selector = self.make(accounts=[primary])
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "no_quota")
        self.assert_no_side_effects(integration, selector)
        pinned, _, _ = self.make(accounts=[
            account("primary-1", kind=AccountKind.PRIMARY)])
        result = pinned.run_parallel(
            task_id="task-1",
            members=[plan("a", pinned_account_id="primary-1",
                          pinned_provider=PROVIDER)],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertTrue(result.succeeded)
        self.assertEqual(result.record_for("a").account_id, "primary-1")

    def test_quota_parallel_cap_blocks_second_reservation(self):
        release = threading.Event()
        factory_entered = threading.Event()

        def factory(member_plan, provider, account_id, now):
            from stage1_integration import DeterministicFakeAdapter
            if member_plan.member_id == "a":
                factory_entered.set()
                release.wait(5)
            return DeterministicFakeAdapter(
                provider=provider, account_key=account_id,
                plan=member_plan, base_time=now)

        integration, _, _ = self.make(
            policy=SelectorPolicy(max_parallel=1),
            adapter_factory=factory)
        box = {}
        thread = threading.Thread(target=lambda: box.setdefault(
            "result", integration.run_parallel(
                task_id="task-1", members=[plan("a"), plan("b")],
                input_snapshot=SNAPSHOT, now=NOW)))
        thread.start()
        self.assertTrue(factory_entered.wait(5))
        time.sleep(0.3)  # b attempts selection while a holds the cap slot
        release.set()
        thread.join(5)
        result = box["result"]
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(result.record_for("a").status, "succeeded")
        self.assertEqual(result.record_for("b").status, "no_quota")
        self.assertEqual(self.events_for(integration, "b", "submit"), [])


class AdapterTerminalTests(Stage1TestCase):
    def test_failed_terminal_no_poll_and_retry_other_account(self):
        integration, _, _ = self.make()
        first = integration.run_parallel(
            task_id="task-1",
            members=[plan("a", adapter_outcome=AdapterState.FAILED,
                          adapter_error_class=AdapterErrorClass.RATE_LIMITED,
                          retry_after_s=30)],
            input_snapshot=SNAPSHOT, now=NOW)
        record = first.record_for("a")
        self.assertEqual(record.adapter_states, ("failed",))
        self.assertEqual(record.poll_calls, 0)
        self.assertEqual(record.quota_outcome, "rate_limited")
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(seconds=31),
            attempt=2)
        self.assertTrue(second.succeeded)
        self.assertNotEqual(record.account_id,
                            second.record_for("a").account_id)

    def test_submission_unknown_fail_closed_no_resend(self):
        integration, _, selector = self.make()
        first = integration.run_parallel(
            task_id="task-1",
            members=[plan("a",
                          adapter_outcome=AdapterState.SUBMISSION_UNKNOWN)],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(first.record_for("a").status, "submission_unknown")
        self.assertEqual(first.record_for("a").adapter_states,
                         ("submission_unknown",))
        self.assertEqual(selector.active_count(), 1)  # mutex retained
        events = integration.adapter_events
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(hours=1), attempt=2)
        self.assertEqual(second.record_for("a").status, "already_started")
        self.assertEqual(integration.adapter_events, events)
        self.assertEqual(len(integration.delivered_contexts), 1)
        history = selector.task_attempt_history("task-1:a")
        self.assertEqual(history[-1].status, "submission_unknown")

    def test_transient_failure_fails_closed_not_retryable(self):
        integration, _, selector = self.make()
        first = integration.run_parallel(
            task_id="task-1",
            members=[plan("a", adapter_outcome=AdapterState.FAILED,
                          adapter_error_class=AdapterErrorClass.TRANSIENT)],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(first.record_for("a").status, "submission_unknown")
        self.assertEqual(first.record_for("a").quota_outcome,
                         "submission_unknown")
        self.assertEqual(selector.active_count(), 1)

    def test_invalid_request_terminal_no_retry(self):
        integration, _, _ = self.make()
        integration.run_parallel(
            task_id="task-1",
            members=[plan(
                "a", adapter_outcome=AdapterState.FAILED,
                adapter_error_class=AdapterErrorClass.INVALID_REQUEST)],
            input_snapshot=SNAPSHOT, now=NOW)
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(hours=1), attempt=2)
        self.assertEqual(second.record_for("a").status, "already_started")
        self.assertEqual(len(self.events_for(integration, "a", "submit")), 1)

    def test_auth_failure_eliminates_and_retry_switches(self):
        integration, _, selector = self.make()
        first = integration.run_parallel(
            task_id="task-1",
            members=[plan("a", adapter_outcome=AdapterState.FAILED,
                          adapter_error_class=AdapterErrorClass.AUTH_FAILED)],
            input_snapshot=SNAPSHOT, now=NOW)
        eliminated = first.record_for("a").account_id
        self.assertTrue(
            selector.account_snapshot(PROVIDER, eliminated).eliminated)
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW, attempt=2)
        self.assertTrue(second.succeeded)
        self.assertNotEqual(second.record_for("a").account_id, eliminated)

    def test_malformed_adapter_snapshot_isolated_fail_closed(self):
        class BadAdapter:
            provider = PROVIDER

            def __init__(self, account_key):
                self.account_key = account_key

            def submit(self, task_id, run_id):
                return {"state": "completed"}  # not an AdapterResult

            def poll(self, task_id, run_id):  # pragma: no cover
                raise AssertionError("poll must not be called")

        def factory(member_plan, provider, account_id, now):
            if member_plan.member_id == "a":
                return BadAdapter(account_id)
            from stage1_integration import DeterministicFakeAdapter
            return DeterministicFakeAdapter(
                provider=provider, account_key=account_id,
                plan=member_plan, base_time=now)

        integration, _, selector = self.make(adapter_factory=factory)
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a"), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(result.record_for("a").status, "submission_unknown")
        self.assertEqual(result.record_for("b").status, "succeeded")
        self.assertEqual(selector.active_count(), 1)

    def test_adapter_identity_mismatch_never_submits(self):
        class WrongIdentity:
            provider = PROVIDER
            account_key = "someone-else"

            def submit(self, task_id, run_id):  # pragma: no cover
                raise AssertionError("submit must not be called")

            def poll(self, task_id, run_id):  # pragma: no cover
                raise AssertionError("poll must not be called")

        integration, _, _ = self.make(
            adapter_factory=lambda p, provider, account_id, now:
            WrongIdentity())
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "failed")
        self.assertEqual(result.record_for("a").quota_outcome,
                         "invalid_request")
        self.assertEqual(self.events_for(integration, "a", "submit"), [])

    def test_illegal_transition_fails_closed(self):
        def snapshot(state, account_id, run_id, tick):
            at = NOW + timedelta(seconds=tick)
            kw = dict(provider=PROVIDER, account_key=account_id,
                      task_id="task-1", run_id=run_id,
                      transport_kind=TransportKind.OFFICIAL_API,
                      state=state, observed_at=at,
                      submission_attempted_at=NOW, submitted_at=NOW,
                      submission_evidence=Evidence(
                          EvidenceKind.API_ACK, NOW, "ack"))
            if state is AdapterState.RESPONSE_OBSERVED:
                kw.update(response_observed_at=at,
                          response_evidence=Evidence(
                              EvidenceKind.API_RESPONSE, at, "resp"))
            return AdapterResult(**kw)

        class Regressing:
            provider = PROVIDER

            def __init__(self, account_key):
                self.account_key = account_key

            def submit(self, task_id, run_id):
                return snapshot(AdapterState.RESPONSE_OBSERVED,
                                self.account_key, run_id, 1)

            def poll(self, task_id, run_id):
                # response_observed -> submitted is an illegal regression.
                return snapshot(AdapterState.SUBMITTED,
                                self.account_key, run_id, 2)

        integration, _, selector = self.make(
            adapter_factory=lambda p, provider, account_id, now:
            Regressing(account_id))
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "submission_unknown")
        self.assertEqual(selector.active_count(), 1)

    def test_submit_exception_is_submission_unknown(self):
        class Exploding:
            provider = PROVIDER

            def __init__(self, account_key):
                self.account_key = account_key

            def submit(self, task_id, run_id):
                raise RuntimeError("connection dropped mid-submit")

            def poll(self, task_id, run_id):  # pragma: no cover
                raise AssertionError("poll must not be called")

        integration, _, selector = self.make(
            adapter_factory=lambda p, provider, account_id, now:
            Exploding(account_id))
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.record_for("a").status, "submission_unknown")
        self.assertEqual(selector.active_count(), 1)
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(hours=1), attempt=2)
        self.assertEqual(second.record_for("a").status, "already_started")
        self.assertEqual(len(self.events_for(integration, "a", "submit")), 1)

    def test_non_terminal_after_max_polls_no_resend(self):
        class Stuck:
            provider = PROVIDER

            def __init__(self, account_key):
                self.account_key = account_key
                self._snapshot = None

            def _make(self, run_id):
                return AdapterResult(
                    provider=PROVIDER, account_key=self.account_key,
                    task_id="task-1", run_id=run_id,
                    transport_kind=TransportKind.OFFICIAL_API,
                    state=AdapterState.SUBMITTED, observed_at=NOW,
                    submission_attempted_at=NOW, submitted_at=NOW,
                    submission_evidence=Evidence(
                        EvidenceKind.API_ACK, NOW, "ack"))

            def submit(self, task_id, run_id):
                self._snapshot = self._make(run_id)
                return self._snapshot

            def poll(self, task_id, run_id):
                return self._snapshot

        integration, _, _ = self.make(
            max_polls=2,
            adapter_factory=lambda p, provider, account_id, now:
            Stuck(account_id))
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        record = result.record_for("a")
        self.assertEqual(record.status, "submission_unknown")
        self.assertEqual(record.submit_calls, 1)
        self.assertEqual(record.poll_calls, 2)


class DeadlineCancelTests(Stage1TestCase):
    def _gated_plan(self, started, release):
        def responder(request, adapter_result):
            started.set()
            release.wait(5)
            return {"value": "a"}
        return plan("a", responder=responder)

    def test_deadline_terminalised_queued_member_never_calls_provider(self):
        started, release = threading.Event(), threading.Event()
        integration, deduper, selector = self.make(
            orchestrator=BoundedOrchestrator(max_parallel=1))
        result = integration.run_parallel(
            task_id="task-1",
            members=[self._gated_plan(started, release), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW, overall_timeout_s=0.3)
        self.assertTrue(started.is_set())
        self.assertEqual(result.status, RunStatus.TIMED_OUT)
        self.assertEqual(result.bounded.outcome_for("b").status,
                         MemberStatus.TIMED_OUT)
        self.assertEqual(self.events_for(integration, "b"), [])
        release.set()
        time.sleep(0.4)  # zombie a finishes; b must still never start
        self.assertEqual(self.events_for(integration, "b"), [])
        with self.assertRaises(KeyError):
            selector.task_attempt_history("task-1:b")
        self.assertEqual(
            deduper.plan("task-1", "b", bundle(role="b")).action, "full")

    def test_cancel_terminalised_queued_member_never_calls_provider(self):
        started, release = threading.Event(), threading.Event()
        integration, _, selector = self.make(
            orchestrator=BoundedOrchestrator(max_parallel=1))
        token = CancelToken()
        box = {}
        thread = threading.Thread(target=lambda: box.setdefault(
            "result", integration.run_parallel(
                task_id="task-1",
                members=[self._gated_plan(started, release), plan("b")],
                input_snapshot=SNAPSHOT, now=NOW, cancel_token=token)))
        thread.start()
        self.assertTrue(started.wait(5))
        token.cancel()
        thread.join(5)
        result = box["result"]
        self.assertEqual(result.status, RunStatus.CANCELLED)
        self.assertEqual(result.bounded.outcome_for("b").status,
                         MemberStatus.CANCELLED)
        release.set()
        time.sleep(0.4)
        self.assertEqual(self.events_for(integration, "b"), [])
        with self.assertRaises(KeyError):
            selector.task_attempt_history("task-1:b")

    def test_pre_cancelled_no_side_effects_then_retry_succeeds(self):
        integration, _, selector = self.make()
        token = CancelToken()
        token.cancel()
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a"), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW, cancel_token=token)
        self.assertEqual(result.status, RunStatus.CANCELLED)
        self.assert_no_side_effects(integration, selector)
        retry = integration.run_parallel(
            task_id="task-1", members=[plan("a"), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW, attempt=2)
        self.assertTrue(retry.succeeded)

    def test_member_timeout_isolated(self):
        started, release = threading.Event(), threading.Event()
        integration, _, _ = self.make()
        result = integration.run_parallel(
            task_id="task-1",
            members=[self._gated_plan(started, release), plan("b")],
            input_snapshot=SNAPSHOT, now=NOW, member_timeout_s=0.2)
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(result.bounded.outcome_for("a").status,
                         MemberStatus.TIMED_OUT)
        self.assertEqual(result.bounded.outcome_for("b").status,
                         MemberStatus.SUCCEEDED)
        release.set()
        time.sleep(0.2)

    def test_review_deadline_skips_reviewers_no_provider_call(self):
        started, release = threading.Event(), threading.Event()
        integration, _, _ = self.make(
            orchestrator=BoundedOrchestrator(max_parallel=2))
        result = integration.run_review(
            task_id="task-1", author=self._gated_plan(started, release),
            reviewers=[plan("r1", output=opinion())],
            contract=TaskContract(permissions=("read",),
                                  acceptance_criteria=("correct",)),
            input_snapshot=SNAPSHOT, now=NOW, overall_timeout_s=0.3)
        self.assertEqual(result.bounded.outcome_for("r1").status,
                         MemberStatus.SKIPPED)
        self.assertIsNone(result.bounded.final_verdict)
        release.set()
        time.sleep(0.4)
        self.assertEqual(self.events_for(integration, "r1"), [])


class ReviewTests(Stage1TestCase):
    CONTRACT = TaskContract(permissions=("read", "comment"),
                            acceptance_criteria=("correct", "bounded"))

    def run_review(self, integration, author=None, reviewers=None, **kw):
        return integration.run_review(
            task_id=kw.pop("task_id", "task-1"),
            author=author or plan("author", output={"draft": "v1"}),
            reviewers=reviewers or [plan("r1", output=opinion()),
                                    plan("r2", output=opinion())],
            contract=self.CONTRACT, input_snapshot=SNAPSHOT, now=NOW, **kw)

    def test_review_success_opinions_bound_and_verdict_separate(self):
        integration, _, _ = self.make()
        result = self.run_review(integration)
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual([o.member_id for o in result.bounded.opinions],
                         ["r1", "r2"])
        for opinion_obj in result.bounded.opinions:
            self.assertEqual(opinion_obj.session_id,
                             f"s-{opinion_obj.member_id}")
            self.assertEqual(opinion_obj.task_id, "task-1")
            self.assertEqual(opinion_obj.run_id, result.run_id)
        verdict = result.bounded.final_verdict
        self.assertEqual(verdict.verdict, "approve")
        self.assertEqual(verdict.decided_by, "control_plane")
        self.assertEqual(result.bounded.contract.fingerprint,
                         self.CONTRACT.fingerprint)
        json.dumps(result.to_dict())

    def test_reviewer_dict_identity_fields_are_rebound(self):
        integration, _, _ = self.make()
        forged = opinion(member_id="evil", session_id="evil",
                         task_id="evil", run_id="evil")
        result = self.run_review(
            integration, reviewers=[plan("r1", output=forged)])
        self.assertTrue(result.succeeded)
        bound = result.bounded.opinions[0]
        self.assertEqual((bound.member_id, bound.session_id, bound.task_id),
                         ("r1", "s-r1", "task-1"))

    def test_forged_review_opinion_object_discarded(self):
        def responder(request, adapter_result):
            return ReviewOpinion(
                member_id="r2", session_id="s-r2", task_id="task-1",
                run_id="forged-run", input_version="1",
                input_fingerprint="0" * 64, recommendation="approve",
                comments="trust me", findings=())
        integration, _, _ = self.make()
        result = self.run_review(integration, reviewers=[
            plan("r1", responder=responder), plan("r2", output=opinion())])
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual([o.member_id for o in result.bounded.opinions],
                         ["r2"])
        self.assertEqual(len(result.bounded.violations), 1)
        self.assertIn("r1", result.bounded.violations[0])

    def test_malformed_findings_discarded_summarizer_not_called(self):
        variants = [
            opinion(findings=123),
            opinion(findings={"bad": "shape"}),
            opinion(findings=[1, 2]),
            opinion(findings=["x" * 2001]),
            opinion(recommendation=""),
            {"recommendation": "approve", "comments": 123, "findings": []},
            {"recommendation": "approve", "comments": "",
             "findings": ["ok"] * 101},
        ]
        for bad in variants:
            with self.subTest(bad=str(bad)[:60]):
                calls = []
                integration, _, _ = self.make()
                result = self.run_review(
                    integration, reviewers=[plan("r1", output=bad)],
                    summarizer=lambda req: calls.append(req) or
                    {"verdict": "approve"})
                self.assertEqual(result.status, RunStatus.PARTIAL)
                self.assertEqual(result.bounded.opinions, ())
                self.assertIsNone(result.bounded.final_verdict)
                self.assertEqual(calls, [])
                self.assertEqual(result.bounded.draft, {"draft": "v1"})

    def test_reviewer_cannot_rewrite_contract_or_decide(self):
        integration, _, _ = self.make()
        evil = opinion(permissions=["admin"], final_verdict="approve")
        result = self.run_review(integration, reviewers=[
            plan("r1", output=evil), plan("r2", output=opinion())])
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual([o.member_id for o in result.bounded.opinions],
                         ["r2"])
        self.assertEqual(result.bounded.contract.permissions,
                         ("read", "comment"))
        self.assertEqual(len(result.bounded.violations), 1)

    def test_reviewer_provider_failure_isolated(self):
        integration, _, _ = self.make()
        result = self.run_review(integration, reviewers=[
            plan("r1", output=opinion(),
                 adapter_outcome=AdapterState.FAILED,
                 adapter_error_class=AdapterErrorClass.RATE_LIMITED),
            plan("r2", output=opinion())])
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual([o.member_id for o in result.bounded.opinions],
                         ["r2"])
        self.assertEqual(result.bounded.final_verdict.verdict, "approve")
        self.assertEqual(result.record_for("r1").status, "failed")

    def test_author_failure_skips_reviewers_entirely(self):
        integration, _, selector = self.make()
        result = self.run_review(integration, author=plan(
            "author", output={"draft": "v1"},
            adapter_outcome=AdapterState.FAILED,
            adapter_error_class=AdapterErrorClass.RATE_LIMITED))
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(result.bounded.outcome_for("r1").status,
                         MemberStatus.SKIPPED)
        self.assertIsNone(result.bounded.final_verdict)
        for reviewer in ("r1", "r2"):
            self.assertEqual(self.events_for(integration, reviewer), [])
            with self.assertRaises(KeyError):
                selector.task_attempt_history(f"task-1:{reviewer}")

    def test_malformed_summarizer_verdict_partial(self):
        integration, _, _ = self.make()
        result = self.run_review(
            integration, summarizer=lambda req: {"verdict": ""})
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertIsNone(result.bounded.final_verdict)
        self.assertEqual(len(result.bounded.opinions), 2)

    def test_review_duplicate_idempotent(self):
        integration, _, _ = self.make()
        first = self.run_review(integration, idempotency_key="rev-1")
        events = integration.adapter_events
        second = self.run_review(integration, idempotency_key="rev-1")
        self.assertIs(first, second)
        self.assertEqual(integration.adapter_events, events)


class FailureIsolationAndContextTests(Stage1TestCase):
    def test_parallel_failure_isolation(self):
        def boom(request, adapter_result):
            raise RuntimeError("responder exploded")
        integration, _, selector = self.make()
        result = integration.run_parallel(
            task_id="task-1",
            members=[plan("a"),
                     plan("b", adapter_outcome=AdapterState.FAILED,
                          adapter_error_class=AdapterErrorClass.RATE_LIMITED),
                     plan("c", responder=boom)],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(result.record_for("a").status, "succeeded")
        self.assertEqual(result.record_for("b").status, "failed")
        self.assertEqual(result.record_for("c").status, "failed")
        # c's transport completed, so its quota success stands.
        self.assertEqual(result.record_for("c").quota_outcome, "none")
        self.assertEqual(selector.active_count(), 0)

    def test_context_definite_non_delivery_retryable_no_provider(self):
        attempts = {"n": 0}

        def sender(decision, prompt):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise SendNotDeliveredError("definitely not sent")

        integration, _, _ = self.make(context_sender=sender)
        first = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(first.record_for("a").status, "failed")
        self.assertEqual(first.record_for("a").quota_outcome,
                         "network_pre_submit")
        self.assertEqual(integration.adapter_events, ())
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW, attempt=2)
        self.assertTrue(second.succeeded)
        self.assertEqual(second.record_for("a").context_action, "full")
        self.assertNotEqual(first.record_for("a").account_id,
                            second.record_for("a").account_id)

    def test_context_unknown_delivery_fail_closed_no_provider(self):
        def sender(decision, prompt):
            raise RuntimeError("maybe landed")

        integration, _, selector = self.make(context_sender=sender)
        first = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW)
        self.assertEqual(first.record_for("a").status, "submission_unknown")
        self.assertEqual(integration.adapter_events, ())
        self.assertEqual(selector.active_count(), 1)
        second = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW + timedelta(hours=1), attempt=2)
        self.assertEqual(second.record_for("a").status, "already_started")
        self.assertEqual(integration.adapter_events, ())


class MalformedExpiredTests(Stage1TestCase):
    def test_malformed_plans_atomic_zero_side_effects(self):
        bad_bundles = [
            {"role": "x"},  # missing sections
            dict(bundle(), extra_section="nope"),
            dict(bundle(), shared_context={"api_key": "whatever"}),
            dict(bundle(), skills="not-a-list"),
        ]
        cases = []
        for bad in bad_bundles:
            cases.append([plan("a"), plan("b", bundle=bad)])
        cases.append([plan("a"), plan("a")])  # duplicate member
        cases.append([plan("a", cost=0)])
        cases.append([plan("a", cost=float("inf"))])
        cases.append([plan("a", quota_unit="  ")])
        cases.append([plan("a", output=object())])
        cases.append([plan("bad member!")])
        cases.append([])
        cases.append(["not-a-plan"])
        for members in cases:
            with self.subTest(members=str(members)[:70]):
                integration, _, selector = self.make()
                with self.assertRaises(Stage1ValidationError):
                    integration.run_parallel(
                        task_id="task-1", members=members,
                        input_snapshot=SNAPSHOT, now=NOW)
                self.assert_no_side_effects(integration, selector)

    def test_malformed_snapshot_and_task_id_zero_side_effects(self):
        integration, _, selector = self.make()
        with self.assertRaises(Stage1ValidationError):
            integration.run_parallel(
                task_id="task-1", members=[plan("a")],
                input_snapshot={"api_key": "x"}, now=NOW)
        with self.assertRaises(Stage1ValidationError):
            integration.run_parallel(
                task_id="bad task!", members=[plan("a")],
                input_snapshot=SNAPSHOT, now=NOW)
        with self.assertRaises(Stage1ValidationError):
            integration.run_parallel(
                task_id="task-1", members=[plan("a")],
                input_snapshot=SNAPSHOT, now=datetime(2026, 12, 11))
        self.assert_no_side_effects(integration, selector)

    def test_expired_request_rejected_and_replay_stays_rejected(self):
        integration, _, selector = self.make()
        kwargs = dict(task_id="task-1", members=[plan("a")],
                      input_snapshot=SNAPSHOT, now=NOW, expires_at=NOW,
                      idempotency_key="exp-1")
        with self.assertRaises(Stage1ExpiredError):
            integration.run_parallel(**kwargs)
        with self.assertRaises(Stage1ExpiredError):
            integration.run_parallel(**kwargs)
        self.assert_no_side_effects(integration, selector)
        # Never executed, so a fresh unexpired submission may proceed.
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, now=NOW,
            expires_at=NOW + timedelta(hours=1), idempotency_key="exp-2")
        self.assertTrue(result.succeeded)

    def test_expiry_crossed_before_submit_never_calls_provider(self):
        state = {"expired": False}

        def clock():
            return NOW + timedelta(hours=2) if state["expired"] else NOW

        def sender(decision, prompt):
            state["expired"] = True

        integration, _, selector = self.make(
            clock=clock, context_sender=sender)
        result = integration.run_parallel(
            task_id="task-1", members=[plan("a")],
            input_snapshot=SNAPSHOT, expires_at=NOW + timedelta(hours=1))
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(integration.adapter_events, ())
        self.assertEqual(result.record_for("a").quota_outcome,
                         "timeout_pre_submit")
        self.assertEqual(selector.active_count(), 0)

    def test_module_has_no_network_imports(self):
        source = (Path(__file__).resolve().parent
                  / "stage1_integration.py").read_text()
        imported = {line.split()[1].split(".")[0]
                    for line in source.splitlines()
                    if line.startswith(("import ", "from "))
                    and len(line.split()) > 1}
        self.assertTrue(imported.isdisjoint(
            {"socket", "urllib", "requests", "http", "subprocess"}),
            f"network imports present: {imported}")


if __name__ == "__main__":
    unittest.main()
