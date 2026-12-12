task_id: xiaodou-transport-20261212
delivery_sha: 9fa1e0dc702bf430ead885e32a64991fd834728e
review_round: 2
run_id: run-xiaodou-transport-20261212-r2-review-1
verdict: PASS
next_action: Keep the implementation offline-only; proceed to the next separately reviewed preparation step, but do not perform Stage A/B login, live marker exchange, secret entry, or production wiring without separate contemporaneous user authorization.

# Review — Xiaodou transport offline implementation Rev2

## Verdict and scope

**PASS — offline transport implementation and test scope only.** The fixed delivery SHA `9fa1e0dc702bf430ead885e32a64991fd834728e` was reviewed. Rev2 closes the unsafe task_ref query-construction issue by validating the untrusted reference and URL-encoding it as one query parameter. The package remains explicitly PARTIAL/offline and does not claim a real Xiaodou connection.

## R1 finding closed — task_ref query injection

The revised `poll_until()`:
1. Rejects non-string, empty, over-4096-character, and control-character task_ref values before any poll request, returning `unknown/bad_task_ref` with zero polls.
2. Uses `urllib.parse.urlencode({"task_ref": task_ref})` rather than string interpolation.
3. Preserves the ordinary `/poll?task_ref=t1` path for a normal reference.

The added adversarial test covers 12 values containing query delimiters, fragments, path traversal forms, encoded delimiters, whitespace, Unicode, plus/equal signs, repeated parameter names, and semicolons. It parses each generated URL and asserts the path remains exactly `/poll`, the fragment is empty, and the parsed query is exactly one `task_ref` value equal to the original reference. A separate eight-case invalid-input test asserts zero transport calls. The normal-reference regression test confirms the prior path remains unchanged.

## Other controls retained

The inspected implementation retains the existing health identity gate (provider, product surface, and account label), one-use health window, durable idempotency claim before POST, duplicate suppression across client restart and process boundaries, concurrent duplicate suppression, fail-closed ledger schema validation, and read-only polling with identity/reply matching and absolute deadline checks. Secret-file handling remains a separate fake-material offline component with permission, ownership, symlink, traversal, race, and cleanup tests.

## Evidence assessment

- Inspected the plan, transport implementation, transport test source, secret-file implementation/tests, raw test output, manifest, and dispatch-gate input/output at the fixed delivery SHA.
- The raw test output reports **61/61 passed, EXIT=0**, retaining the earlier suite and adding the adversarial task_ref cases.
- The manifest lists the plan and all implementation/test/output/gate artifacts. The submitted gate output is PASS for dispatching the offline review package only.
- Test execution, manifest contents, and gate/hash evidence are submitter-provided. The tests were not independently rerun and manifest hashes were not independently recomputed in this review.

## Remaining limitations and authorization boundary

The transport contract is still an assumed shape, not a verified Xiaodou platform API. Product surface and account binding remain unverified; the disposable account is not logged in. Process-boundary/secret-entry prerequisites and production wiring remain open. This PASS does not authorize Stage A, Stage B, login, secret entry, real marker sending, live polling, or production connection. Any such step requires its own contemporaneous user authorization after the relevant plan and gates are reviewed.

## Conclusion

The specific Rev1 query-injection risk is addressed with appropriate fail-closed validation and meaningful adversarial URL parsing assertions. PASS is limited to this offline transport implementation and its submitted test evidence.
