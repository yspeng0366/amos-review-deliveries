# Lane D Cue Preparation — Revision 1 Independent Review

- Review date: 2026-12-11
- Fixed delivery commit: `2de13325e87daab7e5d565a520832ef0a377a199`
- Reviewed: `parallel/lane-d-cue.md` Revision 1, both VPS scripts, adapter snapshot, tests, manifest and captured test output.
- Verdict: **REVISE**

## What is now independently reviewable

The prior evidence-packaging blocker is closed for source availability:
- Full `lane-d/amos-cue-inject.sh` (170 lines) and `lane-d/amos-cue-verify.py` (530 lines) are present at the fixed SHA.
- The SHA256 manifest is present.
- Adapter implementation and tests are included in the delivery snapshot.
- Captured adapter test output reports Python 3.12.3 / pytest 9.2.0 / 50 passed in 9.80s.
- The delivery explicitly states no key injection, no real Manus call, and no production change.

This is materially better than the prior 18-line report-only package. The 50 tests are mock-transport adapter tests; they do not execute either VPS script.

## Blocking findings

### D-REV1-1 — Registry advertises `submit.verified=true` before end-to-end verification

In `amos-cue-verify.py:set_registry()`, the capability object named `submit` is assigned the caller-supplied `verified` value. The initial provisional transition calls:

```python
set_registry(token, True, "configured",
    "PROVISIONAL: binding proof passed, real dispatch verification in progress ...")
```

Thus, before any real AMOS → Manus → Cue task has been dispatched or its result/DB evidence checked, the registry reports `submit.verified=true`. The prose note says PROVISIONAL, but the machine-readable capability flag is already true. Any scheduler/consumer that gates dispatch on this flag can mistake the adapter for formally verified. This defeats the stated distinction between provisional and healthy/formally verified.

**Required:** keep `submit.verified=false` during provisional/configured state; only set it true in the final transition after successful task result marker and exact DB evidence. Add a regression test asserting the intermediate registry representation cannot be interpreted as verified.

### D-REV1-2 — No behavioral tests for the two privileged VPS scripts

The supplied 50-pass suite targets `ManusCueAdapter` and generic adapters through fake HTTP transport. It does not invoke or exercise:
- secret input and process/argv/environment/log leakage;
- symlink and file ownership/mode rejection, including race-sensitive paths;
- atomic replacement interruption before/after replace and directory fsync;
- backup collision/restore behavior;
- compose failure and health-timeout rollback;
- verifier state persistence/restart at each phase;
- ambiguous POST recovery and the no-rePOST invariant;
- registry revert failure and preservation of provisional state.

`bash -n` and `py_compile` establish syntax only. These scripts run as root on the VPS and are the security-critical portion of this lane. Source inclusion makes them auditable, but does not establish their runtime safety.

**Required:** add isolated tests using temporary directories and stubbed `docker`, `curl`, and HTTP/API boundaries. Include fault injection around each state transition and file replacement. Do not run these tests against production.

### D-REV1-3 — Provisional transition is split across independent registry requests

`set_registry()` performs capability PUT, status POST, then readback as separate API calls. A failure between the first two leaves a partially transitioned registry. This is especially hazardous while the capability flag is currently set true in the provisional step (D-REV1-1).

**Required:** fix D-REV1-1 first, then either provide a single atomic Hub operation or explicitly make the intermediate state safe and recoverable, with tests for failure after each request.

## Non-blocking observations

- The adapter correctly documents that the 50 tests use mock HTTP and that no real Manus request has been made. This is honest evidence, not live acceptance.
- Adapter tests explicitly demonstrate that the adapter does not provide server-side idempotency; duplicate `submit()` calls result in duplicate `task.sendMessage` calls. The verifier's marker recovery therefore remains best-effort reconciliation, not exactly-once delivery. Keep this limitation visible.
- The inject script uses hidden terminal input and passes the key to its Python writer over stdin rather than argv or environment. It uses a same-filesystem temporary file, mode 0600, fsync and atomic replace. These are positive design choices, but need the missing behavioral/fault-injection coverage.
- The script header says R3 while the ledger uses R10.3 Fix3. The fixed content/hash is the controlling identity, but the label should be normalized to avoid operational confusion.
- CI evidence is not included in this Lane D package; no CI PASS is claimed here.

## Scope and disposition

**REVISE** applies to the independent review of the privileged injection/verification scripts and their provisional registry semantics. The source-delivery deficiency from the previous review is closed.

No key has been injected, no live Manus request has been made, and no production state has been changed. Cue remains **unverified**; L1 remains FAILED and L2–L5 remain UNVERIFIED. This review does not authorize key injection, real Cue dispatch, production modification, or deployment.

## Required next revision

1. Correct provisional `submit.verified` to false and only promote it after all final evidence passes.
2. Add isolated behavioral/fault-injection tests for both VPS scripts and registry partial-transition recovery.
3. Re-run the adapter suite and publish raw outputs, test sources, and updated manifest hashes at a new fixed delivery SHA.
4. Resubmit for independent review; do not inject the key before a PASS and separate user authorization.
