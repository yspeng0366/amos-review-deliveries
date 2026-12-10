# TEMP-AUTO-02 — VPS Minute Watcher and Delivery Notification

## Objective

Move the existing temporary GitHub delivery watcher from Muse's local machine to an explicitly non-production runtime on the authorized VPS, run it at approximately 60-second intervals, and provide a verifiable notification when a new delivery bundle is ready.

This is a temporary bridge only. It does NOT create an automatic ChatGPT wake-up or review channel.

## Fixed baseline

- Watcher revision 1: `2d9ba1d6694075bccc3643ea912703fea49345b6`
- Parent: `d1c11c34cc1d4776941c69a5e8dac96f14f3f4e0`
- Repository: `yspeng0366/amos-review-deliveries`
- Watch ref: `refs/heads/master`

## Strict scope

1. Inspect the VPS and identify whether a genuinely isolated non-production runtime is available.
2. If and only if an isolated non-production runtime is available, deploy the watcher there and schedule it at 60-second intervals using cron or a systemd timer.
3. If the only available location is the production AMOS runtime and isolation cannot be demonstrated, STOP before changing anything and report the blocker. Do not deploy into production.
4. Keep watcher state, event bundles, logs, and credentials outside the Git repository. Never commit tokens, secrets, or private configuration.
5. Preserve the existing SQLite last-seen cursor, multi-commit traversal, retryable collection states, atomic bundle publication, and idempotency.
6. On each newly ready bundle, send a verifiable notification to a user-visible channel already available on the VPS. Preferred low-cost option: create a GitHub Issue in this delivery repository with the delivery SHA, bundle location, and review status. Use a narrowly scoped token stored only in the runtime secret store/environment. Do not claim ChatGPT has been notified.
7. Do not add paid model APIs, invoke an LLM, auto-review, auto-approve, or auto-merge.

## Required tests and evidence

- Show the actual host/runtime identity and prove the watcher directory/state are isolated from production application paths.
- Provide the exact timer/cron configuration, enabled status, and recent execution logs with timestamps.
- Demonstrate two or more consecutive minute-spaced runs.
- Demonstrate detection of a newly pushed commit, multi-commit catch-up, duplicate suppression, fetch failure recovery, and bundle collection retry.
- Demonstrate notification creation and duplicate-notification suppression.
- Include redacted configuration, commands, test output, and rollback instructions. Do not expose credentials.
- Confirm no production containers, databases, configs, snapshots, or services were changed.

## Handoff semantics

The notification is a human-facing alert/inbox only. It does not wake this ChatGPT conversation. The user can then ask ChatGPT to read the fixed SHA and perform the review through the existing GitHub connection.

## Delivery

Commit:
- deployment/runbook and timer configuration (secrets excluded)
- test scripts and raw redacted evidence
- fixed-SHA delivery report
- rollback procedure

After delivery, STOP and wait for ChatGPT's fixed-SHA review. Do not proceed to P0-C/D/E/F, R11, M2-1B, Provider integration, MCP production wiring, or any production deployment.
