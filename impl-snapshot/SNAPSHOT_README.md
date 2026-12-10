# Implementation snapshot (P0-B Revision 6)
- Repo: yspeng0366/amos-hub-impl (private; reviewer installation cannot fetch it, hence this snapshot)
- Head SHA: b73d2997406c5113bcfa55f97aa7a4378a702e03
- Parent SHA: 1b9aab24a5216c603c3ff940893137f8993e85f8
- Baseline root SHA: 974f6c3914291ec1d4635af7ea33b2addf7cf211 (imported from source_snapshot at contract baseline fe4ebed4f9eb85f2d3090b09723306f44c7b5c2e; see BASELINE_SOURCE.md)
- Method: `git archive HEAD` (tracked files only), then removed .github/ workflow dir; .git/.env/__pycache__/.venv never tracked. .env.example retained (template, no values).
- File count: 118 tracked files + this README.

Revision 6 delta vs Revision 5 snapshot: tests/pg12_child.py + tests/test_pg12_crash_recovery.py added, tests/pg_scenarios.py terminology only. No app/ code change.
