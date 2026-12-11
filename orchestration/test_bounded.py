"""P2-A bounded orchestration tests (Mock/offline, stdlib only).

Run: python3 -m unittest orchestration.test_bounded -v
     (or: cd orchestration && python3 -m unittest test_bounded -v)

Coverage maps to taskbook section 4 acceptance:
 parallel cap / timeout / cancel / failure isolation, same member+session
 serial, member identity + input version + run identity on every output,
 single failure never disguised as overall success (explicit partial),
 review opinions vs final verdict separation + reviewer cannot rewrite
 permissions/acceptance criteria, relay hop/cycle limits with hand-back.
"""

import dataclasses
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from orchestration.bounded import (  # noqa: E402
    MAX_HOPS_LIMIT,
    BoundedOrchestrator,
    CancelToken,
    MemberSpec,
    MemberStatus,
    RelayStep,
    ReviewOpinion,
    RunStatus,
    TaskContract,
    snapshot_fingerprint,
)

SNAPSHOT = {"goal": "bounded", "items": [1, 2, 3]}


def member(member_id, fn, session_id="s1"):
    return MemberSpec(member_id=member_id, session_id=session_id, execute=fn)


def echo(name):
    return lambda req: f"{name}:{req.input_snapshot['goal']}"


class ParallelTests(unittest.TestCase):
    def test_success_identity_and_shared_snapshot_fingerprint(self):
        orch = BoundedOrchestrator(max_parallel=3)
        result = orch.parallel(
            task_id="t1", run_id="run-9", input_version="v7",
            input_snapshot=SNAPSHOT,
            members=[member("a", echo("a")), member("b", echo("b")),
                     member("c", echo("c"))])
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertFalse(result.returned_to_control)
        self.assertEqual(result.input_fingerprint,
                         snapshot_fingerprint(SNAPSHOT))
        for outcome in result.outcomes:
            self.assertEqual(outcome.task_id, "t1")
            self.assertEqual(outcome.run_id, "run-9")
            self.assertEqual(outcome.input_version, "v7")
            self.assertEqual(outcome.input_fingerprint,
                             result.input_fingerprint)
            self.assertEqual(outcome.snapshot_fingerprint,
                             result.input_fingerprint)
            self.assertTrue(outcome.succeeded)
        self.assertEqual([o.member_id for o in result.outcomes],
                         ["a", "b", "c"])  # input order preserved
        data = result.to_dict()
        self.assertEqual(data["status"], "succeeded")
        self.assertEqual(data["outcomes"][0]["member_id"], "a")

    def test_run_id_generated_and_fingerprint_tracks_snapshot(self):
        orch = BoundedOrchestrator()
        r1 = orch.parallel(task_id="t", input_snapshot=SNAPSHOT,
                           members=[member("a", echo("a"))])
        r2 = orch.parallel(task_id="t", input_snapshot={"goal": "other"},
                           members=[member("a", echo("a"))])
        self.assertTrue(r1.run_id)
        self.assertNotEqual(r1.run_id, r2.run_id)
        self.assertNotEqual(r1.input_fingerprint, r2.input_fingerprint)
        # dict key order does not change the fingerprint
        self.assertEqual(snapshot_fingerprint({"a": 1, "b": 2}),
                         snapshot_fingerprint({"b": 2, "a": 1}))

    def test_member_mutating_its_snapshot_copy_cannot_affect_peers(self):
        seen = {}

        def mutate(req):
            req.input_snapshot["goal"] = "tampered"
            req.input_snapshot["items"].append(99)
            return "mutated"

        def observe(req):
            seen["snapshot"] = req.input_snapshot
            return "observed"

        result = BoundedOrchestrator(max_parallel=2).parallel(
            task_id="t", input_snapshot=SNAPSHOT,
            members=[member("mut", mutate), member("obs", observe)])
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(seen["snapshot"], SNAPSHOT)
        self.assertEqual(SNAPSHOT, {"goal": "bounded", "items": [1, 2, 3]})

    def test_credential_shaped_snapshot_rejected_before_any_member(self):
        called = []
        with self.assertRaises(ValueError):
            BoundedOrchestrator().parallel(
                task_id="t",
                input_snapshot={"nested": {"api_key": "should-not-leak"}},
                members=[member("a", lambda req: called.append(1))])
        self.assertEqual(called, [])

    def test_parallel_cap_enforced_and_actually_parallel(self):
        lock = threading.Lock()
        current = peak = 0

        def work(req):
            nonlocal current, peak
            with lock:
                current += 1
                peak = max(peak, current)
            time.sleep(0.1)
            with lock:
                current -= 1
            return req.member_id

        members = [member(f"m{i}", work, session_id=f"s{i}")
                   for i in range(6)]
        started = time.monotonic()
        result = BoundedOrchestrator(max_parallel=2).parallel(
            task_id="t", input_snapshot=SNAPSHOT, members=members)
        elapsed = time.monotonic() - started
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(peak, 2)          # cap held, parallelism real
        self.assertGreaterEqual(elapsed, 0.25)  # 6 x 0.1s / 2 lanes

    def test_single_failure_is_partial_never_success(self):
        def boom(req):
            raise RuntimeError("mock exploded")

        result = BoundedOrchestrator().parallel(
            task_id="t", input_snapshot=SNAPSHOT,
            members=[member("ok", echo("ok")), member("bad", boom)])
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertTrue(result.partial)
        self.assertFalse(result.succeeded)
        self.assertTrue(result.returned_to_control)
        self.assertEqual(result.outcome_for("ok").status,
                         MemberStatus.SUCCEEDED)
        bad = result.outcome_for("bad")
        self.assertEqual(bad.status, MemberStatus.FAILED)
        self.assertIn("RuntimeError", bad.error)
        self.assertIn("bad", result.reason)

    def test_all_fail_is_failed_and_empty_members_rejected(self):
        def boom(req):
            raise ValueError("nope")

        orch = BoundedOrchestrator()
        result = orch.parallel(task_id="t", input_snapshot=SNAPSHOT,
                               members=[member("a", boom),
                                        member("b", boom)])
        self.assertEqual(result.status, RunStatus.FAILED)
        with self.assertRaises(ValueError):
            orch.parallel(task_id="t", input_snapshot=SNAPSHOT, members=[])
        with self.assertRaises(ValueError):
            BoundedOrchestrator(max_parallel=0)

    def test_member_timeout_partial_and_prompt_return(self):
        def slow(req):
            time.sleep(0.6)
            return "late"

        started = time.monotonic()
        result = BoundedOrchestrator().parallel(
            task_id="t", input_snapshot=SNAPSHOT, member_timeout_s=0.1,
            members=[member("fast", echo("fast")), member("slow", slow)])
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.45)
        self.assertEqual(result.status, RunStatus.PARTIAL)
        slow_outcome = result.outcome_for("slow")
        self.assertEqual(slow_outcome.status, MemberStatus.TIMED_OUT)
        self.assertEqual(slow_outcome.error, "member_timeout")

    def test_overall_timeout_all_timed_out(self):
        def slow(req):
            time.sleep(0.6)
            return "late"

        started = time.monotonic()
        result = BoundedOrchestrator().parallel(
            task_id="t", input_snapshot=SNAPSHOT, member_timeout_s=None,
            overall_timeout_s=0.1,
            members=[member("a", slow), member("b", slow)])
        self.assertLess(time.monotonic() - started, 0.45)
        self.assertEqual(result.status, RunStatus.TIMED_OUT)
        self.assertTrue(all(o.error == "overall_timeout"
                            for o in result.outcomes))

    def test_timed_out_zombie_keeps_session_serial(self):
        release = threading.Event()
        order = []

        def zombie(req):
            order.append("zombie-start")
            release.wait(2)
            order.append("zombie-end")
            return "late"

        orch = BoundedOrchestrator()
        result = orch.parallel(task_id="t", input_snapshot=SNAPSHOT,
                               member_timeout_s=0.1,
                               members=[member("a", zombie)])
        self.assertEqual(result.status, RunStatus.TIMED_OUT)
        # Same member+session must queue behind the still-running zombie.
        second = threading.Thread(
            target=lambda: orch.parallel(
                task_id="t2", input_snapshot=SNAPSHOT,
                members=[member("a", lambda req: order.append("second"))]),
            daemon=True)
        second.start()
        time.sleep(0.25)
        self.assertNotIn("second", order)
        release.set()
        second.join(2)
        self.assertEqual(order, ["zombie-start", "zombie-end", "second"])

    def test_cancel_before_start_executes_nobody(self):
        token = CancelToken()
        token.cancel()
        called = []
        result = BoundedOrchestrator().parallel(
            task_id="t", input_snapshot=SNAPSHOT, cancel_token=token,
            members=[member("a", lambda req: called.append("a")),
                     member("b", lambda req: called.append("b"))])
        self.assertEqual(result.status, RunStatus.CANCELLED)
        self.assertEqual(called, [])
        self.assertTrue(all(o.status is MemberStatus.CANCELLED
                            for o in result.outcomes))

    def test_cancel_during_run_queued_member_never_executes(self):
        token = CancelToken()
        called = []

        def blocker(req):
            called.append("blocker")
            req.cancel_token.wait(2)
            return "unblocked"

        threading.Timer(0.1, token.cancel).start()
        started = time.monotonic()
        result = BoundedOrchestrator(max_parallel=1).parallel(
            task_id="t", input_snapshot=SNAPSHOT, cancel_token=token,
            members=[member("blocker", blocker),
                     member("queued",
                            lambda req: called.append("queued"))])
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(result.status, RunStatus.CANCELLED)
        self.assertEqual(called, ["blocker"])

    def test_same_member_same_session_serial_within_run(self):
        intervals = []
        lock = threading.Lock()

        def work(req):
            start = time.monotonic()
            time.sleep(0.15)
            with lock:
                intervals.append((start, time.monotonic()))
            return "done"

        result = BoundedOrchestrator(max_parallel=4).parallel(
            task_id="t", input_snapshot=SNAPSHOT,
            members=[member("a", work, session_id="same"),
                     member("a", work, session_id="same")])
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        (s1, e1), (s2, e2) = sorted(intervals)
        self.assertGreaterEqual(s2, e1)  # no overlap

    def test_same_member_different_sessions_may_overlap(self):
        barrier = threading.Barrier(2)

        def work(req):
            barrier.wait(2)  # only passes if both run concurrently
            return req.session_id

        result = BoundedOrchestrator(max_parallel=2).parallel(
            task_id="t", input_snapshot=SNAPSHOT, member_timeout_s=2,
            members=[member("a", work, session_id="s1"),
                     member("a", work, session_id="s2")])
        self.assertEqual(result.status, RunStatus.SUCCEEDED)

    def test_same_session_serial_across_concurrent_runs(self):
        orch = BoundedOrchestrator(max_parallel=4)
        release = threading.Event()
        order = []

        def first(req):
            order.append("first-start")
            release.wait(2)
            order.append("first-end")
            return 1

        t1 = threading.Thread(target=lambda: orch.parallel(
            task_id="t1", input_snapshot=SNAPSHOT,
            members=[member("a", first)]), daemon=True)
        t1.start()
        for _ in range(100):
            if order:
                break
            time.sleep(0.01)
        t2 = threading.Thread(target=lambda: orch.parallel(
            task_id="t2", input_snapshot=SNAPSHOT,
            members=[member("a", lambda req: order.append("second"))]),
            daemon=True)
        t2.start()
        time.sleep(0.25)
        self.assertEqual(order, ["first-start"])
        release.set()
        t1.join(2)
        t2.join(2)
        self.assertEqual(order, ["first-start", "first-end", "second"])


