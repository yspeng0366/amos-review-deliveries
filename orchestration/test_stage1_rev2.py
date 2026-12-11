#!/usr/bin/env python3
"""Stage1 Rev2: dependency pin (S1-R1) + restart boundary (S1-R3)."""
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path.home() / "workspace" / "amos-review-deliveries"))

from stage1_integration import (  # noqa: E402
    DEPENDENCY_COMMIT, DEPENDENCY_ROOT, DEPENDENCY_SHA256, MemberPlan,
    Stage1Integration, verify_dependency_pins)
from orchestration.bounded import BoundedOrchestrator  # noqa: E402
from orchestration.context_fingerprint import ContextDeduper  # noqa: E402
from orchestration.quota_selector import (  # noqa: E402
    AccountKind, AccountQuota, QuotaSelector)

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


class DependencyPinTests(unittest.TestCase):
    def test_pinned_checkout_verifies(self):
        self.assertEqual(verify_dependency_pins(DEPENDENCY_ROOT), DEPENDENCY_ROOT)
        self.assertEqual(len(DEPENDENCY_COMMIT), 40)
        self.assertEqual(len(DEPENDENCY_SHA256), 5)

    def test_tampered_dependency_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in DEPENDENCY_SHA256:
                dst = root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(DEPENDENCY_ROOT / rel, dst)
            verify_dependency_pins(root)  # exact copy passes
            with open(root / "orchestration/bounded.py", "ab") as fh:
                fh.write(b"\n# tampered\n")
            with self.assertRaises(ImportError):
                verify_dependency_pins(root)

    def test_missing_dependency_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ImportError):
                verify_dependency_pins(Path(tmp))


class RestartBoundaryTests(unittest.TestCase):
    """S1-R3: idempotency is process-local, NOT restart-durable.

    A fresh Stage1Integration + fresh QuotaSelector over the SAME
    deduper ledger (simulated process restart) has no record of the
    prior provider submission: context decision is reference, yet the
    provider is submitted again.  This test pins that limitation;
    crash/restart-safe provider idempotency is deferred to its
    separately gated stage (durable submission ledger)."""

    def _integration(self, ledger):
        selector = QuotaSelector([AccountQuota(
            provider="mock-provider", account_id="worker-1",
            kind=AccountKind.WORKER, remaining=10.0,
            quota_unit="requests", observed_at=NOW)])
        return Stage1Integration(
            deduper=ContextDeduper(ledger), quota_selector=selector,
            orchestrator=BoundedOrchestrator(max_parallel=2),
            clock=lambda: NOW)

    def test_fresh_instance_resubmits_after_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = str(Path(tmp) / "ledger.sqlite3")
            member = MemberPlan(
                member_id="a", session_id="s-a", output={"value": "a"},
                bundle={"shared_context": "shared facts", "role": "a",
                        "skills": ["code"], "task_summary": "do it",
                        "version": {"context_revision": 1}})
            kwargs = dict(task_id="task-1", members=[member],
                          input_snapshot={"goal": "stage1"}, now=NOW,
                          idempotency_key="key-1")
            first = self._integration(ledger).run_parallel(**kwargs)
            self.assertEqual(first.record_for("a").submit_calls, 1)
            self.assertEqual(first.record_for("a").context_action, "full")
            # Simulated restart: new integration + selector, same ledger.
            second = self._integration(ledger).run_parallel(**kwargs)
            self.assertEqual(second.record_for("a").context_action,
                             "reference")
            # Limitation pinned: provider submitted AGAIN (not durable).
            self.assertEqual(second.record_for("a").submit_calls, 1)


if __name__ == "__main__":
    unittest.main()


class PinBeforeImportTests(unittest.TestCase):
    """S1-R2-R1: mismatched dependency code must never execute."""

    def test_mismatched_dependency_never_imported(self):
        import os
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "orchestration"
            pkg.mkdir()
            for rel in list(DEPENDENCY_SHA256) + [
                    "orchestration/stage1_integration.py"]:
                shutil.copyfile(DEPENDENCY_ROOT / rel, root / rel)
            sentinel = root / "SENTINEL_EXECUTED"
            with open(pkg / "bounded.py", "a") as fh:
                fh.write(f"\nopen({str(sentinel)!r}, 'w').write('x')\n")
            env = dict(os.environ, AMOS_ORCHESTRATION_PARENT=str(root),
                       PYTHONDONTWRITEBYTECODE="1")
            proc = subprocess.run(
                [sys.executable, "-c",
                 "import sys; sys.path.insert(0, sys.argv[1]);"
                 "import stage1_integration", str(pkg)],
                capture_output=True, text=True, env=env, timeout=60)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("pinned dependency mismatch", proc.stderr)
            self.assertFalse(sentinel.exists(),
                             "tampered dependency code executed!")


