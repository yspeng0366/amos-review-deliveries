#!/usr/bin/env python3
"""Pre-import attestation for Stage1 pinned orchestration dependencies.

Call ``attest(root)`` BEFORE importing ``orchestration``: it hashes the
five pinned files at ``root`` (importing nothing from the checkout) and,
only on exact match, records an attestation in
``sys.modules['amos_stage1_attestation']`` bound to that root and the
pinned hashes.  ``stage1_integration`` accepts a preloaded
``orchestration`` package only with this attestation; un-attested
preload is rejected.  Cold start (import stage1_integration first)
needs no attestation.  In-process attestation guards against
accidental/unverified preload; code already running in the process is
inside the trust boundary by definition.
"""
import hashlib
import sys
import types
from pathlib import Path

DEPENDENCY_REPO = "yspeng0366/amos-review-deliveries"
DEPENDENCY_COMMIT = "7516162b8c097b0b5239955ec8e1eb3aaf93d4e8"
DEPENDENCY_SHA256 = {
    "orchestration/__init__.py":
        "b7d9868acf717569168fcf8972492bb352875a7f4cebd3f87281965f5babdc7d",
    "orchestration/adapter_contract.py":
        "fbdbc64a23435ab12b76188fa72362f42f412992cab19bb5c9872c37e3a6726a",
    "orchestration/bounded.py":
        "7695bc3e66d11c1d83ae44ca5d2336f844d3d2f4c4829a38d556319e64f3157b",
    "orchestration/context_fingerprint.py":
        "770d74792eecdc42aaaed162faf633abc75220a7ce48df618be63408351d1c0a",
    "orchestration/quota_selector.py":
        "07b0ba49971471b2199b1753df27f28ec4a18029300b14f02c7a5b7d58b38ab0",
}


def verify_pins(root):
    root = Path(root).resolve()
    for rel, expected in sorted(DEPENDENCY_SHA256.items()):
        path = root / rel
        if not path.is_file():
            raise ImportError(f"pinned dependency missing: {rel} under {root}")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != expected:
            raise ImportError(
                f"pinned dependency mismatch: {rel} sha256={actual} "
                f"expected {expected} (commit {DEPENDENCY_COMMIT})")
    return root


def attest(root):
    """Verify pins at root BEFORE orchestration import; record proof."""
    if "orchestration" in sys.modules:
        raise ImportError(
            "attest() must run before importing orchestration")
    root = verify_pins(root)
    mod = types.ModuleType("amos_stage1_attestation")
    mod.root = str(root)
    mod.commit = DEPENDENCY_COMMIT
    mod.sha256 = dict(DEPENDENCY_SHA256)
    sys.modules["amos_stage1_attestation"] = mod
    return root
