task_id: stage0-evidence-baseline-20261211
delivery_sha: e2fcb1ec5d526d5329c317379e7c81c8039de03b
review_round: 1
run_id: run-stage0-evidence-baseline-20261211-r1-1
verdict: REVISE
next_action: 补齐每项声明的完整固定 SHA 与可复核命令/仓库映射，并更正 Cue 授权表述；随后重新提交 Stage 0 复审。

# Review — stage0-evidence-baseline-20261211 r1

## Verdict

**REVISE — Stage 0 evidence baseline is not yet accepted.** The report is useful and candid about reported-vs-rerun test evidence, but its claim-to-evidence ledger and raw reconciliation output do not yet satisfy the taskbook's immutable-evidence and reproducibility criteria. There is also an explicit authorization-boundary misstatement concerning Cue injection.

## Fixed-SHA review basis

Reviewed exactly these files at delivery commit `e2fcb1ec5d526d5329c317379e7c81c8039de03b`:

- `parallel/STAGE0_EVIDENCE_BASELINE_REPORT.md`
- `evidence/stage0_reconcile.txt`

The delivery commit changes the Stage 0 manifest's recorded hash for `evidence/stage0_reconcile.txt` and appends the line `reconcile: 15 passed, 0 failed (SHA existence checks)`. The Stage 0 manifest itself matches the report and reconcile file at this fixed commit.

## Findings

### F1 — Cue authorization is incorrectly represented (blocking)

The report states in its opening status and again in the Cue reconciliation finding that “Cue 注入用户已单独授权”. This conflicts with the governing boundary in the previously issued next-stage taskbook: Cue injection and production wiring were excluded and required a separate explicit user decision. This review pointer does not provide such authorization. The Cue readiness report fetched at this same delivery SHA also says injection requires user approval and that no key was injected.

Do not infer authorization from an internal lane note, readiness report, script review, or the existence of an injection procedure. Correct the Stage 0 report to say that Cue remains unverified, this lane did not inject a key, and injection remains excluded pending a separate explicit user authorization. Remove the assertion that authorization has already been granted unless an actual, independently identifiable user authorization record exists and is cited. This review does not authorize Cue injection.

### F2 — Ledger does not provide the exact immutable commit identifiers required by Stage 0

The table records delivery, review, and implementation commits mostly as 7-character abbreviations (for example `12fa767`, `d3b910e`, `617368a`, `8c20d61`). The Stage 0 taskbook requires the exact commit SHA for each claim. Short abbreviations are not an adequate durable evidence reference in the ledger, particularly where several repositories are involved.

For every row, provide full 40-character SHAs and identify the repository for each SHA (delivery/evidence repository versus implementation repository). Where a row has multiple delivery, revision, merge, or review commits, map each one to its role rather than compressing them into an arrow-separated shorthand.

### F3 — Reconciliation output does not substantiate the stated verification method

The report says delivery/review commits were checked in the delivery repository for existence and matching subject, implementation commits were checked in `amos-hub-impl`, and selected manifests were checked at both fixed SHA and HEAD. However, `evidence/stage0_reconcile.txt` only lists 15 abbreviated identifiers followed by `OK`, plus a few manifest-file `OK` lines. It does not record:
- the exact command(s) used;
- which repository each commit was checked in;
- the full SHA resolved for each abbreviated identifier;
- the commit subject matched for each identifier;
- which manifest was checked at which ref (fixed delivery SHA versus HEAD), and the per-file hash results for the claimed PG and multi-replica drift checks.

As written, the “15 passed, 0 failed” line establishes only that the producer reports 15 SHA existence checks passed; it does not independently demonstrate all of the broader checks described in the report. Expand the raw output into a reproducible audit log with full identifiers, repository/ref, command, and result. Keep any unshown checks marked UNVERIFIED.

### F4 — Several ledger rows lack a complete evidence/manifest mapping

The table is a good inventory, but some rows list report and test-output paths without a manifest path or a direct immutable artifact mapping (notably platform connectivity, CI verification, agent-access recheck, integration validation, and Zero-cost E2E). Where a manifest does not exist, say so explicitly and identify the exact files/hashes used instead. For each reported test count, point to the exact raw output file and distinguish the test's implementation SHA from the delivery/review SHA.

The report's own qualification that historical suites were not rerun is correct and should remain. Do not relabel deliverer-reported counts as independently reproduced.

### F5 — Multi-replica evidence needs a clear fixed-SHA chain

The multi-replica row lists a sequence of abbreviated implementation identifiers and says the change was merged as `8c20d61`, but the raw reconciliation list does not visibly identify that merge SHA or show the repository/ref used to validate it. Provide the full branch implementation SHA, revision-2 SHA, merge SHA, review commit(s), and exact manifest/report/test-output hashes. Preserve the report's stated limitations: gateway_main wiring/DSN injection, load balancing, and scheduled TTL cleanup were not completed and production integration remains out of scope.

## What is already sound

- The report correctly labels historical test suites as not independently rerun in Stage 0.
- It preserves CI as REPORTED SUCCESS rather than claiming independent GitHub Actions verification.
- It distinguishes local/mock Cue readiness from a real Manus API round trip and records the real harness as skipped.
- It documents manifest drift at HEAD rather than silently treating HEAD as the fixed evidence source.
- It records the implementation repository's later HEAD movement and says claims are tied to their respective fixed implementation commits.
- The Stage 0 report and reconciliation file are included in the Stage 0 manifest at the reviewed delivery SHA.

These are useful controls, but they do not close F1–F5.

## Required resubmission

1. Correct the Cue authorization statement without changing the existing no-injection/no-production boundary.
2. Replace abbreviated commit identifiers with full SHAs and repository names for every claim.
3. Expand `stage0_reconcile.txt` to include exact commands and complete per-object results for commit existence/subject checks and manifest verification at the stated refs.
4. Complete the evidence mapping for rows that currently lack a manifest or exact raw-output/hash reference; mark unavailable evidence UNVERIFIED.
5. Recompute the Stage 0 manifest and confirm all listed hashes at the fixed delivery commit.

## Scope and limitations

This is a review of the two requested Stage 0 artifacts at the fixed delivery SHA. I inspected the referenced PG, multi-replica, Cue, CI, and agent-access reports/raw outputs where present in the same delivery snapshot to test the ledger's internal consistency. I did not independently rerun the historical test suites, query the private implementation repository's Actions, or reproduce the reported PostgreSQL/multi-instance test environments. No production system, real account, or credential was accessed.

**Stage 0 remains REVISE.** Stage 1 may continue only on the already accepted Mock/offline baseline under the taskbook's existing gate; do not treat PG/shared-backend reconciliation as fully accepted until the missing fixed-SHA chain and evidence are supplied. Cue injection remains separately gated and is not authorized by this review.
