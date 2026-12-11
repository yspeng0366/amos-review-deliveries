task_id: p2-bounded-orchestration-20261211
delivery_sha: e5b987f0e0851763d251ce659a15e1ba4c3101ac
review_round: 1
run_id: run-p2-bounded-orchestration-20261211-r1-1
verdict: REVISE
next_action: 修复超时后排队成员仍可能执行、ReviewOpinion身份伪造及畸形findings崩溃；补回归测试后提交固定SHA复审。

# P2 bounded orchestration review — Round 1

## Scope and basis

Reviewed the fixed delivery commit e5b987f0e0851763d251ce659a15e1ba4c3101ac, specifically:
- parallel/P2_BOUNDED_ORCHESTRATION_REPORT.md
- evidence/MANIFEST_P2_BOUNDED.sha256
- Manifest-listed implementation and tests: orchestration/bounded.py, orchestration/test_bounded.py, orchestration/adapter_contract.py, and orchestration/test_adapter_contract.py.
- Acceptance requirements in REVIEWS/DIEHAO_AMOS_NEXT_TASKBOOK_20261211.md, sections 4 and 5.

The manifest lists SHA-256 entries for both implementation modules, both test modules, and the report. The report records 32 bounded-orchestration tests, 51 adapter-contract tests, and a merged suite result of 485 passed / 208 subtests / EXIT=0. These are delivery-reported results; I did not independently execute the suite in this review.

## What is accepted in principle

1. The implementation keeps injected member callables as the execution boundary and explicitly scopes the delivery to Mock/offline. No real provider, account, credential, production connection, or Cue injection is introduced.
2. Snapshot canonicalization rejects credential-shaped keys before member execution, computes a stable fingerprint, and gives each member a deep copy.
3. The parallel/review/relay APIs carry task/run/input identity. The relay has a hard 32-hop ceiling and repeat-participant detection with explicit return-to-control behavior.
4. Review contract and final verdict are separate from reviewer recommendations. The summarizer is the only component constructing FinalVerdict; ordinary mapping-based reviewer output cannot directly set the forbidden contract/verdict keys.
5. The adapter contract has explicit states, transport-specific evidence kinds, fail-closed retryability mapping, strict serialized field sets, timezone-aware timestamps, and no-resend behavior in the Mock adapter. submission_unknown cannot transition back to submitted or not_started.
6. The tests cover the principal happy paths, parallel caps, cancellation, timeouts, session serialization, state transitions, credential-shaped identities, and Mock submit idempotency.

These strengths do not close the blockers below.

## Blocking findings

### P2-A — A member waiting on a semaphore/session lock can execute after its run has timed out

**Location:** orchestration/bounded.py, _run() around lines 855–916 and _execute() around lines 918–954.

_run() marks an unfinished slot TIMED_OUT when the overall deadline expires, then calls executor.shutdown(wait=False, cancel_futures=True). That only cancels futures which have not started. A worker already running but blocked in the semaphore or session lock is not cancelled. Once the semaphore/session lock becomes available, _execute() checks only the shared cancellation token; it does not check the run deadline or whether that slot has already been timed out. It can therefore call spec.execute(request) after the caller has already received an overall-timeout result.

The same race can occur across concurrent runs when one run's worker is waiting for a session lock held by another run. The reported timeout then does not mean the member was prevented from starting. This violates bounded execution and creates a late-side-effect risk.

**Required fix:**
- Give each slot an explicit start/expiry/cancel state that is checked atomically immediately before invoking spec.execute, after acquiring both the semaphore and session lock.
- Propagate the absolute run deadline into the worker; if the deadline elapsed or the slot was already terminalized by the coordinator, return without invoking the member.
- Ensure timeout terminalization and the worker's transition into user code cannot race past one another. Do not cancel the shared run token merely to stop one slot if that would incorrectly cancel sibling work.
- Add deterministic regression tests for both a same-session lock waiter and a cross-run semaphore waiter. Let the holder release only after the waiting run has returned timed_out, then assert the waiting member callback count remains zero.

### P2-A — A returned ReviewOpinion can forge its run and input identity

**Location:** orchestration/bounded.py, _parse_opinion() around lines 1052–1060.

When reviewer output is already a ReviewOpinion, the implementation checks only raw.member_id == reviewer.member_id and returns the object unchanged. It does not validate session_id, task_id, run_id, input_version, or input_fingerprint against the current reviewer and run context. A reviewer can therefore supply an opinion attributed to the expected member but bound to another task/run/snapshot; that forged identity is then passed to the summarizer and exposed in ReviewResult.opinions.

**Required fix:**
- Validate every identity and fingerprint field of a returned ReviewOpinion against the current MemberSpec and _Context; reject any mismatch as a failed/policy-violation review.
- Validate the recommendation/comments/findings field types and bounds for the dataclass path just as strictly as for mapping output.
- Add tests that forge each identity field independently and assert the opinion is discarded, a violation is recorded, and the summarizer never receives it.

### P2-A — Malformed mapping findings can escape the review failure-isolation path

**Location:** orchestration/bounded.py, _parse_opinion() around lines 1080–1090.

For mapping-based reviewer output, findings is accepted as a string or otherwise iterated directly. Values such as None, an integer, or a non-iterable object raise TypeError during parsing. This parsing occurs outside the member execution exception handler, so one malformed reviewer response can raise out of review() instead of becoming a failed reviewer outcome with an honest partial result.

**Required fix:**
- Require findings to be a string or a bounded sequence of strings (reject mappings/bytes and other shapes), and convert validation failures into a recorded reviewer failure rather than allowing them to escape the orchestration call.
- Add regression cases for findings=None, integer, mapping, and a valid string/list; verify malformed responses do not invoke an invalid summarizer input and do not crash the review call.

## Evidence and verification notes

- The report's test totals and EXIT=0 are recorded as delivery claims, not independent verification by this reviewer.
- The manifest binds source/test/report files, but does not include a raw test log or a separate machine-readable test receipt. The report gives the command and aggregate count, not the complete stdout. Include the full output/exit evidence in the next delivery if the taskbook's “complete output” requirement is to be auditable.
- No production-readiness conclusion follows from this Mock/offline review. Real provider adapters, real accounts, credentials, production wiring, and Cue remain outside this authorization and outside this verdict.

## Verdict

**REVISE — P2 Mock/offline implementation is not accepted yet.**

The adapter state-contract design is substantially aligned with the taskbook, and several bounded-orchestration safeguards are sound. However, the timeout race can execute a member after the run has already returned timed out, and review identity validation/failure isolation have concrete gaps. Close the three blocking findings, add the specified regression tests and complete test evidence, then submit a new fixed delivery SHA for review.
