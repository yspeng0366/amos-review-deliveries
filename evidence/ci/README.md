# CI evidence exports (R18-R2)

Exports from GitHub Actions API for private repo
yspeng0366/amos-hub-impl, workflow `ci` (ci.yml in this folder).

| run | head SHA | conclusion | summary |
|---|---|---|---|
| 48718625149 | 579d57eb4e5814d477c74cab09e4a1bb483bbe96 | success | 437 passed, 1 skipped |
| 48720321263 | 733effe449bd7824affab5eddb1bb1a82c2948ba | success | 437 passed, 1 skipped |

Files per run: `run_<id>.json` (gh run view), `run_<id>_api.json`
(REST run object), `run_<id>_jobs_api.json` (REST jobs/steps),
`run_<id>_test_summary.txt` (pytest summary line from run log).

Verify: run id + head SHA + conclusion agree across the three
JSON forms; job `test` and step `tests (sqlite unit + postgres
integration)` concluded success; summary line matches.
Boundary: impl repo remains private; reviewer cannot re-query
Actions directly (404). Exports are delivery-snapshot evidence,
not a live independent query. No credentials included.
