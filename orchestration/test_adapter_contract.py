#!/usr/bin/env python3
"""P2-B transport adapter contract tests (Mock/offline, stdlib only).

Taskbook: REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md section 5.
Run: cd orchestration && python3 -m unittest test_adapter_contract -v
"""

import json
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from adapter_contract import (  # noqa: E402
    ALLOWED_TRANSITIONS,
    AdapterErrorClass,
    AdapterResult,
    AdapterState,
    ContractValidationError,
    CredentialShapedError,
    Evidence,
    EvidenceKind,
    InvalidTransitionError,
    MockTransportAdapter,
    Retryability,
    TransportKind,
    can_transition,
    default_retryability,
    is_terminal,
    validate_transition,
)

T0 = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def ev(kind, seconds, detail="observed", reference=None):
    return Evidence(kind=kind, observed_at=at(seconds), detail=detail,
                    reference=reference)


def result(state=AdapterState.NOT_STARTED, **over):
    """Build a valid snapshot for ``state`` (official_api), then override."""
    base = dict(
        provider="mock-provider", account_key="mock-worker-1",
        task_id="task-1", run_id="run-1",
        transport_kind=TransportKind.OFFICIAL_API,
        state=state, observed_at=at(100),
    )
    if state is not AdapterState.NOT_STARTED:
        base["submission_attempted_at"] = at(1)
    if state in (AdapterState.SUBMITTED, AdapterState.RESPONSE_OBSERVED,
                 AdapterState.COMPLETED):
        base.update(
            submitted_at=at(2),
            submission_evidence=ev(EvidenceKind.API_ACK, 2, "ack", "m-1"))
    if state in (AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED):
        base.update(
            response_observed_at=at(3),
            response_evidence=ev(EvidenceKind.API_RESPONSE, 3, "resp", "m-2"))
    if state is AdapterState.COMPLETED:
        base.update(
            terminal_at=at(4),
            completion_signals=(ev(EvidenceKind.API_TERMINAL, 4, "done"),))
    if state is AdapterState.FAILED:
        base.update(
            terminal_at=at(4),
            error_class=AdapterErrorClass.TRANSIENT,
            retryability=Retryability.RETRYABLE)
    if state is AdapterState.SUBMISSION_UNKNOWN:
        base.update(
            error_class=AdapterErrorClass.SUBMISSION_UNKNOWN,
            retryability=Retryability.MANUAL_RECONCILE)
    base.update(over)
    return AdapterResult(**base)


class StateShapeTests(unittest.TestCase):
    def test_all_six_states_construct(self):
        for state in AdapterState:
            with self.subTest(state=state):
                self.assertIs(result(state).state, state)

    def test_state_values_match_taskbook(self):
        self.assertEqual(
            {s.value for s in AdapterState},
            {"not_started", "submitted", "response_observed", "completed",
             "failed", "submission_unknown"})
        self.assertEqual(
            {t.value for t in TransportKind},
            {"official_api", "visible_ui", "cli"})

    def test_submitted_requires_submission_evidence(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMITTED, submission_evidence=None)

    def test_response_observed_requires_response_evidence(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.RESPONSE_OBSERVED, response_evidence=None)

    def test_completed_requires_completion_signal(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED, completion_signals=())

    def test_completed_requires_response_evidence(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED, response_evidence=None)

    def test_submitted_with_response_evidence_is_wrong_state(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMITTED,
                   response_evidence=ev(EvidenceKind.API_RESPONSE, 3),
                   response_observed_at=at(3))

    def test_not_started_carries_no_evidence_or_timestamps(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.NOT_STARTED, submission_attempted_at=at(1))
        with self.assertRaises(ContractValidationError):
            result(AdapterState.NOT_STARTED,
                   submission_evidence=ev(EvidenceKind.API_ACK, 2))

    def test_submission_unknown_carries_no_proof(self):
        for over in (
                dict(submission_evidence=ev(EvidenceKind.API_ACK, 2)),
                dict(response_evidence=ev(EvidenceKind.API_RESPONSE, 3)),
                dict(completion_signals=(ev(EvidenceKind.API_TERMINAL, 4),)),
                dict(submitted_at=at(2)),
                dict(terminal_at=at(4)),
                dict(submission_attempted_at=None)):
            with self.subTest(over=sorted(over)):
                with self.assertRaises(ContractValidationError):
                    result(AdapterState.SUBMISSION_UNKNOWN, **over)

    def test_failed_carries_no_completion_signal(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.FAILED,
                   completion_signals=(ev(EvidenceKind.API_TERMINAL, 4),))

    def test_failed_response_without_submission_rejected(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.FAILED,
                   response_evidence=ev(EvidenceKind.API_RESPONSE, 3),
                   response_observed_at=at(3))

    def test_result_is_immutable(self):
        r = result(AdapterState.SUBMITTED)
        with self.assertRaises(Exception):
            r.state = AdapterState.COMPLETED