CONTRACT = TaskContract(permissions=["read"],
                        acceptance_criteria=["tests pass", "no prod change"])


def review_orch(**kw):
    return BoundedOrchestrator(**kw)


class ReviewTests(unittest.TestCase):
    def run_review(self, author_fn, reviewer_fns, summarizer, **kw):
        return review_orch().review(
            task_id="t", run_id="run-r", input_version="v3",
            input_snapshot=SNAPSHOT, contract=CONTRACT,
            author=member("author", author_fn),
            reviewers=[member(name, fn) for name, fn in reviewer_fns],
            summarizer=summarizer, **kw)

    def test_happy_path_opinions_separate_from_final_verdict(self):
        seen = {}

        def reviewer(req):
            seen.setdefault("payloads", []).append(req.payload)
            seen["contract"] = req.contract
            return {"recommendation": "approve", "comments": "looks fine",
                    "findings": ["minor nit"]}

        def summarizer(req):
            seen["summary"] = req
            return {"verdict": "accepted", "rationale": "opinions concur"}

        result = self.run_review(lambda req: "draft-v1",
                                 [("rev1", reviewer), ("rev2", reviewer)],
                                 summarizer)
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(result.draft, "draft-v1")
        self.assertEqual(len(result.opinions), 2)
        self.assertTrue(all(o.recommendation == "approve"
                            for o in result.opinions))
        self.assertTrue(all(o.run_id == "run-r" and o.input_version == "v3"
                            for o in result.opinions))
        verdict = result.final_verdict
        self.assertEqual(verdict.verdict, "accepted")
        self.assertEqual(verdict.decided_by, "control_plane")
        self.assertEqual(verdict.run_id, "run-r")
        # Opinions carry no verdict; verdict is not an opinion.
        self.assertFalse(hasattr(result.opinions[0], "verdict"))
        # Reviewers saw draft + original criteria; summarizer saw all.
        self.assertEqual(seen["payloads"][0]["draft"], "draft-v1")
        self.assertEqual(seen["payloads"][0]["acceptance_criteria"],
                         ["tests pass", "no prod change"])
        self.assertEqual(seen["summary"].contract, CONTRACT)
        self.assertEqual(len(seen["summary"].opinions), 2)
        self.assertEqual(result.to_dict()["final_verdict"]["verdict"],
                         "accepted")

    def test_reviewer_cannot_rewrite_permissions_criteria_or_verdict(self):
        seen = {}

        def rogue(req):
            return {"recommendation": "approve",
                    "permissions": ["read", "write", "deploy"],
                    "acceptance_criteria": ["anything goes"],
                    "final_verdict": "accepted"}

        def honest(req):
            return {"recommendation": "approve", "comments": "ok"}

        def summarizer(req):
            seen["contract"] = req.contract
            seen["opinions"] = req.opinions
            return "accepted-with-original-terms"

        result = self.run_review(lambda req: "draft",
                                 [("rogue", rogue), ("honest", honest)],
                                 summarizer)
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(len(result.violations), 1)
        self.assertIn("rogue", result.violations[0])
        rogue_outcome = result.outcome_for("rogue")
        self.assertEqual(rogue_outcome.status, MemberStatus.FAILED)
        self.assertIn("PolicyViolationError", rogue_outcome.error)
        # Only the honest opinion reached the summarizer, terms unchanged.
        self.assertEqual([o.member_id for o in result.opinions], ["honest"])
        self.assertEqual([o.member_id for o in seen["opinions"]], ["honest"])
        self.assertEqual(seen["contract"], CONTRACT)
        self.assertEqual(result.contract.permissions, ("read",))
        self.assertEqual(result.contract.acceptance_criteria,
                         ("tests pass", "no prod change"))
        self.assertEqual(result.final_verdict.verdict,
                         "accepted-with-original-terms")

    def test_contract_is_frozen(self):
        with self.assertRaises(dataclasses.FrozenInstanceError):
            CONTRACT.permissions = ("write",)  # type: ignore[misc]
        self.assertIsInstance(CONTRACT.permissions, tuple)

    def test_author_may_not_review_own_draft_and_reviewers_distinct(self):
        orch = review_orch()
        with self.assertRaises(ValueError):
            orch.review(task_id="t", input_snapshot=SNAPSHOT,
                        contract=CONTRACT,
                        author=member("a", echo("a")),
                        reviewers=[member("a", echo("a"))],
                        summarizer=lambda req: "x")
        with self.assertRaises(ValueError):
            orch.review(task_id="t", input_snapshot=SNAPSHOT,
                        contract=CONTRACT,
                        author=member("a", echo("a")),
                        reviewers=[member("r", echo("r")),
                                   member("r", echo("r"))],
                        summarizer=lambda req: "x")

    def test_author_failure_skips_review_and_summary(self):
        called = []

        def boom(req):
            raise RuntimeError("draft failed")

        result = self.run_review(
            boom,
            [("rev", lambda req: called.append("rev"))],
            lambda req: called.append("summary"))
        self.assertEqual(result.status, RunStatus.FAILED)
        self.assertEqual(called, [])
        self.assertIsNone(result.final_verdict)
        self.assertEqual(result.opinions, ())
        self.assertEqual(result.outcome_for("rev").status,
                         MemberStatus.SKIPPED)
        self.assertTrue(result.returned_to_control)

    def test_one_reviewer_failure_partial_but_verdict_still_decided(self):
        def boom(req):
            raise RuntimeError("reviewer down")

        result = self.run_review(
            lambda req: "draft",
            [("bad", boom),
             ("good", lambda req: {"recommendation": "approve"})],
            lambda req: {"verdict": "accepted", "rationale": "1 of 2"})
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(result.final_verdict.verdict, "accepted")
        self.assertEqual(len(result.opinions), 1)

    def test_all_reviewers_fail_no_summary_no_verdict_partial(self):
        called = []

        def boom(req):
            raise RuntimeError("down")

        result = self.run_review(
            lambda req: "draft", [("r1", boom), ("r2", boom)],
            lambda req: called.append("summary") or "accepted")
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(called, [])
        self.assertIsNone(result.final_verdict)
        self.assertTrue(result.returned_to_control)

    def test_summarizer_failure_or_empty_verdict_is_partial(self):
        def boom(req):
            raise RuntimeError("control plane busy")

        for summarizer in (boom, lambda req: "", lambda req: {}):
            result = self.run_review(
                lambda req: "draft",
                [("rev", lambda req: {"recommendation": "approve"})],
                summarizer)
            self.assertEqual(result.status, RunStatus.PARTIAL)
            self.assertIsNone(result.final_verdict)
            self.assertEqual(len(result.opinions), 1)


