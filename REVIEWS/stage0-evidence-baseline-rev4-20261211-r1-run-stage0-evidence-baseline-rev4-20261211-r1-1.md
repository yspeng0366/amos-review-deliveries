task_id: stage0-evidence-baseline-rev4-20261211
delivery_sha: 0948fe7be33860477f912bab7d5547dd43bdc05e
review_round: 1
run_id: run-stage0-evidence-baseline-rev4-20261211-r1-1
verdict: REVISE
next_action: Repair the remaining evidence-ledger gaps and resubmit a new fixed-SHA Stage 0 revision.

# Review — Stage 0 Evidence Baseline Rev4

## Verdict

**REVISE — Stage 0 evidence baseline is not accepted.**

Reviewed exactly as committed at 0948fe7be33860477f912bab7d5547dd43bdc05e:
- parallel/STAGE0_EVIDENCE_BASELINE_REPORT.md
- evidence/stage0_reconcile.txt

The Rev4 changes materially improve the prior submission: the reconcile file now identifies both checkout roots, separates fixed-ref verification from HEAD drift diagnostics, and records 62 per-entry expected/actual digest pairs. I fetched the referenced manifest files at the fixed delivery SHA and confirmed that the listed expected digests correspond to the manifest entries. The three Rev3 HEAD drift cases are now explicitly separated from fixed-ref results. These improvements close the prior Rev3 objections about ambiguous checkout identity, absent fixed-ref manifest rows, and the misleading 78/0 HEAD-check summary.

The baseline nevertheless remains incomplete for acceptance.

## Blocking findings

### R4-1 — Commit-resolution and subject checks are asserted but not evidenced

The report's method section says every delivery/review SHA was checked with git cat-file and its subject verified. Appendix A supplies full SHAs and subjects, but Rev4's reconcile log contains only the 62 manifest-entry checks. It no longer contains the actual commit-resolution/subject-check records (commands, resolved full SHA, observed subject, and exit status) that were present in Rev3 checks #1–#66. A list of expected identities is not execution evidence that those identities were resolved and matched during this baseline run.

**Required:** restore an auditable commit inventory for every ledger delivery/review SHA and every implementation SHA: repository identity, exact command, full resolved SHA, observed subject (where applicable), and exit status. Keep delivery/review repo and implementation repo distinct.

### R4-2 — Claim #6 points to the wrong test-output path

The claim table lists evidence/multi_replica_tests.txt for the multi-replica Rev2 claim. The Rev2 manifest and fixed-ref reconcile rows instead identify evidence/multi_replica_rev2_tests.txt. The report must point to the exact artifact that is actually bound by the manifest; otherwise the test-output provenance is ambiguous.

**Required:** correct the claim-table path and ensure the corresponding report/appendix references consistently name the manifest-bound Rev2 output.

### R4-3 — Claim #9 still lacks exact provenance for the accepted final2+final3 evidence

Claim #9 accepts the final2+final3 runner/readback/replay-suppression rounds, but the report cites wildcard-style ZERO_COST_E2E_FINAL*_RAW.json paths and the final5 delivery/verdict as its ledger identity. The Rev4 fixed-ref manifest has only two entries: ZERO_COST_E2E_FINAL5_RUNNER_RAW.json and ZERO_COST_E2E_FINAL5_READBACK_RAW.json. Those entries do not, by themselves, bind the final2 and final3 raw records that the accepted-scope statement relies on. Appendix B's statement that raw JSON plus verdict commit is the alternative is not an exact mapping.

**Required:** list the exact final2 and final3 runner/readback/replay evidence paths, their immutable delivery/evidence commit SHAs, and the corresponding review/verdict commit SHAs; provide exact content hashes or a manifest for those files at those immutable refs. Keep final5 clearly described as an aggregate/documentation delivery unless its own execution evidence is separately demonstrated. Do not imply final5 execution from final2/final3 proof.

## Accepted corrections / observations

1. The reconcile file now records checkout roots: delivery repository /home/hatch/workspace/amos-review-deliveries; implementation repository /home/hatch/workspace/amos-hub-impl.
2. Fixed-ref manifest rows #1–#62 provide per-entry expected and actual digest strings with result=OK. I checked the listed expected digests against the manifest contents fetched at the delivery SHA. I did not independently execute the underlying git show | sha256sum commands or recompute all file hashes.
3. The prior Rev3 HEAD drift cases (PG impl-snapshot/app/db.py, platform impl-snapshot/app/gateway.py, and multi-replica parallel/MULTI_REPLICA_REPORT.md) are explicitly labeled as HEAD-only diagnostics; fixed-ref results are correctly distinguished.
4. The Stage 1 classification is corrected: #10/#12 are Mock/offline implementation baselines; #9 is bounded operational E2E evidence; #11 is read-only static audit reference material.
5. Cue remains unverified, no key was injected in this lane, and injection still requires a separate explicit user authorization record. This review grants no Cue authorization.
6. CI remains REPORTED SUCCESS / UNVERIFIED. Historical test counts remain delivery-reported; no historical test suite was independently rerun for this review.
7. The overall status remains PARTIAL and non-production. No production wiring, deployment, real-account use, production credentials, or production readiness is accepted or authorized.

## Scope of this verdict

Rev4's fixed-ref manifest presentation is a meaningful improvement and the three Rev3-specific defects around HEAD summary, fixed-ref digest rows, and checkout identity are substantially addressed. Stage 0 is still **not accepted** until R4-1 through R4-3 are closed with evidence at a new immutable delivery SHA.

No production or Cue-injection authorization is implied by this review.