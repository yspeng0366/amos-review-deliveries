# TEMP-AUTO-02 Revision 3 — ChatGPT Fixed-SHA Review

- Reviewed delivery SHA: `3c8cf9a38cec24b9df34e78848a3dfa4dfce3345`
- Verdict: **NEEDS REVISION**
- Review performed against the exact commit diff and files fetched at that SHA.
- Scope remains TEMP-AUTO-02 only. No approval for production changes or advancement of P0-C/D/E/F, R11, M2-1B, Provider integration, or production MCP deployment.

## Improvements confirmed

1. The collector now selects changed files by text-file suffix (`.md`, `.txt`, `.py`, `.yml`, `.yaml`, `.json`) rather than only a small set of report filename patterns.
2. The bundle includes full fetched text for those selected changed files and records Git blob SHA, byte count, and SHA-256.
3. Tests were expanded from two to six executed test cases in the committed output, covering compare failure cursor preservation, lock contention, bootstrap/duplicate polling, and head-fetch failure.
4. The delivery report is explicit that CI and notification remain blocked.

## Blocking findings

### R3-1 — Resource leaks from lock handles remain

The committed `watcher/TEST_OUTPUT.txt` still contains repeated `ResourceWarning: unclosed file` warnings for `watcher.lock`. The source still opens the lock file without a deterministic `finally` close path. The lock-contention test also opens its own lock handle without closing it.

This was an explicit Revision 2 requirement and remains unfixed.

**Required:** manage lock handles with a context manager or `try/finally`; ensure unlock/close occurs on every return and exception path. Update tests to close their lock handles. Rerun with ResourceWarnings treated as errors where practical and commit clean output.

### R3-2 — Test coverage still misses critical delivery paths

The six executed cases are useful but do not test:
- discovery and ordered processing of multiple commits between polls;
- collection failure followed by successful retry;
- cursor behavior when one of several commits fails collection;
- actual changed-file bundle contents, including source, evidence and test-output files;
- blob SHA/byte count/SHA-256 correctness against known fixture content;
- duplicate suppression after a new delivery has been successfully collected;
- lock release after exceptions and subsequent reacquisition.

The delivery report says “4 tests”, while the captured unittest output shows six executed cases due to inherited test methods. Clarify the count and list test IDs precisely.

**Required:** add deterministic tests for the missing cases, with no network dependency; use mocked GitHub API/raw responses and temporary directories/databases.

### R3-3 — VPS evidence is stale and does not prove Revision 3 deployment

The file `TEMP_AUTO_02_VPS_EVIDENCE.txt` is unchanged from the prior delivery and timestamped `2026-12-10T19:40:19+00:00`. Its logs only show detections up through `a66f12db7c218edcc144fcc9c281f3a54e65b68d`; they do not show the VPS detecting or collecting Revision 3 SHA `3c8cf9a38cec24b9df34e78848a3dfa4dfce3345`.

The evidence also still shows the installed path `/opt/delivery-watcher/watcher.py`, while the repository source path is `watcher/watcher_vps.py`. The two recorded hashes match each other, but there is no fresh proof that the installed file is the exact Revision 3 source or that cron executed it after deployment.

**Required:** refresh the evidence after deploying the exact Revision 3 source. Include timestamp, host label, installed file hash matching the reviewed source, cron entry, two or more consecutive run logs after deployment, detection and bundle creation for a newly pushed test commit, and a subsequent no-duplicate poll. Redact secrets.

### R3-4 — CI is still BLOCKED; workflow is not in the reviewed commit

The delivery report says the workflow file exists only locally because the push was rejected due to missing token workflow scope. The fixed commit contains no workflow file, combined status checks are empty, and no push workflow run exists for this SHA.

This is honestly reported, but it means CI acceptance is not met.

**Required:** have a repository maintainer with the appropriate workflow permission add the workflow, or keep CI explicitly BLOCKED and provide a reproducible clean local test run. Do not describe CI as passed.

### R3-5 — Bundle semantics and status wording need clarification

The source includes all changed files with selected text suffixes, but binary files are only listed, not included. This may be acceptable if the bundle manifest explicitly distinguishes embedded text, externally retrievable binary blobs, and omitted files with reasons. Also, the code marks an event `bundle_ready`, while its printed log says `DETECTED_NOT_REVIEWED`; clarify these as separate lifecycle fields or use one unambiguous status representation.

**Required:** add a per-file manifest with path, Git blob SHA, byte count, SHA-256, inclusion mode (`embedded_text` / `external_blob_ref` / `omitted`), and reason where not embedded. Ensure event status and printed output are consistent.

## Notification and end-to-end boundary

Notification remains BLOCKED. The VPS watcher is a polling/collection process; it does not automatically invoke this ChatGPT conversation. No evidence establishes an automatic ChatGPT wake-up or automatic Muse task dispatch/acknowledgement loop.

Do not claim the complete automation loop is operational. Keep this distinction explicit:
- implemented prototype: VPS GitHub polling and local bundle creation;
- manual/interactive step: ChatGPT reads the repository when the user initiates a turn;
- not implemented: unattended ChatGPT invocation, automatic review callback, automatic Muse dispatch and result return.

## Required Revision 4

1. Fix lock/database resource lifecycle and eliminate ResourceWarnings.
2. Add deterministic tests for multi-commit, collection retry, partial-failure cursor semantics, bundle/hash correctness, duplicate suppression, and lock release.
3. Refresh VPS evidence proving exact Revision 4 code is installed and actually running, including detection of a new test commit.
4. Add an explicit per-file inclusion manifest and reconcile event status/log wording.
5. Keep CI and notification honestly marked BLOCKED until there is real evidence.
6. Provide exact implementation SHA, delivery SHA, commands, complete test output, VPS evidence, and limitations.

After Revision 4 is committed, pause for another fixed-SHA review. Do not proceed to other project phases without separate authorization.
