# Zero-Cost P2 Review — 2026-12-11

- Reviewed delivery commit: `949734e58372b37e1011220d89ede0def9efacb8`
- Reviewed report: `parallel/ZERO_COST_P2_REPORT.md`
- Review basis: fixed delivery commit above; repository artifacts and source inspected.
- Overall verdict: **PASS — P2 deployment and one supervised real UI round-trip demonstrated, within the evidence scope below.**
- Formal E2E acceptance: **NOT ACCEPTED**.

## 1. What passes

### P2 deployment evidence — PASS (reported deployment; remote host not independently accessed)

The report records deployment under `/opt/chatgpt-runner/` and provides repository/deployed SHA-256 pairs for `runner_state.py`, `send_pointer.py`, `runner_p2.py`, `drill_restart.py`, and `probe.py`. The deployment drill log records a live `logged_in` probe and an `idle/online` heartbeat. These are coherent deployment artifacts, but this review did not independently open an SSH session or recompute hashes on the remote host.

### Process and Chrome restart drills — PASS (delivered evidence)

- Process-death recovery reports 5/5 checks passing: safe takeover of an unsubmitted claim with fencing increment, fail-closed handling of `submission_started` as `SUBMISSION_UNKNOWN`, refusal to reclaim a completed task, and serial-lock release after process death.
- The resident Chrome restart log records a changed MainPID and a subsequent `logged_in` probe with an `idle` heartbeat and no reported re-login.

These establish the specific process/Chrome restart scenarios recorded. They do not establish network-loss recovery or login-expiry recovery.

### One supervised real ChatGPT UI round-trip — PASS (single run only)

The fixed-run evidence records task `zero-cost-p2-drill-20261211`, delivery SHA `274bf266454cbd334dba7fad90531524a78167b5`, review round 1, and run `run-p2-20261211-001`. The runner log records persisted transitions:

`claimed_not_submitted → submission_started → submitted → replied → done`

The `submitted`, `replied`, and `done` ledger writes are reported true. The captured reply contains the prior review receipt commit `5a35c42f441a9cdce3fbc9598e247732856d5c76`. The receipt was subsequently read back and its task identity and `verdict: PASS` checked. This is evidence of one real, supervised UI send/response/writeback round, not a claim of unattended operation.

### Replay protection — PASS (same-key replay evidence)

The immediate replay log records `skipped_no_claim`, an empty phase list, unchanged ledger state `done`, and the original run ID. This supports the claim that this same pointer was not submitted a second time in the recorded replay.

### Local regression evidence — PASS (delivery-provided result)

The committed test log reports **143 passed, 52 subtests passed, EXIT=0**. The P2 identity-hardening tests address the Rev4 malformed/unhashable identity gap. This review inspected the report, source, and committed logs; it did **not** independently execute the test suite or independently verify the remote deployment.

## 2. Why formal E2E is NOT ACCEPTED

The taskbook's E2E completion definition requires all of the following: automatic discovery of a fixed-SHA pointer by the resident watcher; single submission under dedup/recovery constraints; actual receipt by the logged-in ChatGPT UI; visible response captured and committed to the delivery repository; **automatic Muse readback and validation**; restart/**short network interruption** recovery; and zero-cost/no-credential evidence.

The current P2 package demonstrates a strong subset, but leaves these acceptance items unproven:

1. **Automatic pointer discovery is not evidenced.** The report shows execution via `runner_p2.py`, but does not include a watcher poll/discovery trace proving that the resident watcher independently found the newly committed pointer and launched the run. A manually invoked runner with pointer arguments is not equivalent to that step.
2. **Muse readback is shown, but not automatic consumption.** The receipt was read back and checked, but there is no evidence of an autonomous Muse poller validating the committed result and marking the pointer consumed/committed as required by the taskbook.
3. **Network interruption recovery is missing.** Process SIGKILL recovery and Chrome service restart are useful, but there is no short network-loss/reconnect drill with proof that the task is neither lost nor double-submitted.
4. **The run is explicitly supervised and singular.** The report itself says long-run unattended operation, network-loss mid-send, and login-expiry recovery remain unevidenced.

Accordingly, the real UI round-trip is accepted as a **single-run integration demonstration**, but the complete repository → resident watcher → ChatGPT UI → committed result → automatic Muse confirmation E2E contract is not yet met.

## 3. Non-blocking implementation hardening

In `watcher/runner_p2.py`, the `on_submitted()` callback records the boolean returned by `ledger.mark_submitted()` but does not stop or raise if it is false. The observed run reports a successful ledger write, so this does not invalidate that run. For stronger failure propagation, a failed milestone write should abort progression before the runner can report a later successful phase. Add a focused test for this failure path.

## 4. Boundaries

- No conclusion of long-running unattended reliability or production readiness.
- No approval or evidence of Cue secret injection/provider connection.
- No approval or evidence of production Hub/VPS wiring or production traffic.
- The report states no paid API, plan, hosting, or new service was added; this is accepted as the submitted zero-cost declaration, not an independent billing audit.
- CI workflow permission blocker remains unchanged as reported.

## 5. Final verdict

**PASS — P2 deployment artifacts, the reported 5/5 process-death drill, Chrome restart recovery, one supervised real ChatGPT UI round-trip through a committed receipt readback, replay skip, and the delivered 143-test result are accepted within their stated evidence scopes.**

**E2E: NOT ACCEPTED.** Close the remaining automatic watcher-discovery, automatic Muse readback/consumption, and short network-loss recovery evidence before requesting formal E2E acceptance.

This review does not authorize Cue injection, production wiring, production traffic, or paid services.
