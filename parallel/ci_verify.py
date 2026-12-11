#!/usr/bin/env python3
"""Third-party CI evidence verifier (stdlib only, no network, no credentials).

Usage: python3 parallel/ci_verify.py [--root <delivery-repo-root>]

Checks, for every exported GitHub Actions run under evidence/ci/:
  1. manifest hashes: every entry in evidence/MANIFEST_CI_GREEN_REV2.sha256
     that points into evidence/ci/ matches the file on disk;
  2. three-source agreement: gh run view JSON, REST run JSON and REST
     jobs JSON agree on run id, head SHA, conclusion, job name/conclusion
     and the tests step conclusion;
  3. summary line: the exported pytest summary parses and reports
     failures == 0 with passed > 0;
  4. hash chain: a deterministic chain digest over the sorted evidence
     files (each link = sha256(prev_digest || file_sha256 || relpath)),
     printed so a reviewer can pin it in the review and detect any later
     evidence swap by re-running.

Exit 0 = all checks pass. Any mismatch exits 1 and names the check.
This verifies internal consistency + tamper evidence of the exported
snapshot. It does NOT re-query GitHub; the impl repo stays private.
"""
import argparse, hashlib, json, pathlib, re, sys

RUNS = ["48718625149", "48720321263"]
MANIFEST = "evidence/MANIFEST_CI_GREEN_REV2.sha256"
TEST_STEP = "tests (sqlite unit + postgres integration)"

fails = []

def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  {detail}" if detail else ""))
    if not ok:
        fails.append(name)

def sha256(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(pathlib.Path(__file__).resolve().parent.parent))
    a = ap.parse_args()
    root = pathlib.Path(a.root)
    ci = root / "evidence" / "ci"

    # 1. manifest hashes for evidence/ci entries
    man = root / MANIFEST
    check("manifest exists", man.is_file(), MANIFEST)
    entries = []
    if man.is_file():
        for line in man.read_text(errors="replace").splitlines():
            m = re.match(r"^([0-9a-f]{64})\s+\*?(.+)$", line.strip())
            if m and m.group(2).strip().startswith("evidence/ci/"):
                entries.append((m.group(1), m.group(2).strip()))
    check("manifest ci entries", len(entries) >= 8, f"{len(entries)} entries")
    for digest, rel in entries:
        p = root / rel
        check(f"hash {rel}", p.is_file() and sha256(p) == digest)

    # 2+3. per-run three-source agreement + summary
    for run_id in RUNS:
        view = json.loads((ci / f"run_{run_id}.json").read_text())
        api = json.loads((ci / f"run_{run_id}_api.json").read_text())
        jobs = json.loads((ci / f"run_{run_id}_jobs_api.json").read_text())
        summary = (ci / f"run_{run_id}_test_summary.txt").read_text()

        check(f"run {run_id} id agree",
              str(view.get("databaseId")) == run_id == str(api.get("id")))
        check(f"run {run_id} headSha agree",
              view.get("headSha") and view.get("headSha") == api.get("head_sha"),
              str(view.get("headSha"))[:12])
        check(f"run {run_id} conclusion success",
              view.get("conclusion") == api.get("conclusion") == "success")
        job_list = jobs.get("jobs", jobs if isinstance(jobs, list) else [])
        test_jobs = [j for j in job_list if j.get("name") == "test"]
        check(f"run {run_id} job test success",
              len(test_jobs) == 1 and test_jobs[0].get("conclusion") == "success")
        steps = test_jobs[0].get("steps", []) if test_jobs else []
        test_steps = [s for s in steps if s.get("name") == TEST_STEP]
        check(f"run {run_id} tests step success",
              len(test_steps) == 1 and test_steps[0].get("conclusion") == "success")
        m = re.search(r"(\d+) passed(?:, (\d+) skipped)?", summary)
        check(f"run {run_id} summary passed>0 no failed",
              bool(m) and int(m.group(1)) > 0 and "failed" not in summary,
              summary.strip().splitlines()[-1][:80] if summary.strip() else "")

    # 4. hash chain over evidence files (sorted, deterministic)
    files = sorted(p for p in ci.iterdir() if p.is_file())
    digest = "0" * 64
    for p in files:
        rel = p.relative_to(root).as_posix()
        digest = hashlib.sha256(f"{digest}{sha256(p)}{rel}".encode()).hexdigest()
    print(f"CHAIN  evidence/ci hash-chain digest: {digest}  ({len(files)} files)")

    print("RESULT", "FAIL" if fails else "PASS", f"({len(fails)} failed checks)")
    return 1 if fails else 0

if __name__ == "__main__":
    sys.exit(main())