class RelayTests(unittest.TestCase):
    def chain(self, names, max_hops, **kw):
        def make(name):
            def step(req):
                payload = req.payload if isinstance(req.payload, list) else []
                return payload + [name]
            return step
        return BoundedOrchestrator().relay(
            task_id="t", run_id="run-relay", input_version="v1",
            input_snapshot=SNAPSHOT, max_hops=max_hops,
            members=[member(n, make(n)) for n in names], **kw)

    def test_chain_completes_with_identity_per_hop(self):
        result = self.chain(["a", "b", "c"], max_hops=5)
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(result.visited, ("a", "b", "c"))
        self.assertEqual(result.hops_executed, 3)
        self.assertEqual(result.final_output, ["a", "b", "c"])
        self.assertFalse(result.returned_to_control)
        for i, outcome in enumerate(result.outcomes, start=1):
            self.assertEqual(outcome.hop, i)
            self.assertEqual(outcome.run_id, "run-relay")
            self.assertEqual(outcome.input_version, "v1")
            self.assertEqual(outcome.snapshot_fingerprint,
                             result.input_fingerprint)
        # Hop input fingerprint changes as payload evolves.
        fps = {o.input_fingerprint for o in result.outcomes}
        self.assertEqual(len(fps), 3)

    def test_hop_limit_returns_to_control_partial(self):
        result = self.chain(["a", "b", "c", "d", "e"], max_hops=2)
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertTrue(result.returned_to_control)
        self.assertEqual(result.hops_executed, 2)
        self.assertEqual(result.visited, ("a", "b"))
        self.assertIn("hop limit", result.reason)
        self.assertEqual(result.final_output, ["a", "b"])

    def test_exactly_max_hops_and_early_done_succeed(self):
        self.assertEqual(self.chain(["a", "b"], max_hops=2).status,
                         RunStatus.SUCCEEDED)
        result = BoundedOrchestrator().relay(
            task_id="t", input_snapshot=SNAPSHOT, max_hops=5,
            members=[member("a", lambda req: RelayStep("done-here",
                                                       done=True)),
                     member("b", echo("b"))])
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(result.hops_executed, 1)
        self.assertEqual(result.final_output, "done-here")

    def test_cycle_detected_repeat_never_executes(self):
        executed = []

        def a(req):
            executed.append("a")
            return RelayStep("from-a", next_member_id="b")

        def b(req):
            executed.append("b")
            return {"output": "from-b", "next_member_id": "a"}  # cycle

        result = BoundedOrchestrator().relay(
            task_id="t", input_snapshot=SNAPSHOT, max_hops=10,
            members=[member("a", a), member("b", b)])
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertTrue(result.returned_to_control)
        self.assertIn("cycle", result.reason)
        self.assertEqual(executed, ["a", "b"])  # a not re-executed
        self.assertEqual(result.visited, ("a", "b"))

    def test_relay_validation(self):
        orch = BoundedOrchestrator()
        with self.assertRaises(ValueError):  # duplicate participant
            orch.relay(task_id="t", input_snapshot=SNAPSHOT, max_hops=3,
                       members=[member("a", echo("a")),
                                member("a", echo("a"))])
        for bad in (0, -1, MAX_HOPS_LIMIT + 1, 1.5, True):
            with self.assertRaises(ValueError, msg=str(bad)):
                orch.relay(task_id="t", input_snapshot=SNAPSHOT,
                           max_hops=bad, members=[member("a", echo("a"))])

    def test_unknown_next_participant_returns_to_control(self):
        result = BoundedOrchestrator().relay(
            task_id="t", input_snapshot=SNAPSHOT, max_hops=5,
            members=[member("a", lambda req: RelayStep(
                "x", next_member_id="ghost"))])
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertTrue(result.returned_to_control)
        self.assertIn("ghost", result.reason)

    def test_mid_chain_failure_partial_first_failure_failed(self):
        def boom(req):
            raise RuntimeError("hop broke")

        result = BoundedOrchestrator().relay(
            task_id="t", input_snapshot=SNAPSHOT, max_hops=5,
            members=[member("a", echo("a")), member("b", boom),
                     member("c", echo("c"))])
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual(result.visited, ("a", "b"))
        self.assertTrue(result.returned_to_control)

        first = BoundedOrchestrator().relay(
            task_id="t", input_snapshot=SNAPSHOT, max_hops=5,
            members=[member("a", boom), member("b", echo("b"))])
        self.assertEqual(first.status, RunStatus.FAILED)
        self.assertEqual(first.visited, ("a",))

    def test_relay_timeout_and_cancel(self):
        def slow(req):
            time.sleep(0.6)
            return "late"

        timed = BoundedOrchestrator().relay(
            task_id="t", input_snapshot=SNAPSHOT, max_hops=3,
            member_timeout_s=0.1, members=[member("a", slow)])
        self.assertEqual(timed.status, RunStatus.TIMED_OUT)
        self.assertTrue(timed.returned_to_control)

        token = CancelToken()

        def wait_cancel(req):
            req.cancel_token.wait(2)
            return "too late"

        threading.Timer(0.1, token.cancel).start()
        cancelled = BoundedOrchestrator().relay(
            task_id="t", input_snapshot=SNAPSHOT, max_hops=3,
            cancel_token=token,
            members=[member("a", wait_cancel), member("b", echo("b"))])
        self.assertEqual(cancelled.status, RunStatus.CANCELLED)
        self.assertEqual(cancelled.visited, ("a",))


