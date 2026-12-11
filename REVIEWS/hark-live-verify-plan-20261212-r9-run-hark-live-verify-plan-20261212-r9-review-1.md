task_id: hark-live-verify-plan-20261212
delivery_sha: 40c8affc6cdb94ccffa8a4a9a4f60a533e08b4fb
review_round: 9
run_id: run-hark-live-verify-plan-20261212-r9-review-1
verdict: REVISE
next_action: 补 identity_check.checked_at 晚于 submitted_at 的独立负例；将 sample JSON 中的 browser_task_id/tab_ref/thread_ref 明确标为合成占位，并补齐runner原始stderr/进程退出记录后重审。Stage A保持NOT AUTHORIZED，通道绑定保持unverified。

# Hark live verify plan Rev9 review

Reviewed exactly at delivery SHA `40c8affc6cdb94ccffa8a4a9a4f60a533e08b4fb`, not a moving branch head.

## Verdict

**REVISE — Stage A NOT AUTHORIZED.** Rev9 materially improves the Rev8 submission, but regression coverage and evidence labeling/traceability remain incomplete. This is a review of the plan and committed artifacts only; no Hark login, marker submission, live browser operation, Cue injection, or production action was performed.

## Accepted improvements

1. The runner restores negative coverage for poll interval, poll after reply, reply_seen timestamp mismatch, baseline chronology, succeeded with unknown submit state, duplicate screenshot role, and baseline metadata mismatch.
2. The validator continues to enforce schema-first validation, timezone-aware chronology, reply equality, 180-second bound, poll count/interval, screenshot role cardinality, path containment, file existence, and SHA-256 of actual screenshot bytes.
3. Nested objects in the schema reject additional properties.
4. Rev9 clearly labels the three PNGs as synthetic test fixtures, not browser screenshots or execution evidence.
5. The dispatch gate record is scoped to `kind=review` and `scope=plan-review`; its recorded PASS does not authorize execution.
6. The plan explicitly preserves the user-approval gate for Stage A, separate authorization for Stage B, and the unverified channel-binding status.

## Blocking findings

### R9-1 — Missing identity-check chronology regression

The validator enforces both:
- `baseline.checked_at` between marker generation and submission; and
- `identity_check.checked_at` between marker generation and submission.

The runner includes `neg_baseline_after_submit`, but has no corresponding case that moves `identity_check.checked_at` after `submitted_at`. Thus the restored regression suite does not independently prove the identity-check chronology rule. Add a dedicated negative fixture (and assert the expected identity chronology failure) while retaining the baseline case.

### R9-2 — Sample record still contains unlabelled placeholder identity fields

The sample JSON uses an all-zero `browser_task_id` and fixed synthetic-looking `tab_ref`/`thread_ref` values. The plan labels the PNGs synthetic, but does not equivalently label the sample JSON record and these identity fields as synthetic placeholders. Mark the entire sample record as synthetic/non-operational (or provide a separate explicit fixture descriptor), so none of its identifiers can be mistaken for a real task, tab, or thread binding.

### R9-3 — Runner process transcript is not fully evidenced

The validation text now gives the runner command and repository-root working-directory description and lists all 20 case results. However, the committed record labels a combined section “runner stdout/stderr” without preserving a distinct raw stderr capture or an unambiguous process transcript showing the invoked command, working-directory context, stdout, stderr, and process exit status as separate captured fields. `runner_exit=0` is reported, but the underlying complete invocation transcript is not independently present. Preserve the raw invocation output (including an explicit empty-stderr record if applicable) and exit code in the evidence file.

### R9-4 — Browser/task binding remains unverified (accepted as an explicit limitation, not a Stage A pass)

The browser task record remains a transcription of platform receipt highlights rather than a raw platform-exported receipt or independently verifiable task object cross-linked to the actual tab and thread. Rev9 correctly keeps channel binding `unverified`; this limitation must remain visible and cannot be treated as closed by the plan review. A future Stage A evidence package must use genuine platform-supported task identity evidence and clearly distinguish any platform substitute from screenshots.

## Evidence and reproduction limits

- The committed manifest lists 12 files and the hashcheck text reports each as OK. This review inspected the committed text/source artifacts at the fixed SHA; it did not independently execute the runner or independently recompute the manifest hashes.
- The reported 20/20 runner result is therefore accepted as submitted evidence, not represented as an independently reproduced test run.
- The three PNGs are synthetic fixtures only. They prove neither browser access nor a real Hark interaction.
- The dispatch-gate PASS is a plan-review-only gate result.

## Authorization boundary

Stage A remains **NOT AUTHORIZED** by this review. A plan-review PASS in a future round would still not itself authorize execution: the user must give contemporaneous, explicit approval for Stage A. Stage B requires separate authorization. Channel binding remains **unverified**. No login, marker, Cue injection, production credential use, or production write is authorized by this report.

Reviewed at: 2026-12-11T19:53:46.574Z
