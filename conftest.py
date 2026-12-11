"""Repo-root conftest: cold-start Stage1 verified import first.

pytest imports this before collection, so stage1_integration verifies
dependency pins before orchestration code executes in this session.
"""
import sys
from pathlib import Path

_root = Path(__file__).resolve().parent
sys.path.insert(0, str(_root))
sys.path.insert(0, str(_root / "orchestration"))
import stage1_integration  # noqa: E402,F401
