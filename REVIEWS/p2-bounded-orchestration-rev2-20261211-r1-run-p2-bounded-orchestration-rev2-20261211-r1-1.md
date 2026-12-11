task_id: p2-bounded-orchestration-rev2-20261211
delivery_sha: 7516162b8c097b0b5239955ec8e1eb3aaf93d4e8
review_round: 1
run_id: run-p2-bounded-orchestration-rev2-20261211-r1-1
verdict: PASS
next_action: P2 Rev2 Mock/离线范围通过；保持生产接线、真实账号、凭据与 Cue 注入关闭，任何扩展另行授权和审查。

# P2 bounded orchestration Rev2 — Review R1

## Scope and fixed revision

Reviewed exactly as committed at `7516162b8c097b0b5239955ec8e1eb3aaf93d4e8` (not a moving branch):

- `parallel/P2_BOUNDED_ORCHESTRATION_REPORT.md`
- `evidence/MANIFEST_P2_BOUNDED_REV2.sha256`
- `evidence/p2_rev2_tests.txt`
- `evidence/p2_rev2_red_on_old.txt`
- The manifest-listed implementation and tests:
  - `orchestration/bounded.py`
  - `orchestration/test_bounded.py`
  - `orchestration/adapter_contract.py`
  - `orchestration/test_adapter_contract.py`

The fixed commit resolves to the requested SHA. The report describes the Rev2 delta as limited to `bounded.py` and `test_bounded.py`; the adapter contract remains part of the reviewed baseline. The manifest lists SHA-256 entries for both implementation modules, both test modules, the report, and both evidence files.

## R1 findings — disposition

### 1. Timed-out waiters cannot start user code after the run returns

**R1 finding: closed.**

The Rev2 implementation adds a per-member `_Slot` state machine (`pending → running | expired | cancelled`) protected by a dedicated lock.

- The coordinator calls `terminalise_pending("expired")` or `terminalise_pending("cancelled")` when overall timeout/cancellation wins.
- A worker acquires the shared semaphore and the member/session lock before calling `try_start()`.
- `try_start()` checks the slot state, cancellation token, and absolute monotonic deadline while holding the same slot lock. Only then does it transition the slot to `running` and invoke `spec.execute()`.
- If the coordinator terminalized the slot first, or the deadline has elapsed, the worker returns a timed-out/cancelled outcome without invoking user code.
- This is per-slot cancellation; it does not cancel the shared token and therefore does not incorrectly cancel sibling members.

The two regression tests exercise both relevant wait paths:
- same member/session lock waiter;
- cross-run waiter blocked on the orchestrator-wide semaphore.

In each case, the holder is released only after the waiting run has returned `timed_out`; the test then asserts the waiter callback remains uncalled. This directly addresses the R1 late-start defect. A member that already crossed the atomic start gate before expiry may still finish as a zombie, consistent with the documented thread-cancellation limitation; it retains its session lock until it returns.

### 2. ReviewOpinion identity forgery is rejected

**R1 finding: closed.**

For a returned `ReviewOpinion` dataclass, `_parse_opinion()` now checks all six identity fields against the active reviewer and run context:

- `member_id`
- `session_id`
- `task_id`
- `run_id`
- `input_version`
- `input_fingerprint`

Each field must be a string and exactly match the expected value. The implementation then validates recommendation/comments/findings using the same bounded field validator as mapping output and reconstructs a fresh opinion from trusted context. It no longer passes the reviewer-supplied dataclass through unchanged.

The added tests independently forge each identity field and exercise invalid field types. They assert that the rogue opinion is discarded, the run becomes partial, a violation is recorded, and the summarizer receives only the honest reviewer opinion. The valid dataclass path is also tested and normalized.

### 3. Malformed findings no longer escape review failure isolation

**R1 finding: closed.**

The shared `_validate_opinion_fields()` validator accepts findings only as:
- a string (normalized to a one-element tuple); or
- a list/tuple of at most 100 strings, each at most 2,000 characters.

Mappings, bytes, non-iterables, mixed-type sequences, and over-limit collections are rejected. Recommendation must be a non-empty string within the 256-character bound; comments must be a string within the 10,000-character bound.

Mapping and dataclass opinion paths use the same validator. `review()` also wraps opinion parsing so an unexpected parser exception is converted into a recorded reviewer failure rather than escaping the orchestration call. The regression tests cover malformed findings, malformed comments/recommendations, valid string/list/tuple findings, and ensure only valid opinions reach the summarizer.

## Test and evidence review

The delivered full test output records:

```
494 passed, 248 subtests passed in 52.24s
EXIT=0
```

The old-code regression artifact records the new tests run against the pre-Rev2 implementation, with 40 failures and EXIT=1. In particular, both waiter tests demonstrate the original late-execution behavior, while the identity and malformed-opinion tests exercise the prior validation/failure-isolation gaps.

These are **delivery-provided test records**, not an independent local rerun by this reviewer. I inspected the test evidence and the corresponding fixed-SHA implementation; I do not represent the reported counts as independently reproduced.

## Adapter contract and boundary

The Rev2 report says the adapter-contract module is unchanged. The fixed-SHA adapter implementation/tests remain within the previously reviewed Mock/offline contract: explicit transport-specific evidence, constrained state transitions, immutable run identity/evidence, fail-closed retryability, and Mock idempotent submission. No Rev2 change observed here expands that boundary.

The delivery remains Mock/offline only. This PASS does **not** authorize or establish:
- real provider adapters or real account use;
- production orchestration wiring or deployment;
- credential or production-secret injection;
- Cue injection or a production end-to-end acceptance claim.

## Verdict

**PASS — P2 bounded orchestration Rev2, Mock/offline implementation scope.**

All three blocking findings from R1 are closed in the fixed-SHA implementation and covered by targeted regression tests. The delivered full-suite evidence reports 494 passed and EXIT=0; it was not independently rerun for this review. The verdict is limited to the reviewed Mock/offline code and evidence at `7516162b8c097b0b5239955ec8e1eb3aaf93d4e8`. Production wiring, real accounts/providers, credentials, and Cue remain outside scope and require separate authorization and review.
