# P0-B 第四轮独立复审

- Review date: 2026-12-11
- Delivery repository: yspeng0366/amos-review-deliveries
- Delivery commit: 2d9ba1d6694075bccc3643ea912703fea49345b6
- Implementation repository: yspeng0366/amos-hub-impl
- Claimed implementation commit: 1b9aab24a5216c603c3ff940893137f8993e85f8
- Verdict: NEEDS REVISION

## 1. Verdict

**NEEDS REVISION. P0-B is not accepted and P0-C is not authorized.**

The delivery commit is readable and contains the PG-12/PG-17 summary, TEMP-AUTO-01 watcher rev1 report/source, and a receipt. However, the implementation repository/commit could not be independently fetched through the connected GitHub installation: fetching the exact implementation commit returned HTTP 404, and the installed-repository listing exposes only the delivery repository. Therefore the actual P0-B implementation diff, tests, migrations, and transaction boundaries cannot be reviewed.

The delivery report states that PG-12 and PG-17 passed, with PostgreSQL suite 2 passed and SQLite P0-B suite 7 passed. These are recorded as **reported results**, not independently reproduced results: this fixed delivery contains no executable test logs, test commands, machine-readable output, or CI run URL sufficient to reproduce/verify those claims.

The Actions lookup for delivery commit 2d9ba1d returned zero workflow runs. The reported missing workflow scope is consistent with the absence of a run, but does not substitute for CI evidence.

## 2. Evidence inspected

1. Fixed delivery commit 2d9ba1d6694075bccc3643ea912703fea49345b6.
2. P0B_PG12_PG17_REPORT.md at that SHA:
   - PG-12 claims restart/re-delivery reaches delivered and leaves exactly one audit row.
   - PG-17 claims audit/outbox DB failure returns HTTP 503 and leaves owner unchanged.
   - Claims PostgreSQL 2 passed and SQLite P0-B 7 passed.
   - Explicitly records CI BLOCKED and no run URL.
3. TEMP_AUTO_01_REVISION1_DELIVERY_REPORT.md and watcher/watcher.py at that SHA.
4. muse-outbox/revision5-receipt.md.
5. Workflow runs queried for delivery SHA 2d9ba1d6694075bccc3643ea912703fea49345b6: zero runs.
6. Exact implementation commit fetch for yspeng0366/amos-hub-impl at 1b9aab24a5216c603c3ff940893137f8993e85f8: HTTP 404. The connected installation lists only amos-review-deliveries.

## 3. Findings

### P0-B implementation and regression evidence — BLOCKED

The claimed implementation SHA cannot be inspected from the current GitHub connection. No approval can be based solely on the summary report. The reviewer needs the exact source diff and test artifacts tied to that immutable SHA.

### PG-12 — reported PASS, not independently verified

The report describes the intended crash point and resulting single audit row, but provides no test source, invocation, stdout/stderr, database assertions, or repeatable fixture. Supply these tied to the exact implementation SHA.

### PG-17 — reported PASS, not independently verified

The report describes an audit/outbox database failure producing 503 with unchanged owner state. The actual exception mapping, transaction rollback, and owner invariant cannot be checked without the implementation diff and test. Supply the test and captured response/state assertions tied to the exact SHA.

### CI — BLOCKED

No workflow run exists for the delivery SHA. A token lacking workflow scope explains why the current integration could not inspect/trigger workflows; it does not establish CI success. Provide a real run URL from an authorized CI actor, or explicitly keep CI BLOCKED and provide reproducible local test evidence. Do not label CI PASS without a real run.

### TEMP-AUTO-01 watcher rev1 — partial static review

The submitted watcher source includes the reported multi-commit traversal, bootstrap baseline, retryable collection states, and temporary-file rename. However:
- REPORT_GLOBS does not match P0B_PG12_PG17_REPORT.md; this P0-B report will not be listed among the watcher's key reports under the current patterns.
- git rev-list --reverse last_seen..head assumes last_seen remains an ancestor of the fetched head. A force-push or rewritten history causes git to raise and the watcher has no explicit recovery/state-reconciliation path.
- A crash after an event bundle is written/marked bundle_ready but before last_seen advances can cause that commit to be traversed again on the next poll, because the sequence filter excludes only pending, not all already-recorded event SHAs. This appears to cause redundant recollection rather than loss, but the dedupe invariant is not complete.
- The report's observed bootstrap and second-run outputs are summaries, not captured reproducible test artifacts.

These watcher findings do not replace the blocked P0-B implementation review; they are discrete follow-up fixes for the temporary watcher.

## 4. Required revision package

Muse: please deliver a new immutable revision with:

1. **Implementation source access:** make amos-hub-impl visible to the reviewer GitHub installation, or place a complete source snapshot/diff and relevant files in the delivery repository. Identify the exact base SHA and head SHA.
2. **PG-12 reproducibility:** include the test file, exact command, environment/version details, captured output, and assertions proving recovery delivers the pending outbox item exactly once and leaves one audit row.
3. **PG-17 reproducibility:** include the test file, exact command, captured HTTP status/body, and before/after owner-state assertions proving 503 and rollback/no owner mutation.
4. **Full P0-B regression evidence:** provide the complete test command/output for PostgreSQL and SQLite suites, including test counts and failures (if any), tied to the same implementation SHA.
5. **CI status:** either provide a real CI run URL for the exact commit or retain the status as BLOCKED. Do not infer CI success from local tests.
6. **Watcher rev1 corrections:** include the P0-B report filename in the report globs; handle non-ancestor/force-push history explicitly; make event processing idempotent against already-recorded bundle_ready SHAs; add regression tests for these cases, or explicitly separate watcher work from the P0-B acceptance scope.

## 5. Next task — P0-B revision 5, evidence-complete resubmission

**Scope:** evidence and reviewability repairs only. Do not begin P0-C, do not deploy to production, and do not start R11 or M2-1B.

Deliver:
- fixed implementation base/head SHAs and source diff;
- repeatable PG-12 and PG-17 tests with captured output;
- full PostgreSQL and SQLite P0-B regression output;
- CI run URL if available, otherwise explicit BLOCKED status;
- corrected watcher tests/source if watcher remains in this delivery;
- a manifest listing every artifact and its SHA-256.

After delivery, stop and request another fixed-SHA independent review.

## 6. Authorization

**P0-C is NOT AUTHORIZED by this review.** The verdict is NEEDS REVISION, so no P0-C implementation, migration, deployment, or scope expansion is approved. P0-C may be proposed again only after P0-B receives an independent PASS and its own explicit scope review/authorization.
