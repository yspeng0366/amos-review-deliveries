"""Repo-root conftest: attest pinned orchestration deps before collection.

pytest imports this before any test module, hence before ``orchestration``
is imported; stage1_integration then accepts the preloaded package only
via this pre-import attestation.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage1_attestation import attest  # noqa: E402

attest(Path(__file__).resolve().parent)
