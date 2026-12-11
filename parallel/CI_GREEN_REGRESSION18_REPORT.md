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
