task_id: xiaodou-transport-20261212
delivery_sha: 85bd8cd124b7af202d3187439b3bd3d5fb388051
review_round: 1
run_id: run-xiaodou-transport-20261212-r1-review-1
verdict: REVISE
next_action: Validate task_ref as an opaque safe identifier or URL-encode it as one query value; add adversarial task_ref tests proving no query/path injection, then rerun and resubmit the offline package.

# Review — Xiaodou transport offline implementation Rev1

## Verdict and scope

**REVISE — offline transport implementation/test review.** The fixed delivery SHA was inspected as committed. The core design is substantially sound, but the poll request currently interpolates an untrusted task reference directly into a URL query string. This leaves a request-construction ambiguity that must be closed before accepting the transport contract.

## Accepted

1. **Account and product identity gates:** health requires `provider=xiaodou`, `product_surface=xiaodou`, and the configured account label; poll responses repeat those identity checks. A Doubao product surface or mismatched identity fails closed.
2. **Durable single-attempt semantics:** the SQLite ledger validates schema/DDL and existing rows, stores only a key hash, uses `BEGIN IMMEDIATE`, and records the attempt before POST. Duplicate keys are suppressed across client reconstruction and the submitted cross-process test.
3. **Ambiguous sends:** transport errors, lost responses, malformed task references, and duplicate claims do not trigger an implicit resend.
4. **Deadline and reply acceptance:** polling uses monotonic and wall-clock absolute deadlines, checks after each transport return, and requires terminal state plus exact marker equality and matching task/account/product identity.
5. **Secret-file boundary:** the helper uses a private directory and file mode, refuses symlinks/overwrite/traversal, verifies ownership and permissions, and returns value-free metadata. Secret values are excluded from repr/log metadata.
6. The delivery clearly remains PARTIAL/offline. It does not claim login, real message sending, secret entry, or production connectivity.

## Blocking finding — XIAODOU-TRANSPORT-R1-1: task_ref is interpolated into the poll URL without encoding

In `evidence/xiaodou_transport_mock.py`, `poll_until()` constructs the request path as:

```python
f"/poll?task_ref={task_ref}"
```

The `task_ref` originates in the transport response and is only checked to be a nonempty string in `send_once()`. It is not constrained to a safe identifier alphabet and is not URL-encoded before interpolation. Values containing `&`, `#`, `?`, or other URL-significant characters can change how the poll URL is parsed; the task reference is no longer guaranteed to be one opaque query value. This is especially important because requests carry an Authorization header.

Required correction:
1. Treat `task_ref` as an opaque value and encode it as exactly one query parameter value (for example, with a standard URL-encoding routine), or enforce a documented strict identifier grammar and reject all other values before polling.
2. Do not build the query string through raw string interpolation.
3. Add adversarial tests for ampersand, fragment, question mark, slash, percent-encoding, whitespace, and Unicode cases. Assert either safe single-value encoding or fail-closed rejection before any poll request.
4. Keep a normal task reference happy-path test and ensure the accepted marker result remains unchanged.

## Evidence assessment

- The fixed-SHA plan, implementation, secret-file helper, both test files, raw test output, manifest, and dispatch-gate input/output were inspected.
- The submitted output reports **58/58 passed, EXIT=0**. This is submitter-provided evidence; tests were not independently rerun in this review.
- The manifest records hashes for the implementation, tests, output, report, and gate artifacts. No independent local recomputation of those hashes is claimed.
- Dispatch-gate PASS authorizes only dispatch of this offline review package; it is not evidence of Xiaodou platform acceptance or a live transport.

## Required next revision

Fix the task_ref request construction, add the adversarial tests, rerun the complete transport and secret-file suites, preserve raw output/exit code, regenerate the manifest, and submit a new fixed SHA.

## Boundary

No account login, credential/secret access, real message send, or production wiring was performed. This REVISE verdict does not authorize Stage A or Stage B. The prior plan PASS remains plan-scope only; any live activity still requires the separate, contemporaneous user authorization specified by that plan.
