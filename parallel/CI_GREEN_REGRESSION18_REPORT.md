# Full-regression 18 failed fix — CI GREEN

- Impl SHAs: 18c442d (main fix) + 579d57e (coordinator reason) on amos-hub-impl master
- CI run 48718625149: **success, 437 passed / 1 skipped** (214s)
  https://github.com/yspeng0366/amos-hub-impl/actions/runs/48718625149
- Prior run 48718032647: 2 failed / 435 passed (coordinator reason), then fixed.

## Verified-semantics cluster (12)
Root: Lane D invariant `submit.verified=true requires status=healthy`
(leaving healthy clears verified) vs old helpers registering verified
then `set_status(configured)`, which silently cleared verified and made
agents non-dispatchable. Aligned to D semantics (PASS Rev6):
helpers/fixtures now transition to `healthy`
(test_coordinator, test_r1_regressions, test_r11_faults, test_m21dc_e2e
cue_ready); m1 tests set healthy before verified+evidence replace.
Coordinator exclusion reason now reports status cause first (degraded
was masked by "not verified") and carries both causes when applicable.

## Timing cluster (6)
Client elapsed includes receive/auth/scheduling outside the 1s process
budget; under load 2.7–3.0s vs 2.5/2.2 bounds. Bounds widened to
4.5/3.5s — still well under the 6s+ storage stall, so boundedness is
still proven. Abort cleanup (0.5s storage deadline) may land after the
503 under load: tests poll `_wait_aborted` (10s) instead of asserting
instant cleanup; still fails if abort never happens.
Memory-bound test failure was local /tmp tmpfs only; CI disk passes.

Non-prod only; production untouched, no key injected.

## Revision 2 — R18-R1 / R18-R2 (review 7614f3f)

Impl head: 733effe449bd7824affab5eddb1bb1a82c2948ba (amos-hub-impl master)
CI run 48720321263: **success, 437 passed / 1 skipped** (216.25s)

### R18-R1 server stage-timing assertions
The 1s/1.2s processing-budget tests now assert server-side
`detail.timing` (Lane B Rev4 pattern, `_assert_server_budget` in
test_p0c2_rev3.py, reused by test_p0c2_rev4.py) at every timeout
site: write stall, multipart shared deadline, read stall/trickle,
upload/download timeout under DB lock and the no-lock repeats.
Strict bounds: `to_exceeded_s <= budget + 0.75` (0.5 put-join grace
+ 0.25 scheduling eps), `cleanup_audit_s <= 0.75`,
`server_process_s <= budget + 1.25`, `budget_s` exact. Client
elapsed 4.5/3.5s remains only a broad outer bound; abort polling
and state-integrity assertions unchanged. Local measured segments
(all inside bounds): write stall to_exceeded 1.218/cleanup
0.292/server 1.509 (budget 1); multipart 1.45/0.585/2.035
(budget 1.2); stall_get 1.0/0.142/1.143; trickle_get
1.001/0.164/1.164; upload lock 1.213/0.115/1.328; download lock
1.0/0.003/1.004. CI run 48720321263 re-ran the full suite green
with these assertions active.

### R18-R2 verifiable CI evidence
Durable exports under `evidence/ci/` for both runs:
- run_48718625149{,_api,_jobs_api}.json + _test_summary.txt
  (head 579d57e, conclusion success, 437 passed/1 skipped)
- run_48720321263{,_api,_jobs_api}.json + _test_summary.txt
  (head 733effe, conclusion success, 437 passed/1 skipped)
- ci.yml (workflow identity: job `test`, step
  `tests (sqlite unit + postgres integration)`)
Each JSON carries run id, head SHA, branch, conclusion, workflow
name, timestamps, job/step conclusions. Verification path: cross-
check head SHA against impl-snapshot manifest, run id/conclusion
across the three JSON forms, and the passed count in the log
excerpt. Boundary, stated plainly: the implementation repo stays
private (not made public), so the reviewer cannot re-query the
Actions API directly; these are signed-by-delivery exports, not a
live independent query. No credential material in the exports
(scanned).
