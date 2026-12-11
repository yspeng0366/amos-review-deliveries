task_id: experimental-hark-xiaodou-20261212
delivery_sha: 14321a277a3383ca4a651df05ddd23997b4349c6
review_round: 5
run_id: run-experimental-hark-xiaodou-20261212-r5-1
verdict: PASS
next_action: 保持离线与实验车道边界；真实登录、真实派发及生产接线须另行授权并单独验收。

# Rev5 review

## Verdict

**PASS — limited to the exact Rev5 delivery at `14321a277a3383ca4a651df05ddd23997b4349c6`, the offline experimental adapter implementation snapshot, its tests, and the submitted evidence.** This is not a live-provider, account-security, or production-readiness approval.

## Fixed-SHA artifact review

Reviewed at the requested fixed SHA:

- `parallel/EXPERIMENTAL_HARK_XIAODOU_ADAPTER_REV5.md`
- `evidence/MANIFEST_EXPERIMENTAL_HARK_XIAODOU_REV5.sha256`
- `evidence/experimental_unofficial_snapshot.py`
- `evidence/test_experimental_unofficial_snapshot.py`
- `evidence/experimental_hark_xiaodou_tests_rev5.txt`
- `evidence/experimental_hark_xiaodou_rev5_hashcheck.txt`

## Findings

1. **Rev4 marker identity bypass is addressed.** `_evaluate` now checks every supplied body-level `provider_ref` and `task_id` against the selected ledger record before branching into marker or ordinary reply handling. A conflicting supplied field returns `unknown / identity_conflict`. Marker messages with conflicting supplied identity fields are excluded from marker hits.
2. **Marker success requires terminal state.** An exact marker only yields `succeeded` for `completed`, `stopped`, or `done`. A marker observed without terminal state remains `running / marker_seen_not_terminal`; absent state is not treated as completion.
3. **Previous ordinary-reply protections remain present.** Duplicate provider references are rejected; ambiguous/unknown references fail closed without polling; supplied body identity fields are checked conjunctively; ordinary assistant replies are selected only when attributable, and conflicting per-message identity fields are excluded.
4. **Targeted negative controls are present.** The Rev5 test snapshot includes body-level provider_ref conflict, body-level task_id conflict, message-level provider_ref conflict, and marker-without-terminal cases. The tests also retain the earlier cross-task, mixed-message, duplicate-reference, and ordinary identity-conflict cases.
5. **Snapshot/test binding is documented.** The test log records matching SHA-256 values between the implementation worktree file and `evidence/experimental_unofficial_snapshot.py`, and between the worktree test and `evidence/test_experimental_unofficial_snapshot.py`. The reported values match the corresponding manifest entries for the two delivered snapshots.
6. **Manifest and hashcheck are internally consistent.** The manifest covers the Rev5 report, implementation snapshot, test snapshot, and test log; the submitted hashcheck reports all four as `OK`.

## Evidence limits

- The submitted test log reports Python 3.12.3 / pytest 9.2.0 and **29 passed**. I reviewed the recorded output and test source; I did not independently execute pytest in the implementation worktree.
- The submitted hashcheck reports all manifest entries `OK`. I did not independently recompute the SHA-256 values or independently inspect the referenced external worktree files; the worktree-to-snapshot equality is supported by the submitted log.
- The report itself keeps the lane **PARTIAL / offline**. It documents an `account_label` pin rather than verified account identity, an in-memory ledger, and a process-local lock. These remain material limitations for any future live use.

## Scope boundary

This PASS closes the Rev5 code/evidence review only. No real login, provider request, live dispatch, credential handling, production connection, or production acceptance was performed or authorized by this review. Keep the adapter in its offline experimental lane; any live operation requires separate explicit authorization and a separately reviewed operational plan.
