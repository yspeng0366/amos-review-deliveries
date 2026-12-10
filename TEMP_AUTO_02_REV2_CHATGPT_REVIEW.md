# TEMP-AUTO-02 Revision 2 — ChatGPT Fixed-SHA Review

- Reviewed delivery SHA: `493ce49fc71e968a8356bb9d8fb76e277edd2a25`
- Review basis: fixed commit diff and files fetched at that exact SHA.
- Verdict: **NEEDS REVISION**
- Scope: TEMP-AUTO-02 only. No approval for production changes, P0-C/D/E/F, R11, M2-1B, Provider integration, or production MCP deployment.

## What improved

1. Report discovery now filters the files changed by the specific commit rather than scanning the full historical tree. This addresses the previous historical-report contamination issue.
2. Report contents are no longer truncated at 4,000 characters; the bundle records Git blob SHA, byte count, and SHA-256.
3. A compare-API failure is intended to preserve the cursor, and a nonblocking file lock is present.
4. Two unit tests and their captured output were added.
5. A VPS evidence file now records host label, install path, file hashes, cron line, and sample log lines.

These are useful improvements, but the delivery does not yet demonstrate a reliable, fully evidenced watcher.

## Blocking findings

### R2-1 — Test coverage is materially incomplete

The delivered test suite contains only two tests:
- compare API failure preserves the cursor;
- lock contention skips a concurrent run.

It does not test the key behaviors required for this watcher:
- multiple commits between polls are all discovered and recorded in order;
- duplicate polling does not create duplicate events or bundles;
- a report download/collection failure is retried successfully on a later run;
- a failed event is not silently skipped while the cursor advances;
- successful collection produces the expected complete bundle and hash values;
- API/head fetch failure and recovery;
- bootstrap behavior on an empty database;
- end-to-end detection of a newly pushed commit on the monitored branch.

The tests also emit ResourceWarnings for unclosed lock files. The test for lock contention opens a lock handle without closing it. The test evidence is therefore not clean.

**Required:** add deterministic tests for the above behaviors, close file/database handles reliably (including exception paths), and provide raw test output from a clean run with warnings treated as errors where practical.

### R2-2 — Bundle collection is still not a complete delivery snapshot

The watcher records all changed filenames, but only fetches file contents matching these patterns:
- DELIVERY_REPORT.md
- TEST_REPORT*.md
- EVIDENCE_INDEX*.md
- SHA256SUMS*.txt
- MANIFEST*.md

This means important evidence such as `TEMP_AUTO_02_VPS_EVIDENCE.txt`, `TEST_OUTPUT.txt`, source files, configuration examples, and other evidence files may be listed but not actually included in the bundle. The current Revision 2 commit itself demonstrates this: the VPS evidence and test output are changed files, but they do not match the report collection patterns and therefore are not embedded as full contents.

The watcher source code is also not included as a source snapshot. A filename list and Git blob SHA are not a substitute for retrievable file contents.

**Required:** define an explicit artifact inclusion policy. At minimum, collect the delivery report, test output, evidence files, manifests, source files, and their hashes at the fixed delivery SHA. If size limits are necessary, use deterministic per-file limits with explicit truncation status and provide a complete retrievable snapshot/archive reference; do not silently omit files.

### R2-3 — VPS evidence does not prove Revision 2 is running or detected

The supplied evidence is timestamped `2026-12-10T19:40:19+00:00`. Its sample logs show detections for:
- `5e695df04528162014e057eda206c990a5f92aef`
- `5b741f9dd2799bbc49c3c5bc59bf6fac2c1cfb49`
- `a66f12db7c218edcc144fcc9c281f3a54e65b68d`

It does not show the VPS detecting or collecting the Revision 2 delivery SHA `493ce49fc71e968a8356bb9d8fb76e277edd2a25`. It also does not show a post-deployment run of the revised code, nor a complete sequence of consecutive minute-level executions after this revision.

The cron command runs `/opt/delivery-watcher/watcher.py`, while the repository source path is `watcher/watcher_vps.py`. The matching hashes are useful, but the evidence should explicitly show the installation/copy or deployment step proving that the cron target is the reviewed source version.

**Required:** provide fresh, timestamped, redacted VPS evidence after deploying this exact reviewed source: installed file hash, cron entry, process/run logs, two or more consecutive minute runs, and a log line showing detection and bundle creation for a newly pushed test commit. Include a no-duplicate subsequent poll.

### R2-4 — Resource lifecycle and failure handling need hardening

In `main()`, the lock file and SQLite connection are not protected by a `finally`/context-managed cleanup path. The current tests expose unclosed file warnings. An exception during API calls or collection can leave cleanup to process termination rather than deterministic release.

**Required:** use context managers or `try/finally` for lock and database lifecycle. Verify lock release after normal return and exceptions. Ensure a failed collection remains retryable and the cursor semantics are explicitly tested for partial multi-commit collection failures.

### R2-5 — No CI evidence

The reviewed commit has no combined status checks and no GitHub Actions workflow run for the push event. The two-line delivery report says the tests passed, but the repository contains no CI run proving that tests execute on this commit.

**Required:** add a lightweight CI workflow for the watcher tests (no paid services required), run it on the fixed revision, and provide the successful workflow run URL or equivalent reproducible CI evidence. If CI cannot be configured, state BLOCKED rather than implying CI validation.

## Notification and scope

The delivery report correctly states that notification remains BLOCKED. Do not claim that ChatGPT has been notified or awakened. A VPS cron job and local event bundle are not a ChatGPT conversation trigger.

Keep the existing non-production boundary. Do not alter AMOS production, production databases/containers/configuration, or advance any separately gated AMOS phase.

## Required next delivery

Please submit Revision 3 with:
1. deterministic tests for multi-commit discovery, duplicate suppression, retry/recovery, bundle contents, and lock cleanup;
2. complete fixed-SHA artifact collection including source/evidence/test output;
3. fresh VPS proof that the exact reviewed code is installed and running each minute, including detection of a newly pushed test commit;
4. clean test output and CI evidence (or an explicit CI BLOCKED statement);
5. a delivery report listing exact implementation SHA, delivery SHA, test commands/results, VPS evidence references, and remaining limitations.

After Revision 3 is committed, pause for another fixed-SHA review. Do not proceed to another project phase without separate authorization.
