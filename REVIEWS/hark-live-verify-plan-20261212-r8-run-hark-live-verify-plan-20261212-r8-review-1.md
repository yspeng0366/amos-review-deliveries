task_id: hark-live-verify-plan-20261212
delivery_sha: f39362e939e3f5a621a8ceca36b59d5cea96e233
review_round: 8
run_id: run-hark-live-verify-plan-20261212-r8-review-1
verdict: REVISE
next_action: 在Rev8运行器中恢复Rev7轮询/时序负例并记录精确runner命令及完整运行输出；明确样例PNG仅为合成测试夹具，修订后重审。通道绑定保持unverified。

# Hark live verify plan Rev8 review

## Review basis
Reviewed immutable delivery commit `f39362e939e3f5a621a8ceca36b59d5cea96e233` in `yspeng0366/amos-review-deliveries`. Fetched the Rev8 plan, manifest, hashcheck, dispatch input/gate log and script snapshot, validator, test runner, validation log, schema, sample JSON, all three sample PNG files, and the existing browser-task record. The pending inbox pointer at the same delivery SHA identifies task `hark-live-verify-plan-20261212`, review round 8.

## Verdict
**REVISE — Stage A NOT AUTHORIZED.**

Rev8 closes the two principal implementation defects from R7 at static-inspection level:

- The validator resolves screenshot paths beneath the supplied artifact root, rejects paths escaping that root, requires regular files, computes SHA-256 over each file's bytes, and compares each digest with the record.
- The schema now sets `additionalProperties: false` on baseline, identity_check, poll_timeline items, and screenshot items, in addition to the root object.
- The runner deterministically builds a positive record and twelve negative records, invokes the validator as a subprocess, and aggregates expected exit codes.
- The plan preserves the unverified channel-binding state and the explicit authorization split: plan review is not Stage A permission; Stage B remains separately authorized.

However, the submitted test suite has a regression in coverage of previously accepted cross-field rules, and the execution record does not provide the exact runner invocation.

### R8-1 — Restore regression tests for the R6/R7 observation and chronology contract
The Rev8 runner includes reply-text mismatch, over-180-second reply, and missing reply_seen cases, but it drops several negative cases present in the Rev7 validation record. In particular, it does not test:
- poll interval outside (0,15] seconds;
- any poll event after reply_at;
- reply_seen timestamp not equal to reply_at;
- baseline/identity check occurring after submission;
- succeeded while submit_state is unknown;
- duplicate/missing screenshot roles or baseline metadata mismatch.

The validator source still contains checks for several of these rules, but source inspection is not a substitute for regression tests. Restore these cases to the deterministic runner and retain the new screenshot/schema negatives. Include at least one case with an earlier reply_seen event followed by a later reply_seen at reply_at only if that is intended to be accepted; otherwise define the exact contract. Ensure every test is isolated and reports its expected/actual exit code.

### R8-2 — Record the exact test-runner command and complete invocation context
The validation log records Python/jsonschema versions, a validator command template with `<record.json>`, per-case outputs, aggregate 13/13, and `runner_exit=0`. It does not record the exact command that launched the test runner itself (for example, `python3 evidence/hark_stageA_evidence_test_runner.py`), the working-directory/repository-root context, or the runner process's captured stdout/stderr and exit code as a command transcript. Add these so another reviewer can reproduce the precise aggregate run without inferring the invocation. This review did not execute the runner independently.

### R8-3 — Label sample PNGs as synthetic validator fixtures, not browser screenshots
The three committed PNG artifacts are tiny synthetic fixture files used to exercise existence/path/hash checking. They demonstrate byte-level digest verification, but they do not constitute captured Hark UI screenshots or evidence of a browser task. Keep them explicitly labelled as synthetic test fixtures in the plan and sample evidence documentation. A real Stage A package must contain actual screenshots or clearly identified platform-supported substitute evidence; it must not reuse these fixture PNGs as execution evidence.

## Accepted in this round
- R7-1 implementation: path containment, regular-file existence, and actual SHA-256 checks are present in the validator for every screenshot entry.
- R7-2 implementation: all relevant nested schema objects are closed against additional properties.
- R7-3 foundation: deterministic runner source and twelve negative cases are provided, with per-case expected/actual exit reporting.
- Gate evidence is scoped to `kind=review` and `scope=plan-review`; it explicitly does not authorize real login, marker dispatch, or production operations.
- The plan continues to keep channel/device binding **unverified** pending a real, cross-linked Stage A evidence package and separate review.

## Scope and limitations
This was a static review of files fetched at the exact delivery SHA. The submitted manifest/hashcheck and validation transcript were inspected but not independently rerun. The test runner was not executed in this review environment. The browser-task record remains a textual transcription of platform receipt highlights, not a raw platform-exported receipt or independently verifiable task object. The sample PNGs are test fixtures only.

No Hark login, browser action, marker submission, Cue injection, production wiring, or production operation was performed or authorized. A future plan-review PASS would accept only the plan artifact. Stage A still requires the user's explicit contemporaneous go-ahead; Stage B requires separate authorization and review.
