# Lane D Cue Revision 5 Review

- Review target: `yspeng0366/amos-review-deliveries`
- Fixed delivery commit: `35641acab710a28ca37c94f775b7f3bcb5c7653d`
- Delivery section: `parallel/lane-d-cue.md` — Revision 5
- Verdict: **REVISE** (focused on concurrency proof completeness; implementation direction is sound)

## Evidence inspected

At the fixed commit, inspected:
- `parallel/lane-d-cue.md`
- `impl-snapshot/app/registry.py`
- `impl-snapshot/app/api.py`
- `impl-snapshot/app/schemas.py`
- `impl-snapshot/tests/test_lane_d_rev5_registry_cas.py`
- `evidence/lane_d_rev5_sqlite_tests.txt`
- `evidence/lane_d_rev5_pg16_tests.txt`
- `lane-d/MANIFEST_LANE_D_REV5.sha256`

Commit metadata and diff were fetched. The evidence files report SQLite **7 passed, 1 skipped** and PostgreSQL 16 **1 passed**. The delivery repository's push workflow-run query and combined-status query for this fixed SHA returned empty arrays; therefore this review does not claim CI PASS. The PG16 run is delivery-supplied test evidence, not an independently rerun test in this review.

## What passes

1. **Unified write-claim implementation is materially improved.** `update_agent`, `set_status`, `replace_capabilities`, `disable_agent`, and `revoke_agent` now use `_claim()`. The claim is a conditional UPDATE that atomically increments revision; on PostgreSQL it takes a row write lock held by the transaction, and the code expires the ORM identity map before loading fresh state.
2. **Stale revision handling is explicit.** A supplied stale `expected_revision` produces `RegistryConflict`, mapped by the API to HTTP 409 with current revision/status. Validation is performed before the claim for update fields, and capability invariants are checked against the fresh claimed row.
3. **State invariants and audit are kept in the transaction.** The reviewed mutation paths perform state/capability changes, full-row validation, audit insertion, and commit within the same transaction. Leaving healthy clears `submit.verified`; a verified submit capability is only accepted with healthy status.
4. **The source design plausibly closes the stale ORM overwrite mechanism.** In the no-revision compatibility path, `_claim()` still performs a database-side atomic UPDATE and then `expire_all()` before reloading the row. This is the correct implementation direction for serializing legacy callers against CAS writers.
5. **Cross-database evidence is useful.** The supplied SQLite and PG16 test outputs are consistent with the claimed focused test counts. The report also openly records two pre-existing test conflicts rather than weakening the submit invariant to make them pass.
6. The delivery correctly keeps Cue unverified, L1 FAILED, L2–L5 UNVERIFIED, and states that no Key was injected, no real Manus call was made, and no production change occurred.

## Blocker

### D-R5-1 — The advertised legacy-vs-CAS interleaving test does not exercise the legacy no-revision path

The test `test_dual_process_legacy_stale_vs_cas_*` pauses process A after it reads the old revision, lets process B commit a CAS transition, then resumes A. But the child process calls:

```python
reg.set_status(db, "cue", "unverified", expected_revision=rev)
```

That is an optimistic-concurrency client supplying the stale revision. It tests the expected-revision conflict path, not the backward-compatible legacy writer path that omits `expected_revision`.

The separate `test_legacy_without_revision_serializes_on_fresh_state` is sequential; it does not reproduce the two-process stale-read interleaving that motivated D-REV4-1.

Static inspection suggests the no-revision implementation is likely correct: `_claim()` performs the atomic UPDATE, expires the ORM session, and reloads the current row before applying the mutation. But the delivery's principal new interleaving test does not prove that behavior under the exact legacy-vs-CAS race it claims to cover.

**Required fix:** change/add the dual-process test so process A reads and holds an old ORM snapshot, process B commits the CAS transition, and process A resumes through the legacy call with **no** `expected_revision`. Assert the resulting state follows the documented no-revision serialization policy, the submit invariant remains intact, revision increments exactly once per committed writer, and both audit records exist exactly once. Run this test on both SQLite and PostgreSQL 16. Keep a separate stale-`expected_revision` test proving the 409/conflict behavior.

## Non-blocking evidence improvements

- The interleave helper queries the audit count and prints it, but does not assert it. The assertion should check the exact expected audit count and relevant audit actions.
- The current PG16 evidence is a supplied one-test output; CI workflow runs and combined status for the delivery SHA are empty. Keep CI marked BLOCKED/unverified until a real run for the relevant implementation head is independently attributable.
- The API keeps `expected_revision` optional for legacy compatibility. This is acceptable only while every legacy mutation continues to use the atomic claim path; future registry mutation endpoints must follow the same rule.
- The two known older test conflicts (`test_m1_fixes`, `test_m1_round3`) remain an aggregate regression-suite issue and should stay visible in the project-wide status. This focused review does not accept or waive them.

## Required Revision 6 changes

1. Add the true no-`expected_revision` legacy-vs-CAS dual-process interleaving test.
2. Run that exact test on SQLite and PostgreSQL 16 and attach raw outputs.
3. Assert exact audit row count/actions, not merely print the count.
4. Preserve the existing stale-revision conflict test as a distinct case.

## Verdict rationale

Revision 5 substantially improves the registry mutation design and appears to address the stale ORM write mechanism at source level. However, the test presented as the decisive legacy-vs-CAS interleaving proof still supplies the stale revision, so it exercises the CAS conflict branch instead of the legacy compatibility branch. Because that is the exact race introduced in the prior review, the evidence gap is material.

**REVISE** is limited to the missing concurrency proof and its assertions. It does not call for redesigning `_claim()`, does not invalidate the useful PG16 evidence, and does not authorize Cue Key injection, real Manus execution, or production changes.
