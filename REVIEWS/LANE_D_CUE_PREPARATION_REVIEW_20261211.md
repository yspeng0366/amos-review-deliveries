# Lane D Cue Preparation Independent Review — REVISE

- Review date: 2026-12-11
- Fixed delivery commit: `607e0e60df2eddd2ad68b483b34833787b66e242`
- Delivery file: `parallel/lane-d-cue.md`
- Verdict: **REVISE — the report describes a potentially careful preparation workflow, but the fixed delivery contains no auditable script source, full hash manifest, adapter source, or test source. The security-critical claims cannot be independently verified.**

## 1. Fixed-SHA evidence inspected

The delivery commit adds only `parallel/lane-d-cue.md` (18 lines). It reports:
- `amos-cue-inject.sh` (170 lines), abbreviated SHA256 `a6a85010…ca39d`;
- `amos-cue-verify.py` (530 lines), abbreviated SHA256 `57a75488…aa2c41`;
- syntax checks and a local adapter test run of 50 passed;
- no Key injection, no real Manus call, and no production modification.

The report does not include either script, the complete SHA256 digests, a machine-readable manifest, the adapter implementation, the named test files, or raw test output. Searches of the accessible delivery repository for the two script filenames and `cue-adapter.md` returned no matching source files. Therefore the reported VPS readback is not reproducible from this fixed delivery package.

## 2. Review findings

### D-REV1 — Critical: injection script is unavailable for source audit

The most important properties are assertions only: stdin-only secret handling, no argv/env/history/log/temp-file leakage, ownership/mode/symlink checks, `O_NOFOLLOW`, atomic replacement, fsync, backup permissions, limited container recreation, health timeout, and rollback classification.

Without the exact script bytes and complete digest, none of these properties can be confirmed. Shell syntax validation does not establish these security properties.

### D-REV2 — Critical: verification state machine and exactly-once evidence are unavailable

The report claims a durable `intent → provisional → submitting → planned → done|failed` state machine, flock serialization, marker ordering, no automatic retry after ambiguous submission, definitive-rejection allowlisting, database-backed exactly-one acceptance evidence, and registry rollback/readback.

These are high-impact state and recovery guarantees. The verifier source, its dependencies, state/marker format, database query definitions, and tests are absent. In particular, the stated “exactly one delivered turn + one completed dispatch + result marker” needs inspection for transaction boundaries, task/turn correlation, stale markers, concurrent invocations, crash windows, and false-positive matching.

### D-REV3 — Adapter test result is not independently reproducible

The report names `tests/test_manus_adapter.py` and `test_adapters.py` and claims 50 passed against implementation HEAD `c985a1d`, but this delivery does not provide the implementation snapshot, test source, full commit identity, dependency lock, or raw output. This is recorded as reported evidence only, not an independently accepted test result.

### D-REV4 — Version naming mismatch

The document says the script header identifies R3 while the ledger calls it R10.3 Fix3. The fixed hashes should determine identity, but the package does not supply complete digests or source bytes. Align the version labels after source is packaged.

## 3. What is accepted

- The declared operational boundary is appropriate: no Key injected, no real Manus request, no production changes.
- The report explicitly preserves Cue as `unverified`, with L1 FAILED and L2–L5 UNVERIFIED.
- The report does not misrepresent the local fake-transport adapter tests as real Manus validation.

These are status/authorization facts in the report, not proof that the scripts are safe to execute.

## 4. Required resubmission

1. Add the exact 170-line injector and 530-line verifier source to the immutable delivery, or provide an immutable accessible source artifact. Include complete SHA256 digests and verify them against the checked-in bytes.
2. Include the exact adapter source snapshot, exact test source, full implementation commit SHA, dependency versions/lock, and unedited test output for the claimed 50-pass run.
3. Add focused tests or reproducible evidence for secret non-disclosure across process listings/environment/history/logs/temp files; symlink and TOCTOU resistance; atomic write and crash recovery; backup permissions; each rollback/exit-code branch; concurrent verifier invocations; and all ambiguous submission crash windows.
4. Demonstrate that `outcome_unknown` is terminal for automatic submission retry, and that a false/stale/mismatched marker cannot satisfy the database-backed acceptance condition.
5. Reconcile R3 versus R10.3 Fix3 naming and preserve the exact tested script hashes in the delivery report.

## 5. Verdict and boundary

**REVISE.** This is a preparation report, not an accepted security audit of the injector/verifier. Do not inject a Key, run the scripts against production, call real Manus, or mark Cue verified on the basis of this delivery. Once exact source and reproducible evidence are supplied, the review can be completed against the fixed hashes.

---
Independent fixed-SHA review.