class EvidenceKindTests(unittest.TestCase):
    def test_evidence_kind_must_match_transport(self):
        # UI proof is not API proof and vice versa.
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMITTED,
                   submission_evidence=ev(EvidenceKind.UI_CONFIRMED, 2))
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED,
                   completion_signals=(ev(EvidenceKind.CLI_EXIT, 4),))

    def test_visible_ui_and_cli_shapes(self):
        ui = result(
            AdapterState.COMPLETED, transport_kind=TransportKind.VISIBLE_UI,
            submission_evidence=ev(EvidenceKind.UI_CONFIRMED, 2),
            response_evidence=ev(EvidenceKind.UI_RESPONSE, 3),
            completion_signals=(ev(EvidenceKind.UI_COMPLETION, 4),))
        self.assertIs(ui.transport_kind, TransportKind.VISIBLE_UI)
        cli = result(
            AdapterState.COMPLETED, transport_kind=TransportKind.CLI,
            submission_evidence=ev(EvidenceKind.CLI_ACCEPTED, 2),
            response_evidence=ev(EvidenceKind.CLI_OUTPUT, 3),
            completion_signals=(ev(EvidenceKind.CLI_EXIT, 4),))
        self.assertIs(cli.transport_kind, TransportKind.CLI)

    def test_artifact_signal_is_transport_agnostic(self):
        r = result(AdapterState.COMPLETED,
                   completion_signals=(ev(EvidenceKind.ARTIFACT_OBSERVED, 4),))
        self.assertEqual(len(r.completion_signals), 1)

    def test_duplicate_and_excess_signals_rejected(self):
        sig = ev(EvidenceKind.API_TERMINAL, 4)
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED, completion_signals=(sig, sig))
        many = tuple(ev(EvidenceKind.ARTIFACT_OBSERVED, 4, f"s{i}")
                     for i in range(9))
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED, completion_signals=many)

    def test_evidence_detail_bounds(self):
        with self.assertRaises(ContractValidationError):
            ev(EvidenceKind.API_ACK, 2, detail="  ")
        with self.assertRaises(ContractValidationError):
            ev(EvidenceKind.API_ACK, 2, detail="x" * 501)
        with self.assertRaises(TypeError):
            Evidence(kind="api_ack", observed_at=at(2), detail="ack")


class ErrorShapeTests(unittest.TestCase):
    def test_failed_requires_definitive_error(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.FAILED, error_class=AdapterErrorClass.NONE,
                   retryability=Retryability.NOT_RETRYABLE)
        with self.assertRaises(ContractValidationError):
            result(AdapterState.FAILED,
                   error_class=AdapterErrorClass.SUBMISSION_UNKNOWN,
                   retryability=Retryability.NOT_RETRYABLE)

    def test_unknown_requires_unknown_error_and_manual_reconcile(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMISSION_UNKNOWN,
                   error_class=AdapterErrorClass.TRANSIENT)
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMISSION_UNKNOWN,
                   retryability=Retryability.RETRYABLE)

    def test_non_failure_states_have_no_error(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMITTED,
                   error_class=AdapterErrorClass.TRANSIENT,
                   retryability=Retryability.RETRYABLE)

    def test_retryability_must_match_canonical_mapping(self):
        # Auth failure is not auto-retryable; transient is.
        with self.assertRaises(ContractValidationError):
            result(AdapterState.FAILED,
                   error_class=AdapterErrorClass.AUTH_FAILED,
                   retryability=Retryability.RETRYABLE)
        with self.assertRaises(ContractValidationError):
            result(AdapterState.FAILED,
                   retryability=Retryability.NOT_RETRYABLE)
        # Unknown errors fail closed.
        r = result(AdapterState.FAILED,
                   error_class=AdapterErrorClass.UNKNOWN_ERROR,
                   retryability=Retryability.NOT_RETRYABLE)
        self.assertIs(r.retryability, Retryability.NOT_RETRYABLE)
        self.assertIs(
            default_retryability(AdapterState.FAILED,
                                 AdapterErrorClass.RATE_LIMITED),
            Retryability.RETRYABLE)

    def test_pre_submit_error_carries_no_submission_proof(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.FAILED,
                   error_class=AdapterErrorClass.AUTH_FAILED,
                   retryability=Retryability.NOT_RETRYABLE,
                   submitted_at=at(2),
                   submission_evidence=ev(EvidenceKind.API_ACK, 2))
        ok = result(AdapterState.FAILED,
                    error_class=AdapterErrorClass.AUTH_FAILED,
                    retryability=Retryability.NOT_RETRYABLE)
        self.assertIsNone(ok.submission_evidence)


