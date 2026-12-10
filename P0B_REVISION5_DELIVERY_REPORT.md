# P0-B Revision 5 — evidence-complete resubmission
Date: 2026-12-11. Response to REVIEWS/P0B_FOURTH_ROUND_REVIEW_20261211.md (NEEDS REVISION).
Scope: evidence/reviewability only. P0-C NOT started. Production untouched.

## 1. Implementation source
- impl-snapshot/: complete tracked source at head 1b9aab24a5216c603c3ff940893137f8993e85f8
  (parent 97c5e4aaec22f655db1181f9e5090d5bdf21ab9e, baseline root 974f6c3914291ec1d4635af7ea33b2addf7cf211).
  See impl-snapshot/SNAPSHOT_README.md. Test sources: impl-snapshot/tests/test_p0b_postgres.py,
  impl-snapshot/tests/pg_scenarios.py (PG-12 line ~116, PG-17 line ~128), impl-snapshot/tests/pg_guard.py.

## 2. PG-12 / PG-17 reproducibility (evidence/pg12_pg17_full.txt)
Command: AMOS_PG_ADMIN_URL=postgresql+psycopg://postgres@/postgres?host=/tmp/pgtest&port=54329
AMOS_ALLOW_DESTRUCTIVE_TEST_DB=1 .venv/bin/python -m pytest tests/test_p0b_postgres.py -v -s
Result: 2 passed. Captured assertions: "PG-12 crash recovery: delivered audit rows: 1",
"PG-17 audit failure status: 503", "PG-17 owner unchanged: True", "PG-12/17 PASS".
Ephemeral DB created/dropped by pg_guard (amos_test_<12hex>, PG major asserted 16).
Environment: evidence/environment.txt (Python 3.12.3, PostgreSQL 16.2).

## 3. Full regression (same impl SHA)
- SQLite P0-B: evidence/sqlite_p0b_full.txt — 7 passed.
- SQLite full suite (excl. PG-gated files): evidence/sqlite_full_suite.txt — 268 passed, 1 skipped.
- PostgreSQL suite is the 2 tests above (includes alembic upgrade head, scenarios,
  downgrade 005, upgrade 006). Overall PG remains PARTIAL for PG-01..18 coverage as previously stated.

## 4. CI: BLOCKED (unchanged)
No workflow run exists; token lacks workflow scope. No CI PASS claimed. Local evidence above only.

## 5. Watcher corrections (watcher/watcher.py; watcher_vps.py has no report globs)
- REPORT_GLOBS += "P0B_*_REPORT.md" (matches P0B_PG12_PG17_REPORT.md).
- Non-ancestor last_seen (force-push/rewrite): merge-base --is-ancestor check; on rewrite,
  log history_rewrite and reconcile to head only instead of raising in rev-list.
- bundle_ready dedupe: seq filtered against ALL recorded event SHAs, not only pending;
  cursor advances even when todo empty but head moved.
- Regression tests: watcher/tests/test_watcher_rev5.py (3 tests: glob, crash-after-bundle_ready
  dedupe, force-push recovery) — evidence/watcher_rev5_tests.txt: 3 passed.

## 6. Manifest
evidence/MANIFEST_REV5.sha256 lists SHA-256 of every file added/changed in this revision
(impl-snapshot/**, evidence/**, watcher changes, this report), excluding the manifest itself.
