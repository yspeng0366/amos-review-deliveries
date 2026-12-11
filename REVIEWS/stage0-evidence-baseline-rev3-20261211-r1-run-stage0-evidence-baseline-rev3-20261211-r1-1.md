task_id: stage0-evidence-baseline-rev3-20261211
delivery_sha: 3c9c231bd3644c7350feffb6042742cc67458a46
review_round: 1
run_id: run-stage0-evidence-baseline-rev3-20261211-r1-1
verdict: REVISE
next_action: Correct the reconcile pass/fail total, record fixed-ref manifest verification and repository working directories, and separate Stage 1 operational E2E evidence from Mock/offline baseline before resubmitting Rev4.

# Stage 0 Evidence Baseline Rev3 — Review

## Verdict

**REVISE — Stage 0 evidence baseline is not accepted at this fixed SHA.**

Reviewed exactly as committed at 3c9c231bd3644c7350feffb6042742cc67458a46:
- parallel/STAGE0_EVIDENCE_BASELINE_REPORT.md
- evidence/stage0_reconcile.txt

Rev3 makes substantial progress: it adds per-check command/output records, adds the platform and CI review commit identities, and records manifest command outputs including known HEAD drift. However, the new audit log contains a direct pass/fail accounting contradiction, does not provide a reproducible fixed-ref manifest verification trail, and leaves the prior Stage 1 classification issue unchanged.

## Findings requiring correction

### R3-1 — Reconcile summary contradicts three recorded nonzero exit statuses (blocking)

The reconcile log has checks #1–#66 for commit resolution/subject lookup and checks #67–#78 for manifest verification. Three manifest checks explicitly failed:
- #67, MANIFEST_PG_RERUN at HEAD: exit=1; impl-snapshot/app/db.py is FAILED.
- #68, MANIFEST_PLATFORM_CONNECTIVITY at HEAD: exit=1; impl-snapshot/app/gateway.py is FAILED.
- #72, MANIFEST_MULTI_REPLICA_REV2 at HEAD: exit=1; parallel/MULTI_REPLICA_REPORT.md is FAILED.

Despite these recorded failures, the final line states: "78 passed, 0 failed". That summary is false against the log immediately above it. Based on the recorded exit statuses, the aggregate is 75 successful checks and 3 failed checks, unless the author supplies a clearly defined alternative classification. A known drift is still a failed HEAD manifest check; it cannot be counted as passed.

The report's drift discussion names PG db.py and multi-replica report drift, but does not mention the platform gateway.py mismatch shown by check #68. This omission makes the drift inventory incomplete.

**Required:** correct the aggregate to match the recorded outcomes; explicitly classify all three nonzero results as failures or separately identified expected drift (without counting them as passed); add the platform gateway drift to the report with its cause and fixed-ref verification evidence. Keep raw exit codes unchanged.

### R3-2 — Manifest checks are against HEAD, not the fixed claim refs (blocking)

Checks #67–#78 all execute `sha256sum -c <manifest>` against the current checkout/HEAD. This is useful evidence about the current working tree, including drift, but it does not verify the manifests at the immutable delivery commits that the ledger claims as accepted evidence.

The report states that the PG and multi-replica manifests match their respective fixed delivery SHAs, and the reconcile log from Rev3 now records HEAD results. However, the reviewed reconcile artifact does not include the actual fixed-ref command/output for those claims (for example, the exact `git show <delivery-sha>:<path> | sha256sum` result and expected digest comparison). Nor does it show fixed-ref manifest checks for the other manifest-backed claims. The report's Appendix B still describes some entries only as "HEAD 全 OK" or points to raw output paths without an exact fixed-ref hash mapping.

**Required:** for every manifest-backed claim, record repository, immutable commit SHA, manifest path, each manifest entry's fixed-ref digest comparison, and the comparison result. Record HEAD checks separately as drift diagnostics. Where a manifest is absent or the evidence is raw output rather than a manifest, identify exact artifact paths and hashes at the fixed delivery SHA. Do not treat HEAD success as proof of fixed-SHA integrity.

### R3-3 — The command log still omits the working-directory identity for relative repository commands (blocking)

Checks #1–#54 label the repository as amos-review-deliveries but execute commands as `git -C . ...`. The log does not identify the actual working directory represented by `.` or the checkout/ref state used for those commands. In contrast, checks #55–#66 provide an absolute path for amos-hub-impl. A repository label alone does not prove that `git -C .` ran against the named repository.

The command outputs do provide useful full SHA resolutions and actual subjects, so this is a partial closure of the previous missing-command-record issue. But without the concrete working directory or repository identity output, the first 54 checks are not independently reproducible from the log.

**Required:** record the canonical checkout path (or an unambiguous repository root identifier), `git rev-parse --show-toplevel`, and the relevant ref/commit context for the relative commands. Include expected subject or a machine-checkable subject comparison for each commit record. Preserve the distinction between delivery, review, implementation, and merge roles.

### R3-4 — Stage 1 scope still misclassifies operational E2E and static audit as Mock/offline baseline (blocking)

The scope-freeze paragraph still says Stage 1 may proceed based on "Mock/offline baseline (#9–#12)". This repeats the Rev2 issue:
- #9 is bounded operational-channel E2E evidence involving a resident cloud runner and local readback, not a Mock/offline implementation baseline.
- #11 is a read-only static audit, not an implementation baseline.
- #10 and #12 are the claims explicitly identified as Mock/offline implementation scope.

**Required:** separate #9 as bounded operational-channel evidence; identify #10 and #12 as the Mock/offline implementation baseline; describe #11 as read-only static audit/reference material. State which exact accepted baselines Stage 1 may rely on, without expanding their acceptance scope.

## Corrections accepted in Rev3

1. The reconcile log now enumerates checks and includes command text, stdout, and exit status. This is a meaningful improvement over the prior summary-only audit record, although the repository working directory remains unspecified for checks #1–#54.
2. The full-SHA appendix now includes the platform review commit c2731f91ec8747238a772fec525203888a66ed3f and CI review commit 6a467fda01355b6d7ca7f463e60b580dbd5c3fa3, with subjects. This closes the specific missing identity references raised in Rev2.
3. Cue remains explicitly unverified; the report says no key was injected in this lane and injection requires a separate explicit authorization record. This correction is accepted. This review does not authorize Cue injection.
4. Historical test suites remain marked as not independently rerun. Reported test counts remain deliverer-reported; this review did not rerun those suites.
5. CI remains REPORTED SUCCESS / UNVERIFIED to the reviewer. The private Actions visibility limitation is retained.
6. Production wiring, deployment, real accounts, production credentials, Cue injection, and production readiness remain outside the accepted scope. No statement in this review grants any such authorization.

## Rev4 resubmission criteria

- Close R3-1 with an accurate reconciliation total and a complete drift inventory, including platform gateway.py.
- Close R3-2 with fixed-ref per-entry manifest verification (or exact raw-artifact/hash mappings) for every manifest-backed claim; keep HEAD diagnostics separate.
- Close R3-3 with explicit checkout identity/working directory and reproducible subject checks for all relative-path commands.
- Close R3-4 by separating bounded operational E2E, Mock/offline implementation baseline, and read-only static audit.
- Preserve the corrected Cue authorization boundary and all non-production scope limits.

**Scope of this verdict:** Stage 0 evidence-baseline documentation and reconciliation only. This is not a rejection of every underlying implementation result, nor acceptance of the Stage 0 baseline as a whole. No historical test suite was independently rerun for this review.
