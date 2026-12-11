"""Repo-root conftest: cold-start Stage1 verified import first.

Loads stage1_integration directly from its file via importlib, bypassing
any preloaded sys.modules['stage1_integration'] entry, so pin
verification always executes before orchestration code in this session.
A preloaded orchestration package makes that load fail closed.
"""
import importlib.util
import sys
from pathlib import Path

_root = Path(__file__).resolve().parent
sys.path.insert(0, str(_root))
sys.path.insert(0, str(_root / "orchestration"))
_spec = importlib.util.spec_from_file_location(
    "amos_stage1_bootstrap", _root / "orchestration" / "stage1_integration.py")
_mod = importlib.util.module_from_spec(_spec)
sys.modules["amos_stage1_bootstrap"] = _mod
_spec.loader.exec_module(_mod)
sys.modules["stage1_integration"] = _mod