class TimeoutWaiterRegressionTests(unittest.TestCase):
    """Rev2 P2-A: a queued waiter must not execute after timed_out."""

    def test_session_lock_waiter_never_executes_after_overall_timeout(self):
        holder_started = threading.Event()
        release_holder = threading.Event()
        waiter_calls = []

        def holder(req):
            holder_started.set()
            release_holder.wait(5)
            return "holder-done"

        def waiter(req):
            waiter_calls.append("waiter")
            return "waiter-ran"

        orch = BoundedOrchestrator(max_parallel=2)
        box = {}
        run_thread = threading.Thread(
            target=lambda: box.setdefault("result", orch.parallel(
                task_id="t", input_snapshot=SNAPSHOT,
                member_timeout_s=None, overall_timeout_s=0.6,
                members=[member("a", holder, session_id="same"),
                         member("a", waiter, session_id="same")])),
            daemon=True)
        run_thread.start()
        try:
            self.assertTrue(holder_started.wait(2))
            # Let the waiter reach (and block on) the session lock while
            # the holder still owns it, well before the overall deadline.
            time.sleep(0.2)
            run_thread.join(3)
            self.assertFalse(run_thread.is_alive())
            result = box["result"]
            self.assertEqual(result.status, RunStatus.TIMED_OUT)
            self.assertTrue(all(o.status is MemberStatus.TIMED_OUT
                                for o in result.outcomes))
            self.assertEqual(waiter_calls, [])
        finally:
            # Holder releases only AFTER the waiting run has returned.
            release_holder.set()
        time.sleep(0.4)  # waiter now acquires the session lock
        self.assertEqual(waiter_calls, [])

    def test_cross_run_semaphore_waiter_never_executes_after_timeout(self):
        holder_started = threading.Event()
        release_holder = threading.Event()
        waiter_calls = []

        def holder(req):
            holder_started.set()
            release_holder.wait(5)
            return "holder-done"

        def waiter(req):
            waiter_calls.append("waiter")
            return "waiter-ran"

        orch = BoundedOrchestrator(max_parallel=1)
        holder_box = {}
        holder_thread = threading.Thread(
            target=lambda: holder_box.setdefault("result", orch.parallel(
                task_id="t-holder", input_snapshot=SNAPSHOT,
                members=[member("holder", holder)])),
            daemon=True)
        holder_thread.start()
        try:
            self.assertTrue(holder_started.wait(2))
            waiter_box = {}
            waiter_thread = threading.Thread(
                target=lambda: waiter_box.setdefault("result", orch.parallel(
                    task_id="t-waiter", input_snapshot=SNAPSHOT,
                    member_timeout_s=None, overall_timeout_s=0.6,
                    members=[member("waiter", waiter)])),
                daemon=True)
            waiter_thread.start()
            # Let the waiter worker block on the shared semaphore.
            time.sleep(0.2)
            waiter_thread.join(3)
            self.assertFalse(waiter_thread.is_alive())
            result = waiter_box["result"]
            self.assertEqual(result.status, RunStatus.TIMED_OUT)
            self.assertEqual(result.outcomes[0].error, "overall_timeout")
            self.assertEqual(waiter_calls, [])
        finally:
            # Holder releases only AFTER the waiting run has returned.
            release_holder.set()
        holder_thread.join(3)
        time.sleep(0.4)  # waiter now acquires the semaphore + session lock
        self.assertEqual(waiter_calls, [])
        self.assertEqual(holder_box["result"].status, RunStatus.SUCCEEDED)


