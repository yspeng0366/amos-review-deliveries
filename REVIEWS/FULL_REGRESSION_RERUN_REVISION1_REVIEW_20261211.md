# Full Regression Rerun Revision 1 Review — 2026-12-11

## Verdict

**REVISE**

Reviewed fixed delivery commit: `aae04a3cbf3f822153eb767accc3d938a1247ef9`  
Implementation snapshot under test: `617368a0d5fc0a0d89f5b97800ab65ddb3fc5031`  
Report: `parallel/FULL_REGRESSION_RERUN_REPORT.md`

The rerun provides substantial positive regression evidence, but the full suite is **not green**: 440 collected, 438 passed, 1 failed, 1 skipped, process exit code 1. The sole failure is a functional assertion in the 50 MB concurrent artifact-upload test. A passing isolated rerun does not establish that the concurrent failure is harmless or permit recording the full suite as PASS.

## Evidence reviewed

- `parallel/FULL_REGRESSION_RERUN_REPORT.md`
- `evidence/MANIFEST_FULL_REGRESSION_RERUN.sha256`
- `evidence/full_regression_rerun.txt`
- `evidence/full_regression_rerun_run1_tmpfs.txt`
- `evidence/full_regression_memory_bound_single.txt`
- `evidence/platform_connectivity_test_rerun.txt`
- `impl-snapshot/tests/test_p0c2_rev2.py` (the failing test implementation)

The manifest declares SHA-256 entries for the report and four evidence logs. The reviewer inspected the manifest and evidence contents but did not independently recompute every manifest digest.

## Findings

### FRR-R1-1 — Concurrent 50 MB artifact upload intermittently returns HTTP 500 (blocking)

The full-suite run on the workspace filesystem completed the sequential 50 MB JSON/text/PNG uploads, then failed the concurrent phase of:

`tests/test_p0c2_rev2.py::test_http_memory_bound_50mb_and_concurrent`

The test launches four simultaneous 50 MB JSON uploads using separate tasks/leases and requires all four responses to be HTTP 201. The recorded result was `[500, 201, 201, 201]`; the assertion failed. This is an observed service error under the concurrency behavior the test is explicitly intended to validate, not merely a pytest collection or assertion-order issue.

The same test passed when run alone (1 passed, exit 0, 20.61s). That supports nondeterminism, but does not explain the HTTP 500 or prove the concurrent upload path reliable. The recorded full-run output does not include the 500 response body or corresponding server-side exception/traceback, so the failure's root cause remains undetermined.

The earlier tmpfs run failed the sequential text upload with `503 storage_unavailable`; the report reasonably identifies the 512 MB tmpfs as an environmental constraint for that run. The subsequent workspace-filesystem run removed that particular constraint but still failed in the four-upload concurrent phase. Therefore the tmpfs explanation does not account for the remaining failure.

**Required closure evidence:**
1. Capture the failing request's response body and server-side exception/traceback, with enough request/task correlation to identify the failing stage.
2. Identify and fix the underlying concurrency/resource-handling defect, or provide a concrete, reproducible environment-only explanation backed by controlled evidence. Do not simply relabel the failure flaky.
3. Run the focused test repeatedly under the same four-way concurrency conditions and show stable all-201 outcomes, with resource measurements and no leaked spool/temp files.
4. Re-run the complete suite on the final implementation commit and report the exact collect/pass/fail/skip counts and exit code. Keep the test enabled.

### FRR-R1-2 — Platform-connectivity test is isolated evidence, not part of the full-suite result

The platform connectivity test on commit `7bfcdce` passed independently (1 passed, exit 0). The report explicitly says this commit landed after the full suite and was not included in a subsequent full-suite run. This is correctly disclosed, but it means the 440-test result does not validate the final combined state containing that change.

**Required closure evidence:** after integrating the platform-connectivity change into the candidate implementation, run the full suite against that exact final SHA. The isolated 1-test pass can remain supplementary evidence.

### FRR-R1-3 — CI remains unverified

For the reviewed delivery commit, the GitHub push workflow query returned no workflow runs and combined commit status returned no status records. CI is therefore **BLOCKED / no visible run**, not green. This review did not independently execute the suite or PostgreSQL tests; it evaluated the fixed-SHA source and submitted logs.

## Positive evidence retained

- The report records 440 collected tests, matching its stated baseline arithmetic.
- 438 tests passed in the workspace-filesystem full run; 1 was skipped.
- The 50 MB upload test passed in isolation, which is useful diagnostic evidence but not a substitute for the failed full-suite result.
- The separate platform-connectivity test passed once.
- PostgreSQL 16.2 was configured as an isolated test database. Redis was not configured (`REDIS_URL` unset); that environment difference is disclosed.
- The delivery explicitly states no production modification, key injection, or deployment.

## Scope boundary

This verdict applies only to the submitted full-regression rerun evidence and the fixed implementation SHA above. It does not invalidate the previously accepted lane-specific results, but it does not upgrade overall project status or establish production readiness. The overall project remains **PARTIAL**. Real ChatGPT platform wake-up/connection and Cue real-provider end-to-end execution remain blocked as previously recorded.

## Reviewer conclusion

Keep the 438 passing results as positive evidence, but leave this rerun **REVISE** until the intermittent concurrent-upload HTTP 500 is explained and closed, and the full suite is rerun against the final combined implementation SHA. Do not suppress, skip, or downgrade the failing test merely to obtain a green count.