class IdentityAndCredentialTests(unittest.TestCase):
    def test_credential_shaped_account_key_rejected_not_echoed(self):
        fake = "sk-" + "A" * 24
        with self.assertRaises(CredentialShapedError) as ctx:
            result(AdapterState.NOT_STARTED, account_key=fake)
        self.assertNotIn(fake, str(ctx.exception))

    def test_credential_label_account_key_rejected(self):
        for bad in ("access_token", "api-key", "client_secret"):
            with self.subTest(bad=bad):
                with self.assertRaises(CredentialShapedError):
                    result(AdapterState.NOT_STARTED, account_key=bad)

    def test_credential_in_evidence_detail_rejected_not_echoed(self):
        fake = "Bearer " + "B" * 24
        with self.assertRaises(CredentialShapedError) as ctx:
            ev(EvidenceKind.API_ACK, 2, detail=f"header {fake}")
        self.assertNotIn(fake, str(ctx.exception))
        with self.assertRaises(CredentialShapedError):
            ev(EvidenceKind.API_ACK, 2, detail="password=hunter2")

    def test_identity_shape(self):
        for bad in ("", " worker-1", "worker 1", "x" * 129, "-worker"):
            with self.subTest(bad=bad):
                with self.assertRaises(ContractValidationError):
                    result(AdapterState.NOT_STARTED, account_key=bad)
        with self.assertRaises(TypeError):
            result(AdapterState.NOT_STARTED, account_key=123)
        ok = result(AdapterState.NOT_STARTED,
                    account_key="team/worker-1:eu")
        self.assertEqual(ok.account_key, "team/worker-1:eu")

    def test_enum_fields_type_checked(self):
        with self.assertRaises(TypeError):
            result(AdapterState.NOT_STARTED, state="not_started")
        with self.assertRaises(TypeError):
            result(AdapterState.NOT_STARTED, transport_kind="official_api")
        with self.assertRaises(TypeError):
            result(AdapterState.NOT_STARTED, error_class="none")


class TimestampTests(unittest.TestCase):
    def test_naive_timestamps_rejected(self):
        naive = datetime(2026, 12, 11, 12, 0)
        with self.assertRaises(ContractValidationError):
            result(AdapterState.NOT_STARTED, observed_at=naive)
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMITTED, submitted_at=naive)

    def test_out_of_order_timestamps_rejected(self):
        with self.assertRaises(ContractValidationError):
            result(AdapterState.SUBMITTED, submitted_at=at(0))
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED, terminal_at=at(3))
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED, observed_at=at(3))

    def test_unordered_completion_signals_still_bounded(self):
        # A middle signal predating the response must not slip through
        # just because its neighbours are in range.
        with self.assertRaises(ContractValidationError):
            result(AdapterState.COMPLETED, completion_signals=(
                ev(EvidenceKind.API_TERMINAL, 4, "a"),
                ev(EvidenceKind.ARTIFACT_OBSERVED, 1, "too early"),
                ev(EvidenceKind.ARTIFACT_OBSERVED, 4, "b")))
        ok = result(AdapterState.COMPLETED, completion_signals=(
            ev(EvidenceKind.ARTIFACT_OBSERVED, 4, "b"),
            ev(EvidenceKind.API_TERMINAL, 4, "a")))
        self.assertEqual(len(ok.completion_signals), 2)

    def test_non_utc_aware_timestamps_accepted_and_serialized_utc(self):
        tz = timezone(timedelta(hours=8))
        r = result(AdapterState.NOT_STARTED,
                   observed_at=datetime(2026, 12, 11, 20, 0, tzinfo=tz))
        self.assertEqual(r.to_dict()["observed_at"],
                         "2026-12-11T12:00:00Z")