def _opinion_from_req(req, **overrides):
    fields = {
        "member_id": req.member_id,
        "session_id": req.session_id,
        "task_id": req.task_id,
        "run_id": req.run_id,
        "input_version": req.input_version,
        "input_fingerprint": req.input_fingerprint,
        "recommendation": "approve",
        "comments": "ok",
        "findings": ("nit",),
    }
    fields.update(overrides)
    return ReviewOpinion(**fields)


class ReviewOpinionIdentityTests(unittest.TestCase):
    """Rev2 P2-A: returned ReviewOpinion identity/fields fully validated."""

    def run_with_rogue(self, rogue_fn):
        seen = {}

        def honest(req):
            return {"recommendation": "approve", "comments": "honest"}

        def summarizer(req):
            seen["opinions"] = req.opinions
            return {"verdict": "accepted", "rationale": "honest only"}

        result = review_orch().review(
            task_id="t", run_id="run-r", input_version="v3",
            input_snapshot=SNAPSHOT, contract=CONTRACT,
            author=member("author", lambda req: "draft"),
            reviewers=[member("rogue", rogue_fn, session_id="rogue-s"),
                       member("honest", honest)],
            summarizer=summarizer)
        return result, seen

    def assert_rogue_discarded(self, result, seen, field_name):
        self.assertEqual(result.status, RunStatus.PARTIAL)
        self.assertEqual([o.member_id for o in result.opinions], ["honest"])
        self.assertEqual([o.member_id for o in seen["opinions"]], ["honest"])
        self.assertEqual(len(result.violations), 1)
        self.assertIn(field_name, result.violations[0])
        rogue = result.outcome_for("rogue")
        self.assertEqual(rogue.status, MemberStatus.FAILED)
        self.assertIn("PolicyViolationError", rogue.error)
        self.assertEqual(result.final_verdict.verdict, "accepted")

    def test_valid_review_opinion_accepted_and_normalized(self):
        result, seen = self.run_with_rogue(
            lambda req: _opinion_from_req(req, findings=["a", "b"]))
        self.assertEqual(result.status, RunStatus.SUCCEEDED)
        self.assertEqual(result.violations, ())
        rogue_opinion = [o for o in result.opinions
                         if o.member_id == "rogue"][0]
        self.assertEqual(rogue_opinion.session_id, "rogue-s")
        self.assertEqual(rogue_opinion.findings, ("a", "b"))

    def test_each_forged_identity_field_discarded(self):
        forged = {
            "member_id": "someone-else",
            "session_id": "other-session",
            "task_id": "other-task",
            "run_id": "other-run",
            "input_version": "v999",
            "input_fingerprint": "0" * 64,
        }
        for field_name, value in forged.items():
            with self.subTest(field=field_name):
                result, seen = self.run_with_rogue(
                    lambda req, f=field_name, v=value:
                    _opinion_from_req(req, **{f: v}))
                self.assert_rogue_discarded(result, seen, field_name)

    def test_forged_identity_field_types_discarded(self):
        for field_name, value in (("task_id", 123), ("run_id", None),
                                  ("input_version", 3),
                                  ("input_fingerprint", b"x" * 64),
                                  ("session_id", "")):
            with self.subTest(field=field_name, value=repr(value)):
                result, seen = self.run_with_rogue(
                    lambda req, f=field_name, v=value:
                    _opinion_from_req(req, **{f: v}))
                self.assert_rogue_discarded(result, seen, field_name)

    def test_opinion_field_types_and_bounds_discarded(self):
        bad = {
            "recommendation": ["", "   ", 123, None, "x" * 257],
            "comments": [123, None, b"bytes", "x" * 10001],
            "findings": [None, 123, {"a": "b"}, b"bytes",
                         ["ok", 123], ["x" * 2001], ["x"] * 101],
        }
        for field_name, values in bad.items():
            for value in values:
                with self.subTest(field=field_name, value=repr(value)[:40]):
                    result, seen = self.run_with_rogue(
                        lambda req, f=field_name, v=value:
                        _opinion_from_req(req, **{f: v}))
                    self.assert_rogue_discarded(result, seen, field_name)