class PreloadedPackageTests(unittest.TestCase):
    """S1-R3-R1: preloaded unverified orchestration is rejected."""

    def test_preloaded_tampered_package_rejected(self):
        import os
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "orchestration"
            pkg.mkdir()
            for rel in list(DEPENDENCY_SHA256) + [
                    "orchestration/stage1_integration.py"]:
                shutil.copyfile(DEPENDENCY_ROOT / rel, root / rel)
            sentinel = root / "SENTINEL_PRELOADED"
            with open(pkg / "__init__.py", "a") as fh:
                fh.write(f"\nopen({str(sentinel)!r}, 'w').write('x')\n")
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            code = ("import sys; sys.path.insert(0, sys.argv[1]);"
                    "sys.path.insert(0, sys.argv[2]);"
                    "import orchestration;"  # preload (sentinel runs)
                    "import stage1_integration")
            proc = subprocess.run(
                [sys.executable, "-c", code, str(root), str(pkg)],
                capture_output=True, text=True, env=env, timeout=60)
            # Sentinel already ran at preload: we do NOT claim protection
            # for that; supported API must reject the unverified state.
            self.assertTrue(sentinel.exists())
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("preloaded orchestration package rejected",
                          proc.stderr)


class AttestationTests(unittest.TestCase):
    """S1-R4-R1: un-attested preload rejected; attested path works."""

    def _run(self, code, root, pkg):
        import os
        import subprocess
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run(
            [sys.executable, "-c", code, str(root), str(pkg)],
            capture_output=True, text=True, env=env, timeout=60)

    def test_unattested_preload_rejected_even_if_pins_match(self):
        # Pins match on disk, but no attestation: still rejected.
        proc = self._run(
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "sys.path.insert(0, sys.argv[2]);"
            "import orchestration; import stage1_integration",
            DEPENDENCY_ROOT, DEPENDENCY_ROOT / "orchestration")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("preloaded orchestration package rejected", proc.stderr)

    def test_forged_attestation_marker_rejected(self):
        # S1-R5-R1: a planted sys.modules attestation proves nothing.
        proc = self._run(
            "import sys, types; sys.path.insert(0, sys.argv[1]);"
            "sys.path.insert(0, sys.argv[2]);"
            "m=types.ModuleType('amos_stage1_attestation');"
            "m.root=sys.argv[1]; m.commit='x'; m.sha256={};"
            "sys.modules['amos_stage1_attestation']=m;"
            "import orchestration; import stage1_integration",
            DEPENDENCY_ROOT, DEPENDENCY_ROOT / "orchestration")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("preloaded orchestration package rejected",
                      proc.stderr)


class ConftestBootstrapTests(unittest.TestCase):
    """S1-R6-R1: fake preloaded stage1_integration cannot bypass."""

    def test_fake_stage1_preload_still_verifies(self):
        import os
        import subprocess
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        code = ("import sys, types;"
                "sys.modules['stage1_integration']=types.ModuleType('x');"
                "import importlib.util;"
                "spec=importlib.util.spec_from_file_location("
                "'root_conftest', sys.argv[1]);"
                "mod=importlib.util.module_from_spec(spec);"
                "spec.loader.exec_module(mod);"
                "import stage1_integration;"
                "assert hasattr(stage1_integration,'Stage1Integration');"
                "print('CONFTEST_OK')")
        proc = subprocess.run(
            [sys.executable, "-c", code,
             str(DEPENDENCY_ROOT / "conftest.py")],
            capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("CONFTEST_OK", proc.stdout)

    def test_forged_orchestration_via_conftest_rejected(self):
        import os
        import subprocess
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        code = ("import sys; sys.path.insert(0, sys.argv[2]);"
                "import orchestration;"
                "import importlib.util;"
                "spec=importlib.util.spec_from_file_location("
                "'root_conftest', sys.argv[1]);"
                "mod=importlib.util.module_from_spec(spec);"
                "spec.loader.exec_module(mod)")
        proc = subprocess.run(
            [sys.executable, "-c", code,
             str(DEPENDENCY_ROOT / "conftest.py"), str(DEPENDENCY_ROOT)],
            capture_output=True, text=True, env=env, timeout=60)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("preloaded orchestration package rejected",
                      proc.stderr)