class TransitionTests(unittest.TestCase):
    def test_happy_path_sequence(self):
        seq = [result(s) for s in (
            AdapterState.NOT_STARTED, AdapterState.SUBMITTED,
            AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED)]
        for prev, cur in zip(seq, seq[1:]):
            self.assertIs(validate_transition(prev, cur), cur)

    def test_terminal_states_have_no_outgoing_edges(self):
        for terminal in (AdapterState.COMPLETED, AdapterState.FAILED):
            self.assertTrue(is_terminal(terminal))
            self.assertEqual(ALLOWED_TRANSITIONS[terminal], frozenset())
            for nxt in AdapterState:
                with self.subTest(terminal=terminal, nxt=nxt):
                    self.assertFalse(can_transition(terminal, nxt))
                    with self.assertRaises(InvalidTransitionError):
                        validate_transition(result(terminal), result(nxt))

    def test_submission_unknown_never_returns_to_submitted(self):
        unknown = result(AdapterState.SUBMISSION_UNKNOWN)
        for nxt in (AdapterState.SUBMITTED, AdapterState.NOT_STARTED):
            with self.assertRaises(InvalidTransitionError):
                validate_transition(unknown, result(nxt))
        # Reconciliation with evidence may surface known states.
        for nxt in (AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED,
                    AdapterState.FAILED, AdapterState.SUBMISSION_UNKNOWN):
            validate_transition(unknown, result(nxt))

    def test_confirmed_submission_never_regresses_to_unknown(self):
        for prev in (AdapterState.SUBMITTED,
                     AdapterState.RESPONSE_OBSERVED):
            for nxt in (AdapterState.SUBMISSION_UNKNOWN,
                        AdapterState.NOT_STARTED, AdapterState.SUBMITTED
                        if prev is AdapterState.RESPONSE_OBSERVED else
                        AdapterState.NOT_STARTED):
                with self.assertRaises(InvalidTransitionError):
                    validate_transition(result(prev), result(nxt))

    def test_full_transition_matrix_is_explicit(self):
        expected = {
            AdapterState.NOT_STARTED: {
                AdapterState.NOT_STARTED, AdapterState.SUBMITTED,
                AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED,
                AdapterState.FAILED, AdapterState.SUBMISSION_UNKNOWN},
            AdapterState.SUBMITTED: {
                AdapterState.SUBMITTED, AdapterState.RESPONSE_OBSERVED,
                AdapterState.COMPLETED, AdapterState.FAILED},
            AdapterState.RESPONSE_OBSERVED: {
                AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED,
                AdapterState.FAILED},
            AdapterState.COMPLETED: set(),
            AdapterState.FAILED: set(),
            AdapterState.SUBMISSION_UNKNOWN: {
                AdapterState.SUBMISSION_UNKNOWN,
                AdapterState.RESPONSE_OBSERVED, AdapterState.COMPLETED,
                AdapterState.FAILED},
        }
        self.assertEqual(
            {k: set(v) for k, v in ALLOWED_TRANSITIONS.items()}, expected)

    def test_identity_change_within_run_rejected(self):
        prev = result(AdapterState.SUBMITTED)
        for over in (dict(account_key="mock-worker-2"),
                     dict(provider="other-provider"),
                     dict(task_id="task-2"), dict(run_id="run-2")):
            with self.subTest(over=over):
                with self.assertRaises(InvalidTransitionError):
                    validate_transition(
                        prev, result(AdapterState.RESPONSE_OBSERVED, **over))

    def test_evidence_rewrite_rejected(self):
        prev = result(AdapterState.SUBMITTED)
        cur = result(
            AdapterState.RESPONSE_OBSERVED,
            submission_evidence=ev(EvidenceKind.API_ACK, 2, "different ack"))
        with self.assertRaises(InvalidTransitionError):
            validate_transition(prev, cur)

    def test_backwards_observed_at_rejected(self):
        prev = result(AdapterState.SUBMITTED, observed_at=at(100))
        cur = result(AdapterState.RESPONSE_OBSERVED, observed_at=at(50))
        with self.assertRaises(InvalidTransitionError):
            validate_transition(prev, cur)


