"""Regression test: Alembic must handle DATABASE_URL values containing
URL-encoded characters (e.g. %40 in a password) without ConfigParser
interpolation errors, and must never print the password.

Runs Alembic in OFFLINE mode (--sql) via subprocess, so no database
connection is made and no real credential is used — the password in the
URL is a fake fixture.
"""
import os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
FAKE_PW_ENCODED = "p%40ss%25word"   # decodes to a fake password containing @ and %
FAKE_PW_DECODED = "p@ss%word"

def test_alembic_offline_upgrade_with_percent_encoded_password():
    env = {**os.environ, "DATABASE_URL": f"postgresql+psycopg://amos_test:{FAKE_PW_ENCODED}@127.0.0.1:5432/amos_m20_test"}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    combined = proc.stdout + proc.stderr
    assert proc.returncode == 0, f"alembic failed (output redacted in test report)"
    assert "CREATE TABLE agents" in proc.stdout or "CREATE TABLE public.agents" in proc.stdout or "CREATE TABLE" in proc.stdout
    assert "Interpolation" not in combined
    # Neither the encoded nor the decoded fake password may appear in output.
    assert FAKE_PW_ENCODED not in combined
    assert FAKE_PW_DECODED not in combined

def test_alembic_current_with_percent_encoded_password_offline():
    env = {**os.environ, "DATABASE_URL": f"postgresql+psycopg://amos_test:{FAKE_PW_ENCODED}@127.0.0.1:5432/amos_m20_test"}
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "base:head", "--sql"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0
    assert FAKE_PW_DECODED not in (proc.stdout + proc.stderr)
