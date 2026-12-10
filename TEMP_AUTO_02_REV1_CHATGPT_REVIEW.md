# TEMP-AUTO-02 Revision 1 — ChatGPT Fixed-SHA Review

Reviewed delivery SHA: `5b741f9dd2799bbc49c3c5bc59bf6fac2c1cfb49`
Verdict: **NEEDS REVISION** (substantial progress; not accepted yet).

## Improvements confirmed in source
- The compare-API failure path now preserves the cursor instead of falling back to only the head commit.
- Pending/failed collection rows are retried on subsequent invocations.
- `flock(LOCK_EX | LOCK_NB)` prevents overlapping watcher instances on the same host/filesystem.
- The report now states the installed path/hash and explicitly keeps GitHub Issue notification BLOCKED.
- The collector attempts to embed report contents at the fixed delivery SHA.

## Remaining blockers

1. **Report selection scans the entire commit tree, not the commit's changed files.** `collect()` builds `reports` from every matching filename in the recursive tree. This can attach stale reports from earlier deliveries and falsely make them appear to belong to the current SHA. Restrict candidates to paths changed by this commit (or use an explicit per-delivery manifest), and record each report's blob SHA.

2. **The review bundle remains incomplete and lossy.** It copies at most 10 matching files and truncates each to 4,000 characters. It does not collect the complete delivery report, test output, evidence index, snapshot manifest, source snapshot, or checksums as required for a meaningful fixed-SHA review. Add an explicit manifest and collect all required artifacts without silent truncation; if size limits require splitting, split deterministically and record byte counts and hashes.

3. **No automated test suite or reproducible test output is included.** The delivery contains no watcher tests for compare failure/cursor preservation, multi-commit catch-up, failed-event retry, lock contention, duplicate suppression, or bundle integrity. Add deterministic tests with mocked GitHub API responses and include raw test output.

4. **VPS deployment evidence is summarized, not attached.** The report gives a host label, cron line, directory mode, and a prior log reference, but the fixed-SHA delivery does not contain redacted command output proving the installed file hash matches the repository source, the active crontab, repeated timestamped executions, or a controlled new-commit detection. Attach redacted, timestamped evidence files and clearly distinguish observed output from narrative claims.

5. **No end-to-end notification exists.** This is honestly marked BLOCKED and is not a regression, but it means TEMP-AUTO-02 still does not notify the user or wake ChatGPT. Do not call the overall automation loop complete until a real notification channel is installed and tested. Do not put tokens in Git; use a secret store or protected environment configuration.

## Required Revision 2
- Address blockers 1–4.
- Preserve the explicit notification BLOCKED status until tested.
- Keep all changes in the non-production watcher scope; do not modify AMOS production, enter P0-C/D/E/F, R11, M2-1B, Provider integration, or production MCP wiring.
- Deliver a new fixed SHA, exact source/test/evidence manifest, reproducible test output, and then pause for review.

## TEMP-AUTO-03
The context-handoff workstream remains separate. This delivery does not implement durable Project handoff or automatic creation of a new ChatGPT Project conversation. Do not imply otherwise.
