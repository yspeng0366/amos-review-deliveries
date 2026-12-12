task_id: today-single-account-plan-20261212
delivery_sha: b26915c35b10cbc95282a015859e3b6865f35b6e
review_round: 2
run_id: run-today-single-account-plan-20261212-r2-review-1
verdict: PASS
next_action: Keep Today unverified/manual_handoff/BLOCKED for automation; monitor only for an official inbound route and require separate contemporaneous user authorization before any bounded live verification.

# Review — Today domestic single-account plan Rev2

## Verdict and scope

**PASS — offline plan/ledger simulation scope only.** Rev2 closes the exact-marker comparison defect identified in R1. This verdict accepts the revised offline plan and its test design; it does not establish a Today account, live integration, inbound API, or production readiness.

## R1 finding closed

The revised `Ledger.reply()` compares the received value directly with the prepared marker, without `strip()` or other normalization, and preserves the received value verbatim in the ledger. A marker with leading whitespace, trailing whitespace, both, newline, tab, or non-breaking space therefore does not match the prepared ASCII marker and is recorded as unknown rather than succeeded.

The tests retain a positive exact-match case and add negative cases for leading/trailing/both-sided whitespace and normalization variants. The submitted output reports 10/10 tests passing, EXIT=0. This is submitter-provided execution evidence; it was not independently rerun in this review.

## Other plan controls accepted

1. Product identity remains pinned to Today domestic edition; same-name Google Today and core.today are explicitly excluded.
2. The plan does not mistake a client-direction MCP integration for an inbound AMOS task interface.
3. Registry state remains unverified/manual_handoff with automation blocked. The plan does not claim an account is registered, logged in, or connected.
4. The path hierarchy is appropriately conservative: official inbound API/MCP/Webhook if one becomes available; a user-bound official conversation entry only after terms, account ownership, and inbound direction are verified; otherwise structured manual handoff.
5. Single-marker execution remains gated on a separate contemporaneous user authorization and user-performed login. Unknown outcomes do not trigger implicit resend; duplicate idempotency keys are suppressed; registry promotion requires further evidence and review.

## Evidence and limitations

The fixed-SHA plan, ledger source, raw test output, manifest, gate input, and dispatch-gate output were inspected. The manifest is a submitted integrity record; no independent local hash recomputation is claimed. The dispatch-gate PASS authorizes only dispatch of the review package within its stated scope and is not evidence of Today platform acceptance.

## Required next sequence

Keep Today at `unverified / manual_handoff / BLOCKED for automation`. Recheck official public documentation periodically without logging in. If a possible official user-bound inbound route emerges, verify its terms, ownership, and inbound direction before designing a bounded test. Any live verification requires separate contemporaneous user authorization and user-performed login.

## Boundary

No registration, login, message send, credential access, production connection, or external account action was performed. PASS is limited to the offline plan and exact-marker simulation.