class SerializationTests(unittest.TestCase):
    def test_round_trip_all_states(self):
        for state in AdapterState:
            with self.subTest(state=state):
                r = result(state)
                data = json.loads(json.dumps(r.to_dict()))
                self.assertEqual(AdapterResult.from_dict(data), r)

    def test_from_dict_rejects_unknown_and_missing_fields(self):
        data = result(AdapterState.COMPLETED).to_dict()
        with self.assertRaises(ContractValidationError):
            AdapterResult.from_dict({**data, "api_key": "x"})
        del data["run_id"]
        with self.assertRaises(ContractValidationError):
            AdapterResult.from_dict(data)

    def test_from_dict_rejects_naive_timestamp_and_bad_enum(self):
        data = result(AdapterState.NOT_STARTED).to_dict()
        with self.assertRaises(ContractValidationError):
            AdapterResult.from_dict(
                {**data, "observed_at": "2026-12-11T12:00:00"})
        with self.assertRaises(ContractValidationError):
            AdapterResult.from_dict({**data, "state": "done"})

    def test_from_dict_rejects_credential_shaped_account(self):
        data = result(AdapterState.NOT_STARTED).to_dict()
        with self.assertRaises(CredentialShapedError):
            AdapterResult.from_dict(
                {**data, "account_key": "sk-" + "A" * 24})


class MockAdapterTests(unittest.TestCase):
    def test_completed_walk(self):
        mock = MockTransportAdapter()
        submitted = mock.submit("task-1", "run-1")
        self.assertIs(submitted.state, AdapterState.SUBMITTED)
        observed = mock.poll("task-1", "run-1")
        self.assertIs(observed.state, AdapterState.RESPONSE_OBSERVED)
        done = mock.poll("task-1", "run-1")
        self.assertIs(done.state, AdapterState.COMPLETED)
        validate_transition(submitted, observed)
        validate_transition(observed, done)
        # Polling a terminal run is side-effect free.
        self.assertEqual(mock.poll("task-1", "run-1"), done)
        self.assertEqual(mock.submission_attempts, 1)

    def test_resubmit_never_resends(self):
        for outcome in (AdapterState.COMPLETED, AdapterState.FAILED,
                        AdapterState.SUBMISSION_UNKNOWN):
            with self.subTest(outcome=outcome):
                mock = MockTransportAdapter(outcome=outcome)
                first = mock.submit("task-1", "run-1")
                again = mock.submit("task-1", "run-1")
                self.assertEqual(first, again)
                self.assertEqual(mock.submission_attempts, 1)

    def test_unknown_outcome_blocks_resend_and_poll(self):
        mock = MockTransportAdapter(
            outcome=AdapterState.SUBMISSION_UNKNOWN,
            transport_kind=TransportKind.VISIBLE_UI)
        r = mock.submit("task-1", "run-1")
        self.assertIs(r.state, AdapterState.SUBMISSION_UNKNOWN)
        self.assertIs(r.retryability, Retryability.MANUAL_RECONCILE)
        self.assertEqual(mock.poll("task-1", "run-1"), r)
        self.assertEqual(mock.submission_attempts, 1)

    def test_failed_outcome(self):
        mock = MockTransportAdapter(
            outcome=AdapterState.FAILED,
            error_class=AdapterErrorClass.RATE_LIMITED,
            transport_kind=TransportKind.CLI)
        r = mock.submit("task-1", "run-1")
        self.assertIs(r.state, AdapterState.FAILED)
        self.assertIs(r.retryability, Retryability.RETRYABLE)
        self.assertIsNone(r.submission_evidence)

    def test_mock_rejects_credential_account_and_bad_outcome(self):
        with self.assertRaises(CredentialShapedError):
            MockTransportAdapter(account_key="sk-" + "A" * 24)
        with self.assertRaises(ContractValidationError):
            MockTransportAdapter(outcome=AdapterState.SUBMITTED)
        with self.assertRaises(ContractValidationError):
            MockTransportAdapter(outcome=AdapterState.FAILED,
                                 error_class=AdapterErrorClass.NONE)

    def test_poll_unknown_run_raises(self):
        with self.assertRaises(KeyError):
            MockTransportAdapter().poll("task-x", "run-x")

    def test_concurrent_submit_attempts_once(self):
        mock = MockTransportAdapter()
        results = []
        threads = [threading.Thread(
            target=lambda: results.append(mock.submit("task-1", "run-1")))
            for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(mock.submission_attempts, 1)
        self.assertTrue(all(r == results[0] for r in results))

    def test_each_transport_kind_walks_to_completed(self):
        for kind in TransportKind:
            with self.subTest(kind=kind):
                mock = MockTransportAdapter(transport_kind=kind)
                mock.submit("task-1", "run-1")
                mock.poll("task-1", "run-1")
                done = mock.poll("task-1", "run-1")
                self.assertIs(done.state, AdapterState.COMPLETED)
                self.assertIs(done.transport_kind, kind)


if __name__ == "__main__":
    unittest.main()
