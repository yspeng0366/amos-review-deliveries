task_id: stage0-evidence-baseline-rev2-20261211
delivery_sha: 65e77461be656120fec67fc67ab538e27f292aa1
review_round: 1
run_id: run-stage0-evidence-baseline-rev2-20261211-r1-1
verdict: REVISE
next_action: Add command-level reconciliation output and complete fixed-SHA manifest/review-commit mappings, then resubmit Stage 0 Rev3.

# Stage 0 Evidence Baseline Rev2 — Review

## Verdict

**REVISE — Stage 0 evidence baseline is not accepted at this fixed SHA.**

Reviewed exactly as committed at 65e77461be656120fec67fc67ab538e27f292aa1:
- parallel/STAGE0_EVIDENCE_BASELINE_REPORT.md
- evidence/stage0_reconcile.txt

The Rev2 changes materially improve the baseline: the prior unsupported statement that Cue injection had already been separately authorized is removed; Cue is now explicitly unverified and requires a separate explicit authorization record. The ledger now carries a substantially expanded full-SHA appendix, and the reconcile file names the repositories and commit subjects. These are accepted corrections, but the audit trail is still not independently reproducible from the two reviewed artifacts.

## Findings requiring correction

### R2-1 — The “31 passed” reconciliation result has no per-check execution record (blocking)

The reconcile file gives a generic command template:

    git -C <repo> rev-parse <short>^{commit}
    git -C <repo> log -1 --format=%s <short>
    sha256sum -c <manifest>
    git show <fixed>:<path> | sha256sum

It then lists commit identities with result=OK and concludes 31 passed, 0 failed (full-SHA resolution checks). It does not provide the actual command invocations with concrete repository paths/refs, nor the corresponding stdout/stderr or exit status for each item. A commit list plus result=OK is a reconciliation summary, not the raw audit log needed to verify that each SHA resolved and each subject matched.

The listed commit records are useful and materially better than the prior abbreviated-SHA list. However, a reviewer cannot reconstruct which exact 31 checks were run, distinguish commit-resolution checks from subject-match checks, or verify the reported count against per-check results.

**Required:** include a deterministic, line-oriented result for every check: repository, full commit SHA, command actually executed, resolved SHA, actual subject, expected subject (or explicit comparison result), and exit status. State exactly how the 31 checks are counted. Keep delivery, implementation, review, and merge roles distinct.

### R2-2 — Manifest coverage is still reported as existence rather than verified content (blocking)

The reconcile log lists only six manifest paths with exists=True (platform connectivity, agent access, full regression, integration, zero-cost E2E, and P1). That does not establish that the manifests' entries match the relevant artifacts. The report's Appendix B maps additional claim areas, including PG, Cue, CI, multi-replica, diehao audit, and P2, while the reconcile log does not show corresponding per-file verification results for those manifests.

The two explicit drift checks are useful and specific:
- PG: impl-snapshot/app/db.py at the PG fixed delivery SHA, with the stated digest.
- Multi-replica Rev2: parallel/MULTI_REPLICA_REPORT.md at the Rev2 fixed delivery SHA, with the stated digest.

But the report also states that Cue readiness, P2 bounded Rev2, and CI verification manifests are fully OK at HEAD, without the corresponding manifest command output or per-entry results in the reviewed reconcile file. Manifest existence and a statement that a check was green are not substitutes for a reproducible hash verification record.

**Required:** for every manifest claimed as verified, record its exact repository and fixed commit/ref, manifest path, actual sha256sum -c command/output and exit status, or an equivalent fixed-SHA per-file hash comparison. For each intentionally absent manifest, say so and provide the exact raw-output/artifact-to-hash mapping used instead. Preserve the known HEAD-drift caveats; do not imply that HEAD verification proves fixed-SHA verification (or vice versa).

### R2-3 — The full-SHA appendix omits review identities for some accepted claims (blocking)

Appendix A is a significant improvement, but it does not fully map every delivery and review role shown in the claim ledger. In particular:
- Claim #2 lists platform review as 6a467fd 一带 PASS 限定, but Appendix A has no corresponding full review SHA and exact subject.
- Claim #4 records a CI PASS-limited review verdict but Appendix A lists only the CI delivery SHA, not the review commit identity.

As a result, the ledger still contains accepted review claims that cannot be tied unambiguously to an immutable review artifact from the appendix. The phrase “一带” is not a stable commit reference.

**Required:** add the exact 40-character review commit SHA, repository, and exact subject for each review verdict referenced by the ledger, including platform and CI. If a review artifact does not exist or cannot be identified, mark that review linkage unavailable and narrow the corresponding acceptance claim instead of implying a completed review.

### R2-4 — Stage 1 eligibility wording should distinguish operational E2E from offline/mock baseline

The scope-freeze paragraph says Stage 1 may proceed based on the “Mock/offline baseline (#9–#12)”. Claim #9 is the zero-cost E2E channel/watcher evidence and is described as running through a cloud resident runner and local readback, not as a Mock/offline implementation baseline. Claims #10 and #12 are explicitly Mock/offline, while #11 is a read-only static audit.

**Required:** describe #9 separately as bounded operational-channel evidence, and state precisely which claims form the Mock/offline implementation baseline for Stage 1. Do not relabel the E2E evidence as Mock/offline merely because it is non-production or zero-cost.

## Accepted Rev2 corrections and retained limitations

1. The opening status now correctly says Cue remains unverified, this lane did not inject a key, and injection requires a separate explicit authorization record. The corresponding Cue paragraph also retains the unverified real-loop boundary. **This correction is accepted. This review does not authorize Cue injection.**
2. The ledger consistently marks historical test suites as not independently rerun. Test counts remain deliverer-reported, even where raw output paths are listed; this review did not rerun those suites.
3. The report retains the CI boundary as REPORTED SUCCESS / UNVERIFIED to the reviewer, notes the private Actions visibility limitation, and does not promote it to independently verified PASS.
4. The PG and multi-replica fixed-SHA drift explanations are appropriately distinguished from current-HEAD manifest state.
5. Production wiring, deployment, real accounts, credentials, Cue injection, and production readiness remain outside the accepted scope. No statement in this review grants any such authorization.

## Resubmission acceptance criteria

For Rev3:
- Close R2-1 with actual per-check command/result records and a reproducible count.
- Close R2-2 with complete fixed-ref manifest verification or explicit raw-output/hash mappings, including the currently unlogged manifest areas.
- Close R2-3 with complete immutable review-commit mappings for every ledger verdict.
- Close R2-4 by separating bounded operational E2E evidence from the Mock/offline implementation baseline.
- Keep the Cue authorization wording as corrected; do not reintroduce any claim of prior authorization without an explicit user authorization record.

**Scope of this verdict:** Stage 0 evidence-baseline documentation and reconciliation only. This is not a rejection of every underlying implementation result, nor acceptance of the Stage 0 baseline as a whole. No historical test suite was independently rerun for this review.
