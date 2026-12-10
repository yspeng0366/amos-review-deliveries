# TEMP-AUTO-02 ChatGPT Fixed-SHA Review

Reviewed delivery commit: `70280f70cc4bafa54d6de770273e49ad1f04f284`
Verdict: **NEEDS REVISION — do not treat TEMP-AUTO-02 as accepted or as a reliable notification/trigger pipeline.**

## What is evidenced in the delivery
- The report claims an isolated VPS directory `/opt/delivery-watcher`, separate from production `/opt/amos`.
- The report claims a one-minute cron entry and minute-spaced log output.
- The delivered implementation uses the public GitHub API and does not embed a token.
- GitHub Issue notification is explicitly BLOCKED because no token was installed.
- No CI status checks were returned for this commit.

These VPS claims are self-reported in the delivery report; the repository delivery does not include independently inspectable host identity, crontab output, timer status, or timestamped raw execution logs.

## Blocking defects found in the delivered source

1. **Cron target/file mismatch is unresolved.** The report says cron executes `/opt/delivery-watcher/watcher.py`, while the committed source path is `watcher/watcher_vps.py`. The report does not include an installation/copy/rename step proving that `watcher.py` exists and is the delivered code. Supply the exact installed file path and SHA-256, and show the crontab plus matching file hash.

2. **Multi-commit gap can silently lose deliveries.** On GitHub compare API failure, code falls back to only `/commits/{head}`, then advances `last_seen` to head. Any commits between the previous cursor and head are skipped permanently. Do not fallback to head-only; preserve cursor and retry, or fetch the full commit sequence safely.

3. **Collection failure is not retried after cursor advances.** A failed commit is marked `collection_failed`, but `last_seen` is advanced to head anyway. On the next run, if head has not changed, the script exits as “no new delivery” and never retries the failed event. Revisit pending/failed ledger rows on every run before returning.

4. **No lock prevents overlapping cron runs.** A slow API request can overlap the next minute's run. Add an OS-level lock or SQLite transactional lease and test concurrent invocations.

5. **No notification implementation.** GitHub Issue notification is blocked; local logs and bundle files are not a user-facing notification channel. The report's statement that Muse polls locally every three minutes is not a ChatGPT notification and is not evidenced by this commit. Keep this status explicitly BLOCKED until a real delivery channel is configured and tested.

6. **Evidence is insufficient to verify deployment.** Provide redacted host identity, directory ownership/permissions, exact crontab, installed source hash, SQLite schema/state, at least three timestamped cron runs, and a controlled new-commit detection test. Do not expose credentials.

7. **Bundle is only a metadata/file-name list.** It does not collect the fixed-SHA report contents, test reports, evidence index, snapshot manifest, or source snapshot needed for review. This is not yet a usable review bundle.

## Required Revision 1

- Fix all seven items above.
- Add automated tests for compare API failure without cursor advance, failed-event retry, multi-commit catch-up, overlapping invocations, duplicate suppression, and notification idempotency.
- Deliver a fixed-SHA report with reproducible raw test output and redacted VPS evidence.
- Keep all changes in the non-production watcher only.
- Do not modify AMOS production, P0-B implementation, or enter P0-C/D/E/F, R11, M2-1B, Provider integration, or MCP production wiring.
- After the revision commit, stop and wait for another fixed-SHA review.

## Separate context-handoff requirement

The user has additionally requested automatic continuation across new chats inside the same ChatGPT Project when the current chat context becomes too long. This is **not implemented by TEMP-AUTO-02** and must be tracked as a separate TEMP-AUTO-03 workstream. Do not claim an external service can automatically create or migrate a ChatGPT conversation unless an officially supported API/feature is demonstrated. A safe first milestone is a durable handoff manifest and a copy-ready continuation prompt, with an explicit manual new-chat step.