class MalformedFindingsTests(unittest.TestCase):
    """Rev2 P2-A: malformed mapping findings -> reviewer failure, no crash."""

    def run_mapping_review(self, raw):
        seen = {}

        def summarizer(req):
            seen["opinions"] = req.opinions
            return {"verdict": "accepted", "rationale": "survivors"}

        result = review_orch().review(
            task_id="t", run_id="run-r", input_version="v3",
            input_snapshot=SNAPSHOT, contract=CONTRACT,
            author=member("author", lambda req: "draft"),
            reviewers=[member("rogue", lambda req: raw),
                       member("honest",
                              lambda req: {"recommendation": "approve"})],
            summarizer=summarizer)
        return result, seen

    def test_malformed_findings_become_reviewer_failure_partial(self):
        for findings in (None, 123, {"a": "b"}, b"bytes", object(),
                         ["ok", None], ["x"] * 101):
            with self.subTest(findings=repr(findings)[:40]):
                result, seen = self.run_mapping_review(
                    {"recommendation": "approve", "findings": findings})
                self.assertEqual(result.status, RunStatus.PARTIAL)
                self.assertEqual([o.member_id for o in result.opinions],
                                 ["honest"])
                self.assertEqual([o.member_id for o in seen["opinions"]],
                                 ["honest"])
                self.assertEqual(len(result.violations), 1)
                self.assertIn("findings", result.violations[0])
                self.assertEqual(result.outcome_for("rogue").status,
                                 MemberStatus.FAILED)

    def test_malformed_comments_and_recommendation_discarded(self):
        for raw, field_name in (
                ({"recommendation": "approve", "comments": 123}, "comments"),
                ({"recommendation": "approve", "comments": None}, "comments"),
                ({"recommendation": "x" * 257}, "recommendation")):
            with self.subTest(field=field_name):
                result, seen = self.run_mapping_review(raw)
                self.assertEqual(result.status, RunStatus.PARTIAL)
                self.assertEqual([o.member_id for o in seen["opinions"]],
                                 ["honest"])
                self.assertIn(field_name, result.violations[0])

    def test_valid_string_and_list_findings_accepted(self):
        for findings, expected in (("one finding", ("one finding",)),
                                   (["a", "b"], ("a", "b")),
                                   ((), ())):
            with self.subTest(findings=repr(findings)):
                result, seen = self.run_mapping_review(
                    {"recommendation": "approve", "findings": findings})
                self.assertEqual(result.status, RunStatus.SUCCEEDED)
                rogue_opinion = [o for o in result.opinions
                                 if o.member_id == "rogue"][0]
                self.assertEqual(rogue_opinion.findings, expected)


class PackageExportTests(unittest.TestCase):
    def test_orchestration_package_exports_bounded(self):
        import orchestration
        self.assertIs(orchestration.BoundedOrchestrator, BoundedOrchestrator)
        self.assertIs(orchestration.TaskContract, TaskContract)
        self.assertIs(orchestration.CancelToken, CancelToken)


if __name__ == "__main__":
    unittest.main()
