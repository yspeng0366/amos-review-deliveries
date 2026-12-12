task_id: hark-stageB-plan-20261212
delivery_sha: f040ba0a25e76ee69e6cb89cd3da9ff6f69d30d9
review_round: 2
run_id: run-hark-stageB-plan-20261212-r2-review-1
verdict: REVISE
next_action: 修复离线客户端的硬门控：health 未成功时 send_once 必须拒绝发送；poll 必须在每次请求返回后再次检查绝对 deadline，超时回复不得成功；补持久化/跨进程幂等策略及秘密文件写入读取清理的可执行实现与负测，再提交复审。

# Hark Stage B operation plan — round 2 review

## Fixed review target
- Delivery commit: f040ba0a25e76ee69e6cb89cd3da9ff6f69d30d9
- Plan: parallel/HARK_STAGEB_PLAN_REV2_20261212.md
- Offline client: evidence/hark_stageB_transport_mock.py
- Tests: evidence/test_hark_stageB_transport_mock.py
- Submitted output: evidence/hark_stageB_plan_rev2_tests.txt
- Manifest/hashcheck and dispatch input inspected at the same fixed commit.

## Verdict
**REVISE — offline plan/code review only; no Stage B execution clearance.**

Rev2 materially improves the plan: the mandatory offline preflight is now explicit, the assumed transport contract and failure states are described, the Stage A graded boundary is preserved, and the plan expressly separates review PASS from any real execution. However, the mock implementation does not enforce two critical requirements that the plan itself declares, and the tests do not expose those failures. Secret handling is still a prose design, not an implemented and tested control.

## Accepted improvements
1. B1 from R1 is addressed at the plan level: offline contract, mock implementation, tests and this review are mandatory before any real-account step, even if the eventual shape matches the Bearer assumption.
2. B3 is narrowed: the user is present and performs login; reviewers do not receive passwords, OTPs, cookies or tokens; only non-secret shape metadata is proposed.
3. Stage A remains accurately graded as operator report + thread screenshot evidence, with platform task/session binding unverified.
4. The submitted test transcript reports 8 passing tests and exit_code=0. This is recorded as submitter-provided evidence; it was not independently rerun in this review.

## Blocking findings

### B1 — health gate is not enforced by send_once
The plan says health must pass before a single marker send. But OfflineClient.health() only returns a boolean; send_once() never checks or records a successful health result. A caller can invoke send_once() directly, or after health() returned False, and the client will still issue POST /send. The happy-path test calls health() first but there is no negative test proving a failed/omitted health check blocks send.

Required: make the client stateful so send_once refuses to call transport unless health succeeded in the current permitted session/window; invalidate that state on relevant transport/auth failures. Add tests for send without health and health failure followed by send, asserting zero POST calls.

### B2 — 180-second deadline is not enforced across an in-flight poll
poll_until checks elapsed time only before issuing each poll request. It does not check the clock after the transport returns and before accepting a terminal reply. A request that starts before the deadline but returns a matching terminal reply after 180 seconds will be accepted as succeeded, contrary to the plan's late-reply rule. The existing test only advances a fake clock through sleeps and verifies 12 polls; it does not simulate a slow request crossing the deadline. The '>' comparison also leaves the exact deadline boundary ambiguous.

Required: use an absolute monotonic deadline, check it after every transport return and before accepting any state/reply, and define whether equality is expired. Add a test where the transport advances the clock beyond the deadline before returning a matching terminal reply; expected result is unknown, never succeeded.

### B3 — send idempotency is process-local, not durable
_sent_keys is an in-memory set. It prevents a duplicate only within the lifetime of this OfflineClient instance. A process restart or a newly constructed client loses the set, so retrying the same idempotency_key after an ambiguous response can issue a second POST. That does not satisfy a durable one-send-attempt-per-key guarantee across the operation's actual restart/recovery boundary.

Required: define and implement a durable, atomic attempt ledger (or another verifiable mechanism) written before network dispatch, with safe concurrency behavior and fail-closed recovery. If persistence is intentionally out of scope, the operational plan must prohibit process restart/reconstruction and demonstrate that this constraint is enforceable; merely retaining a Python set is insufficient. Add restart/reconstruction and concurrent duplicate tests.

### B4 — secret-file boundary remains unimplemented
The plan specifies O_CREAT|O_EXCL, a 0700 directory, 0600 file, symlink/overwrite rejection, owner, atomic write, cleanup and verification. No writer/reader/cleanup implementation or tests for those controls are included. The current mock receives a secret_provider callable and tests only that a fake secret is absent from log entries and repr. It does not validate filesystem permissions, symlink handling, process arguments/environment, debug/core-dump policy, backup exclusion, or deletion verification.

Required: either keep the real-account gate explicitly blocked until a separately reviewed secret-handling component and its tests exist, or provide that offline implementation and negative tests. Do not represent the prose controls as implemented.

## Non-blocking observations
- The assumed endpoints and Bearer transport are still explicitly unverified; no real endpoint shape or authentication mechanism was tested. This is acceptable for a mock-only plan, provided it remains a hard gate before any real use.
- Submitted manifest/hashcheck are accepted as submitter-provided integrity evidence; this review did not independently recompute SHA-256.
- Submitted test output is not an independent execution result.

## Required revision
1. Enforce health success inside the client, not only in an operator checklist.
2. Enforce deadline after transport returns and before accepting terminal results.
3. Make send-attempt idempotency survive process restart and concurrent callers, or formally block restart/reconstruction with an enforceable design.
4. Implement and test secret-file creation, access, cleanup and verification; until then, no real secret may be entered.
5. Preserve Stage A's graded status and all existing user-at-the-moment authorization gates.

## Authorization and review scope
This is a plan/mock-code review only. No Hark login, account inspection, secret access, real transport request, marker send, production wiring or Cue operation was performed. This verdict does not authorize Stage B execution. Even a later plan PASS will not itself authorize real execution; the user must separately confirm at the time, and perform their own login and secret entry.
