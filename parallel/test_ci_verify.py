"""Tests for parallel/ci_verify.py: clean evidence passes, tampering fails."""
import pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "parallel" / "ci_verify.py"

def run(root):
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root)],
                          capture_output=True, text=True)

def test_clean_evidence_passes():
    r = run(ROOT)
    assert r.returncode == 0, r.stdout
    assert "RESULT PASS" in r.stdout
    assert "hash-chain digest:" in r.stdout

def test_tampered_conclusion_fails(tmp_path):
    for rel in ("evidence/ci", "evidence/MANIFEST_CI_GREEN_REV2.sha256"):
        src, dst = ROOT / rel, tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst) if src.is_dir() else shutil.copy(src, dst)
    target = tmp_path / "evidence/ci/run_48720321263_api.json"
    target.write_text(target.read_text().replace('"success"', '"failure"', 1))
    r = run(tmp_path)
    assert r.returncode == 1, r.stdout
    assert "FAIL" in r.stdout
