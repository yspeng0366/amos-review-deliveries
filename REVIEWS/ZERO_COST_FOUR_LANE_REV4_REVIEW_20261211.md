# Zero-Cost Four-Lane Rev4 Review — 2026-12-11

## 1. Fixed delivery under review

- Repository: `yspeng0366/amos-review-deliveries`
- Branch: `master`
- Fixed delivery commit: `1fecc58f60b50454f4d5b45509bc2f6276ef1809`
- Reviewed report: `parallel/ZERO_COST_FOUR_LANE_REV2_REPORT.md`, Revision 4
- Reviewed implementation: `channel/validate_pointer.py`, `watcher/runner_state.py`
- Reviewed new tests/evidence: `channel/test_validate_pointer_rev4.py`,
  `evidence/zero_cost_rev4_red_on_rev3.txt`,
  `evidence/zero_cost_rev4_full_tests.txt`,
  `evidence/MANIFEST_ZERO_COST_REV4.sha256`

This review is pinned to the commit above, not to a moving branch head.

## 2. A-3 — PASS; independent fail-closed gate closed

The Rev4 implementation in `decide_action()` now:

- Rejects a non-dict pointer and missing dedup-key fields with
  `SKIP_INVALID_OR_UNPROVEN`.
- Requires `attempt` to be an actual integer (not bool), within
  `0..MAX_ATTEMPT`; missing, bool, non-integer, negative, and over-limit
  values fail closed.
- Allows attempt 0 to execute only when `submission is None`.
- Allows attempt >= 1 to execute only when
  `_has_not_submitted_proof(pointer)` validates the complete exact-shape
  proof: `phase=not_started`, `attempt_id == run_id`,
  `evidence.kind=claim_checkpoint`, valid timestamp, and bounded non-empty
  detail.
- Preserves the distinct `SKIP_SUBMITTED_HISTORY` result for started,
  submitted, and unknown phases.

The direct-call tests cover the requested missing/non-dict/incomplete/
misbound proof cases, invalid evidence kind and timestamp, malformed attempt
values, attempt 0 with a submission record, and both legal EXECUTE edges.
The Rev3-code RED evidence reports 35 failed / 9 passed (EXIT=1); the merged
suite evidence reports 137 passed plus 29 subtests passed (EXIT=0).

A small hardening note remains outside the A-3 acceptance blocker: the
selector catches missing dedup fields, but a present, unhashable identity
value (for example a list in `task_id`) can still raise at
`key in seen_keys`. It does not fall through to EXECUTE, but a future
direct-call robustness test should require a clean
`SKIP_INVALID_OR_UNPROVEN` for malformed identity-field types. Normal
validated-pointer flow should reject such values before selection.

## 3. Previously accepted controls rechecked

- **B-4 — PASS (isolated ledger/state-layer scope).** `finish()` requires a
  live lease and matching fencing token in its transactional row lookup;
  the success path additionally requires `phase=replied` and repeats
  state/phase/fencing/lease predicates in the atomic UPDATE. It cannot
  complete directly from claimed/submission-started/submitted.
- **B-5 — PASS (isolated ledger/state-layer scope).** The retry taxonomy is
  an upper bound: retry is the taxonomy's retryable value AND the optional
  caller override. Explicit false can tighten; explicit true cannot widen a
  non-retryable or unknown code. `SUBMISSION_UNKNOWN` is forced
  non-retryable, and submitted/replied phases are not auto-reclaimed.
- **B-3 / C-1 — carried forward PASS** from the prior accepted review scope;
  Rev4 does not claim new production or PostgreSQL-channel capability from
  those results.

## 4. Test and evidence limits

The 137-pass result and 35-red/9-green old-code result are delivery-provided
logs. This review inspected the fixed-commit report, source, tests, and
evidence text; it did **not** independently execute the full pytest suite or
recompute every manifest digest. The reported green suite is therefore
accepted as submitted evidence, not represented as an independent rerun.

## 5. P2 / production boundary

- P2 runner remains **not deployed**.
- No real cloud-desktop probe or ChatGPT UI send script is connected.
- Real restart, network-loss recovery, UI submission, response writeback,
  and Muse readback have not completed an end-to-end acceptance run.
- **E2E remains NOT ACCEPTED.** The 137-pass local/isolated suite is not
  evidence of a live unattended production loop.
- C-2 CI workflow patch remains BLOCKED as previously reported; no CI run
  is inferred from the local test log.
- Channel SQLite evidence does not establish PostgreSQL or multi-host
  channel support.
- Cue injection and production wiring remain separate authorization gates.
- No paid service, API, new hosting, production deployment, or secret
  injection is authorized or claimed by this review.

## 6. Final verdict

**PASS — Rev4 A-3 closed; four-lane P0/P1 review scope accepted, with the
non-blocking malformed-identity hardening note above.**

This is a code-and-delivery-evidence verdict for the reviewed commit. It is
not a P2 deployment approval, production-readiness verdict, or E2E
acceptance. Keep P2 and the real UI loop explicitly NOT DEPLOYED / NOT
ACCEPTED until separately exercised and evidenced.
