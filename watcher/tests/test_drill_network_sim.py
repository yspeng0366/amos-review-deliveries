"""Tests for drill_network_sim (stdlib unittest only)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import io
import json
import unittest
from contextlib import redirect_stdout

import drill_network_sim as drill
from drill_network_sim import (
    CLAIMED_NOT_SUBMITTED,
    DONE,
    REPLIED,
    SUBMISSION_UNKNOWN,
    SUBMITTED,
    FakeNetwork,
    InMemoryLedger,
    NetworkUnavailable,
    RunnerSim,
)

RECORD_FIELDS = {
    "scenario",
    "fault_at",
    "recovered_at",
    "dispatch_count",
    "final_state",
    "assertions",
    "assertions_all_passed",
    "details",
}


class DrillRecordShapeTest(unittest.TestCase):
    def test_all_scenarios_produce_structured_records(self):
        records = drill.run_all_scenarios()
        self.assertEqual(len(records), 4)
        self.assertEqual(
            [r["scenario"] for r in records],
            [
                "a_discovery_poll_outage",
                "b_claimed_pre_submit_outage",
                "c_submitted_response_lost",
                "d_readback_outage",
            ],
        )
        for record in records:
            with self.subTest(scenario=record["scenario"]):
                self.assertTrue(RECORD_FIELDS.issubset(record.keys()))
                self.assertLessEqual(record["fault_at"], record["recovered_at"])
                self.assertTrue(record["assertions"])
                self.assertTrue(
                    all(a["passed"] for a in record["assertions"]),
                    record["assertions"],
                )
                self.assertTrue(record["assertions_all_passed"])
                json.dumps(record)  # record must stay JSON-serialisable


class ScenarioATest(unittest.TestCase):
    def test_discovery_outage_then_exactly_one_dispatch(self):
        record = drill.scenario_a_discovery_poll_outage()
        self.assertEqual(record["dispatch_count"], 1)
        self.assertEqual(record["final_state"], SUBMITTED)
        self.assertFalse(record["details"]["claimed_during_outage"])
        self.assertEqual(record["details"]["dispatch_during_outage"], 0)


class ScenarioBTest(unittest.TestCase):
    def test_pre_submit_outage_retry_same_dedup_exactly_one_submitted(self):
        record = drill.scenario_b_claimed_pre_submit_outage()
        self.assertEqual(record["dispatch_count"], 1)
        self.assertEqual(record["final_state"], SUBMITTED)
        self.assertEqual(
            record["details"]["state_during_outage"], CLAIMED_NOT_SUBMITTED
        )
        self.assertEqual(record["details"]["submitted_count"], 1)
        # One failed pre-submit attempt + one successful retry.
        self.assertEqual(record["details"]["dispatch_attempts"], 2)


class ScenarioCTest(unittest.TestCase):
    def test_response_lost_unknown_and_never_resent(self):
        record = drill.scenario_c_submitted_response_lost()
        self.assertEqual(record["final_state"], SUBMISSION_UNKNOWN)
        self.assertEqual(record["dispatch_count"], 1)
        self.assertEqual(
            record["details"]["dispatch_count_before_recovery"],
            record["details"]["dispatch_count_after_recovery"],
        )
        self.assertEqual(record["details"]["server_submitted_count"], 1)
        self.assertTrue(record["details"]["resend_blocked"])


class ScenarioDTest(unittest.TestCase):
    def test_readback_outage_stays_replied_then_exactly_one_commit(self):
        record = drill.scenario_d_readback_outage()
        self.assertEqual(record["final_state"], DONE)
        self.assertEqual(record["dispatch_count"], 1)
        self.assertEqual(record["details"]["state_during_outage"], REPLIED)
        self.assertEqual(record["details"]["commit_count_during_outage"], 0)
        self.assertEqual(record["details"]["commit_count"], 1)


class FakeNetworkTest(unittest.TestCase):
    def test_down_network_raises_for_each_operation(self):
        network = FakeNetwork()
        network.go_down()
        for operation in ("source_fetch", "dispatch", "readback_fetch"):
            with self.subTest(operation=operation):
                with self.assertRaises(NetworkUnavailable) as ctx:
                    network.ensure(operation)
                self.assertEqual(ctx.exception.operation, operation)
        network.recover()
        network.ensure("source_fetch")  # no raise after recovery


class RunnerSemanticsTest(unittest.TestCase):
    def test_dispatch_is_idempotent_after_submitted(self):
        runner = RunnerSim()
        runner.discover_and_claim("t", "k")
        self.assertEqual(runner.dispatch("t"), SUBMITTED)
        self.assertEqual(runner.dispatch("t"), SUBMITTED)
        self.assertEqual(runner.dispatch_count, 1)
        self.assertEqual(runner.ledger.get("t")["submitted_count"], 1)

    def test_claimed_not_submitted_safe_takeover_same_dedup(self):
        runner = RunnerSim()
        runner.discover_and_claim("t", "k")
        # A second poll/takeover with the same dedup key reuses the claim.
        again = runner.discover_and_claim("t", "k")
        self.assertEqual(again["state"], CLAIMED_NOT_SUBMITTED)
        runner.dispatch("t")
        self.assertEqual(runner.dispatch_count, 1)

    def test_ledger_milestone_writes_return_true_and_are_idempotent(self):
        ledger = InMemoryLedger()
        ledger.claim("t", "k")
        self.assertIs(ledger.mark_submission_started("t"), True)
        self.assertIs(ledger.mark_submitted("t"), True)
        self.assertIs(ledger.mark_submitted("t"), True)
        self.assertIs(ledger.mark_replied("t"), True)
        self.assertIs(ledger.finish("t"), True)
        self.assertIs(ledger.finish("t"), True)
        record = ledger.get("t")
        self.assertEqual(record["submitted_count"], 1)
        self.assertEqual(record["commit_count"], 1)
        self.assertEqual(record["state"], DONE)


class CliTest(unittest.TestCase):
    def test_main_prints_json_summary_and_returns_zero(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = drill.main([])
        self.assertEqual(exit_code, 0)
        summary = json.loads(buffer.getvalue())
        self.assertTrue(summary["all_assertions_passed"])
        self.assertEqual(len(summary["scenarios"]), 4)
        for record in summary["scenarios"]:
            self.assertTrue(record["assertions_all_passed"])


if __name__ == "__main__":
    unittest.main()
