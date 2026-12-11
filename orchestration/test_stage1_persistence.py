#!/usr/bin/env python3
"""AMOS Stage1 lane B: persistence schema compatibility / migration /
rollback / concurrent-open / corrupt-DB fail-closed tests.

Scope (read from source 2026-12-11, delivery repo read-only here):
* ``context_fingerprint.py`` -- SQLite ledger. ``SCHEMA_VERSION = 2``
  is a module constant only; it is NOT persisted (no
  ``PRAGMA user_version`` / ``application_id`` writes anywhere).
  Supported on-disk shapes are identified structurally in
  ``_read_state``:
    - legacy  (pre-Rev2): 7-col ``context_deliveries``, no attempts
    - current (Rev2+):    8-col ``context_deliveries``
      (+ nullable ``idempotency_key``) + 14-col
      ``context_delivery_attempts`` + 2 named indexes
  Migration is in-place on first *write* (``_init_schema``:
  CREATE IF NOT EXISTS + ALTER ADD COLUMN if missing + CREATE
  attempts/indexes). It is NOT wrapped in a transaction
  (``isolation_level=None``), so an interruption mid-migration can
  leave a shape that is neither legacy nor current -- that shape
  fails closed (see partial-migration tests). There is no
  downgrade API.
* ``quota_selector.py`` -- pure in-memory policy ("All state is
  in-memory"); there is NO state persistence, schema, or migration
  mechanism to test. The quota tests below pin that fact
  behaviourally (a fresh instance knows nothing), so a future
  persistence layer cannot silently change the contract.

Zero network, zero credentials; every DB is a one-off temp file.
Stdlib unittest only (collectable by pytest too if available):
    python3 -m unittest test_stage1_persistence -v
    python3 test_stage1_persistence.py
"""
from __future__ import annotations

import hashlib
import multiprocessing
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True  # never write __pycache__ into delivery repo


def _orchestration_dir() -> Path:
    env = os.environ.get("AMOS_ORCHESTRATION_DIR")
    candidates = []
    if env:
        candidates.append(Path(env))
    here = Path(__file__).resolve()
    # laneB/stage1-scratch/hidden_files/<goal>/goals/workspace
    if len(here.parents) > 4:
        candidates.append(
            here.parents[4] / "amos-review-deliveries" / "orchestration")
    candidates.append(
        Path.home() / "workspace" / "amos-review-deliveries"
        / "orchestration")
    for cand in candidates:
        if (cand / "context_fingerprint.py").is_file():
            return cand
    raise RuntimeError(f"orchestration dir not found in {candidates}")


sys.path.insert(0, str(_orchestration_dir()))

import context_fingerprint as cf  # noqa: E402
import quota_selector as qs  # noqa: E402
from context_fingerprint import (  # noqa: E402
    ContextDeduper, HistoryIndeterminateError, LedgerCorruptError,
    fingerprint, normalize_bundle,
)

LEGACY_DDL = (
    "CREATE TABLE context_deliveries ("
    " task_id TEXT NOT NULL, agent_id TEXT NOT NULL,"
    " context_revision TEXT NOT NULL, fingerprint TEXT NOT NULL,"
    " section_hashes_json TEXT NOT NULL,"
    " record_checksum TEXT NOT NULL, delivered_at TEXT NOT NULL,"
    " PRIMARY KEY (task_id, agent_id, context_revision))")
ATTEMPTS_DDL = (
    "CREATE TABLE IF NOT EXISTS context_delivery_attempts ("
    " attempt_id TEXT PRIMARY KEY,"
    " idempotency_key TEXT NOT NULL,"
    " attempt_no INTEGER NOT NULL,"
    " task_id TEXT NOT NULL,"
    " agent_id TEXT NOT NULL,"
    " context_revision TEXT NOT NULL,"
    " fingerprint TEXT NOT NULL,"
    " section_hashes_json TEXT NOT NULL,"
    " action TEXT NOT NULL,"
    " previous_fingerprint TEXT,"
    " state TEXT NOT NULL,"
    " detail TEXT,"
    " created_at TEXT NOT NULL,"
    " updated_at TEXT NOT NULL)")
LEGACY_COLS = ["task_id", "agent_id", "context_revision", "fingerprint",
               "section_hashes_json", "record_checksum", "delivered_at"]
CURRENT_COLS = LEGACY_COLS + ["idempotency_key"]
ATTEMPT_COLS = ["attempt_id", "idempotency_key", "attempt_no", "task_id",
                "agent_id", "context_revision", "fingerprint",
                "section_hashes_json", "action", "previous_fingerprint",
                "state", "detail", "created_at", "updated_at"]
LEGACY_DELIVERED_AT = "2026-12-11T00:00:00Z"


def bundle(rev=1, skills=("python", "sqlite")):
    return {
        "shared_context": "AMOS shared context.\nSecond line.",
        "role": {"name": "reviewer", "instructions": "Review only."},
        "skills": list(skills),
        "task_summary": {"title": "stage1", "goal": "persistence"},
        "version": {"context_revision": rev, "template_version": "v1",
                    "schema_version": 1},
    }


def hashes_json(b) -> str:
    return cf.canonical_json(cf.section_hashes(normalize_bundle(b)))


def make_legacy(path, rows=(("task-1", "agent-a", bundle()),)):
    """Pre-Rev2 ledger: 7-col deliveries, no attempts table."""
    conn = sqlite3.connect(path)
    try:
        conn.execute(LEGACY_DDL)
        for task_id, agent_id, b in rows:
            rev = b["version"]["context_revision"]
            fp, hj = fingerprint(b), hashes_json(b)
            conn.execute(
                "INSERT INTO context_deliveries VALUES (?,?,?,?,?,?,?)",
                (task_id, agent_id, cf.canonical_json(rev), fp, hj,
                 cf._record_checksum(task_id, agent_id, rev, fp, hj),
                 LEGACY_DELIVERED_AT))
        conn.commit()
    finally:
        conn.close()
    return path


def tables(path):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%'")}
    finally:
        conn.close()


def columns(path, table):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return [(r[1], r[2].upper(), r[3], r[5]) for r in conn.execute(
            f"PRAGMA table_info({table})")]
    finally:
        conn.close()


def query(path, sql, args=()):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class LaneBCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="laneB-")
        self.dir = Path(self._tmp.name)
        self.ledger = self.dir / "ledger.sqlite3"

    def tearDown(self):
        self._tmp.cleanup()

    def assert_fail_closed(self, path, reason=None):
        """plan/deliver/mark all refuse, send_fn never runs, and the
        file is not auto-repaired or overwritten."""
        before = sha(path)
        sent = []
        with self.assertRaises(HistoryIndeterminateError) as ctx:
            ContextDeduper(path).plan("task-1", "agent-a", bundle())
        if reason is not None:
            self.assertEqual(ctx.exception.reason, reason)
        with self.assertRaises(HistoryIndeterminateError):
            ContextDeduper(path).deliver(
                "task-1", "agent-a", bundle(), sent.append)
        with self.assertRaises(HistoryIndeterminateError):
            ContextDeduper(path).mark_delivered(
                "task-1", "agent-a", bundle())
        self.assertEqual(sent, [])
        self.assertEqual(sha(path), before)


# ----------------------------------------------------------------------
class TestSchemaFacts(LaneBCase):
    def test_schema_version_constant_is_not_persisted(self):
        self.assertEqual(cf.SCHEMA_VERSION, 2)
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda dec: None)
        # Structural identification only: no version pragma is written.
        self.assertEqual(query(self.ledger, "PRAGMA user_version"), [(0,)])
        self.assertEqual(
            query(self.ledger, "PRAGMA application_id"), [(0,)])

    def test_absent_ledger_plans_full_and_creates_no_ledger(self):
        dec = ContextDeduper(self.ledger).plan(
            "task-1", "agent-a", bundle())
        self.assertEqual((dec.action, dec.reason), ("full", "no_history"))
        self.assertFalse(self.ledger.exists())

    def test_fresh_deliver_creates_exact_current_schema(self):
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda dec: None)
        self.assertEqual(tables(self.ledger),
                         {"context_deliveries",
                          "context_delivery_attempts"})
        self.assertEqual([c[0] for c in columns(
            self.ledger, "context_deliveries")], CURRENT_COLS)
        self.assertEqual([c[0] for c in columns(
            self.ledger, "context_delivery_attempts")], ATTEMPT_COLS)
        # idempotency_key is the one nullable, non-PK added column.
        self.assertEqual(columns(self.ledger, "context_deliveries")[-1],
                         ("idempotency_key", "TEXT", 0, 0))
        idx = {r[0] for r in query(
            self.ledger,
            "SELECT name FROM sqlite_master WHERE type='index'"
            " AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(idx, {"idx_ctxfp_attempts_task",
                               "idx_ctxfp_attempts_key"})

    def test_attempt_new_field_defaults_on_full_send(self):
        dec = ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda d: None)
        rows = query(
            self.ledger,
            "SELECT attempt_no, previous_fingerprint, detail, state,"
            " idempotency_key FROM context_delivery_attempts")
        self.assertEqual(rows, [(1, None, None, "delivered",
                                 dec.idempotency_key)])

    def test_valid_empty_current_ledger_plans_full(self):
        d = ContextDeduper(self.ledger)
        d.mark_delivered("task-x", "agent-a", bundle())
        conn = sqlite3.connect(self.ledger)
        conn.execute("DELETE FROM context_deliveries")
        conn.commit(); conn.close()
        self.assertEqual(
            ContextDeduper(self.ledger).plan(
                "task-1", "agent-a", bundle()).action, "full")


class TestQuotaHasNoPersistence(LaneBCase):
    """quota_selector is pure in-memory: pin the absence of any
    persistence/schema/migration contract."""

    def _selector(self):
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        acct = qs.AccountQuota(
            provider="mock", account_id="worker-1",
            kind=qs.AccountKind.WORKER, remaining=10.0,
            quota_unit="requests", observed_at=now)
        return qs.QuotaSelector([acct]), now

    def test_fresh_instance_knows_nothing_of_prior_state(self):
        sel, now = self._selector()
        res = sel.select_and_reserve("task-1", now=now,
                                     quota_unit="requests")
        self.assertTrue(res.selected and res.reserved)
        self.assertEqual(sel.active_count(), 1)
        self.assertTrue(sel.audit_log())
        # A "restarted" selector: assignment, mutex and audit are gone;
        # the same task can be reserved again from scratch.
        sel2, _ = self._selector()
        self.assertEqual(sel2.active_count(), 0)
        self.assertEqual(sel2.audit_log(), [])
        with self.assertRaises(KeyError):
            sel2.task_attempt_history("task-1")
        res2 = sel2.select_and_reserve("task-1", now=now,
                                       quota_unit="requests")
        self.assertTrue(res2.selected and res2.reserved)
        self.assertEqual(res2.attempt_no, 1)

    def test_no_persistence_api_surface(self):
        sel, _ = self._selector()
        for name in ("save", "load", "dump", "restore", "persist",
                     "serialize", "to_dict", "from_dict", "close"):
            self.assertFalse(hasattr(sel, name), name)
        self.assertFalse(hasattr(qs, "SCHEMA_VERSION"))


# ----------------------------------------------------------------------
class TestLegacyCompatibility(LaneBCase):
    def test_legacy_plan_reference_is_read_only_no_migration(self):
        make_legacy(self.ledger)
        before = sha(self.ledger)
        dec = ContextDeduper(self.ledger).plan(
            "task-1", "agent-a", bundle())
        self.assertEqual(dec.action, "reference")
        # Legacy rows have no key: new-field default surfaces as None.
        self.assertIsNone(dec.idempotency_key)
        self.assertEqual(sha(self.ledger), before)
        self.assertEqual(tables(self.ledger), {"context_deliveries"})
        self.assertEqual([c[0] for c in columns(
            self.ledger, "context_deliveries")], LEGACY_COLS)

    def test_legacy_changed_context_plans_incremental(self):
        make_legacy(self.ledger)
        changed = bundle(rev=2, skills=("python", "sqlite", "postgres"))
        dec = ContextDeduper(self.ledger).plan(
            "task-1", "agent-a", changed)
        self.assertEqual(dec.action, "incremental")
        self.assertEqual(dec.previous_fingerprint, fingerprint(bundle()))
        self.assertTrue(dec.idempotency_key)
        self.assertEqual(tables(self.ledger), {"context_deliveries"})

    def test_legacy_unknown_task_plans_full_without_migrating(self):
        make_legacy(self.ledger)
        dec = ContextDeduper(self.ledger).plan(
            "task-other", "agent-a", bundle())
        self.assertEqual(dec.action, "full")
        self.assertEqual(tables(self.ledger), {"context_deliveries"})

    def test_empty_legacy_ledger_plans_full(self):
        make_legacy(self.ledger, rows=())
        self.assertEqual(ContextDeduper(self.ledger).plan(
            "task-1", "agent-a", bundle()).action, "full")


# ----------------------------------------------------------------------
class TestMigration(LaneBCase):
    def test_first_write_migrates_preserving_legacy_row(self):
        make_legacy(self.ledger)
        changed = bundle(rev=2, skills=("python", "sqlite", "postgres"))
        sent = []
        dec = ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", changed, sent.append)
        self.assertEqual((dec.action, len(sent)), ("incremental", 1))
        self.assertEqual([c[0] for c in columns(
            self.ledger, "context_deliveries")], CURRENT_COLS)
        self.assertEqual([c[0] for c in columns(
            self.ledger, "context_delivery_attempts")], ATTEMPT_COLS)
        rows = query(
            self.ledger,
            "SELECT context_revision, fingerprint, delivered_at,"
            " idempotency_key FROM context_deliveries"
            " ORDER BY rowid")
        # Old row untouched except the new column defaulting to NULL.
        self.assertEqual(rows[0], ("1", fingerprint(bundle()),
                                   LEGACY_DELIVERED_AT, None))
        self.assertEqual(rows[1][0], "2")
        self.assertEqual(rows[1][3], dec.idempotency_key)
        self.assertEqual(
            ContextDeduper(self.ledger).plan(
                "task-1", "agent-a", changed).action, "reference")
        # Migration still writes no version pragma.
        self.assertEqual(query(self.ledger, "PRAGMA user_version"), [(0,)])

    def test_migration_via_mark_delivered_on_empty_legacy(self):
        make_legacy(self.ledger, rows=())
        ContextDeduper(self.ledger).mark_delivered(
            "task-1", "agent-a", bundle())
        self.assertEqual(tables(self.ledger),
                         {"context_deliveries",
                          "context_delivery_attempts"})
        self.assertEqual(ContextDeduper(self.ledger).plan(
            "task-1", "agent-a", bundle()).action, "reference")

    def test_migration_is_idempotent_across_reopen_and_writes(self):
        make_legacy(self.ledger)
        d = ContextDeduper(self.ledger)
        d.deliver("task-1", "agent-a",
                  bundle(rev=2, skills=("python",)), lambda dec: None)
        snapshot = (columns(self.ledger, "context_deliveries"),
                    columns(self.ledger, "context_delivery_attempts"),
                    query(self.ledger,
                          "SELECT COUNT(*) FROM context_deliveries"))
        for _ in range(3):
            again = ContextDeduper(self.ledger)
            self.assertEqual(again.plan(
                "task-1", "agent-a",
                bundle(rev=2, skills=("python",))).action, "reference")
            again.mark_delivered("task-2", "agent-a", bundle())
        self.assertEqual(
            (columns(self.ledger, "context_deliveries"),
             columns(self.ledger, "context_delivery_attempts")),
            snapshot[:2])
        # task-2 same triple replaced, not duplicated.
        self.assertEqual(query(
            self.ledger,
            "SELECT COUNT(*) FROM context_deliveries"
            " WHERE task_id='task-2'"), [(1,)])

    def test_concurrent_first_write_migration_race(self):
        make_legacy(self.ledger)
        errors, sent = [], []
        lock = threading.Lock()

        def worker(i):
            try:
                ContextDeduper(self.ledger).deliver(
                    f"task-{i}", "agent-b", bundle(),
                    lambda dec: sent.append(dec.task_id))
            except BaseException as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,))
                   for i in range(2, 10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(sorted(sent),
                         [f"task-{i}" for i in range(2, 10)])
        self.assertEqual([c[0] for c in columns(
            self.ledger, "context_deliveries")], CURRENT_COLS)
        # Legacy row survived the race, key still NULL.
        self.assertEqual(query(
            self.ledger,
            "SELECT idempotency_key FROM context_deliveries"
            " WHERE task_id='task-1'"), [(None,)])


# ----------------------------------------------------------------------
class TestRollbackAndRecovery(LaneBCase):
    def test_migration_failure_leaves_legacy_intact_and_retryable(self):
        """Fault injection (uid=0 here, chmod cannot simulate a
        read-only FS): _init_schema raises mid-first-write."""
        make_legacy(self.ledger)
        before = sha(self.ledger)
        real_init = ContextDeduper._init_schema

        def boom(conn):
            raise sqlite3.OperationalError("injected migration failure")

        ContextDeduper._init_schema = staticmethod(boom)
        sent = []
        try:
            with self.assertRaises(LedgerCorruptError):
                ContextDeduper(self.ledger).deliver(
                    "task-1", "agent-a",
                    bundle(rev=2, skills=("python",)), sent.append)
        finally:
            ContextDeduper._init_schema = staticmethod(real_init)
        self.assertEqual(sent, [])  # send never attempted
        self.assertEqual(sha(self.ledger), before)
        self.assertEqual(tables(self.ledger), {"context_deliveries"})
        # Recovery: the same delivery now migrates and lands.
        dec = ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(rev=2, skills=("python",)),
            sent.append)
        self.assertEqual((dec.action, len(sent)), ("incremental", 1))

    def test_partial_migration_8col_no_attempts_fails_closed(self):
        """Interruption after ALTER ADD COLUMN, before CREATE
        attempts: shape is neither legacy nor current (migration is
        not transactional), so it must fail closed, not resend."""
        make_legacy(self.ledger)
        conn = sqlite3.connect(self.ledger)
        conn.execute("ALTER TABLE context_deliveries"
                     " ADD COLUMN idempotency_key TEXT")
        conn.commit(); conn.close()
        self.assert_fail_closed(self.ledger, "ledger_schema_missing")

    def test_partial_migration_manual_completion_recovers_data(self):
        make_legacy(self.ledger)
        conn = sqlite3.connect(self.ledger)
        conn.execute("ALTER TABLE context_deliveries"
                     " ADD COLUMN idempotency_key TEXT")
        conn.commit(); conn.close()
        # Operator completes the interrupted migration by hand
        # (the tail of _init_schema); original history is intact.
        conn = sqlite3.connect(self.ledger)
        conn.execute(ATTEMPTS_DDL)
        conn.execute("CREATE INDEX idx_ctxfp_attempts_task"
                     " ON context_delivery_attempts"
                     " (task_id, agent_id, state)")
        conn.execute("CREATE INDEX idx_ctxfp_attempts_key"
                     " ON context_delivery_attempts (idempotency_key)")
        conn.commit(); conn.close()
        dec = ContextDeduper(self.ledger).plan(
            "task-1", "agent-a", bundle())
        self.assertEqual(dec.action, "reference")
        self.assertIsNone(dec.idempotency_key)

    def test_partial_migration_discard_repairs_shape_drops_only_task(self):
        make_legacy(self.ledger, rows=(
            ("task-1", "agent-a", bundle()),
            ("task-keep", "agent-a", bundle())))
        conn = sqlite3.connect(self.ledger)
        conn.execute("ALTER TABLE context_deliveries"
                     " ADD COLUMN idempotency_key TEXT")
        conn.commit(); conn.close()
        d = ContextDeduper(self.ledger)
        with self.assertRaises(ValueError):
            d.discard_untrusted_history("task-1", "agent-a")
        d.discard_untrusted_history("task-1", "agent-a",
                                    operator_confirmed=True)
        self.assertEqual(tables(self.ledger),
                         {"context_deliveries",
                          "context_delivery_attempts"})
        self.assertEqual(d.plan("task-1", "agent-a", bundle()).action,
                         "full")
        self.assertEqual(
            d.plan("task-keep", "agent-a", bundle()).action, "reference")

    def test_legacy_plus_attempts_table_fails_closed(self):
        make_legacy(self.ledger)
        conn = sqlite3.connect(self.ledger)
        conn.execute(ATTEMPTS_DDL)
        conn.execute("CREATE INDEX idx_ctxfp_attempts_task"
                     " ON context_delivery_attempts"
                     " (task_id, agent_id, state)")
        conn.execute("CREATE INDEX idx_ctxfp_attempts_key"
                     " ON context_delivery_attempts (idempotency_key)")
        conn.commit(); conn.close()
        self.assert_fail_closed(self.ledger, "ledger_schema_missing")

    def test_commit_delivered_transaction_rolls_back_on_failure(self):
        """Private-API unit check: DELETE+INSERT in one transaction;
        a failing INSERT must restore the deleted original row."""
        d = ContextDeduper(self.ledger)
        d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
        with self.assertRaises(sqlite3.Error):
            d._commit_delivered("task-1", "agent-a", 1, None,
                                hashes_json(bundle()), None)
        self.assertEqual(d.plan("task-1", "agent-a", bundle()).action,
                         "reference")
        self.assertEqual(query(
            self.ledger, "SELECT fingerprint FROM context_deliveries"),
            [(fingerprint(bundle()),)])

    def test_manual_downgrade_to_legacy_shape_recovers(self):
        """No downgrade API exists; a manual downgrade (drop
        attempts/indexes/column) yields a readable legacy ledger,
        losing only idempotency keys, and re-upgrades on write."""
        d = ContextDeduper(self.ledger)
        d.deliver("task-1", "agent-a", bundle(), lambda dec: None)
        conn = sqlite3.connect(self.ledger)
        conn.execute("DROP TABLE context_delivery_attempts")
        conn.execute("ALTER TABLE context_deliveries"
                     " DROP COLUMN idempotency_key")
        conn.commit(); conn.close()
        self.assertEqual([c[0] for c in columns(
            self.ledger, "context_deliveries")], LEGACY_COLS)
        dec = ContextDeduper(self.ledger).plan(
            "task-1", "agent-a", bundle())
        self.assertEqual(dec.action, "reference")
        self.assertIsNone(dec.idempotency_key)
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(rev=2, skills=("python",)),
            lambda dec: None)
        self.assertEqual(tables(self.ledger),
                         {"context_deliveries",
                          "context_delivery_attempts"})

    def test_old_reader_compat_but_positional_old_writer_incompat(self):
        """Downgrade asymmetry on a current DB: legacy named-column
        reads/writes work (key defaults NULL); legacy positional
        7-value INSERT fails on the 8-column table."""
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda dec: None)
        self.assertEqual(query(
            self.ledger,
            "SELECT task_id, fingerprint FROM context_deliveries"),
            [("task-1", fingerprint(bundle()))])
        b2 = bundle(rev=2)
        fp, hj = fingerprint(b2), hashes_json(b2)
        conn = sqlite3.connect(self.ledger)
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute(
                    "INSERT INTO context_deliveries"
                    " VALUES (?,?,?,?,?,?,?)",
                    ("task-2", "agent-a", "2", fp, hj,
                     cf._record_checksum("task-2", "agent-a", 2, fp, hj),
                     LEGACY_DELIVERED_AT))
            conn.execute(
                "INSERT INTO context_deliveries (task_id, agent_id,"
                " context_revision, fingerprint, section_hashes_json,"
                " record_checksum, delivered_at)"
                " VALUES (?,?,?,?,?,?,?)",
                ("task-2", "agent-a", "2", fp, hj,
                 cf._record_checksum("task-2", "agent-a", 2, fp, hj),
                 LEGACY_DELIVERED_AT))
            conn.commit()
        finally:
            conn.close()
        dec = ContextDeduper(self.ledger).plan("task-2", "agent-a", b2)
        self.assertEqual(dec.action, "reference")
        self.assertIsNone(dec.idempotency_key)


# ----------------------------------------------------------------------
class TestConcurrentOpen(LaneBCase):
    def _run_threads(self, fn, n=8):
        errors, results = [], []
        lock = threading.Lock()

        def worker(i):
            try:
                out = fn(i)
                with lock:
                    results.append(out)
            except BaseException as exc:  # noqa: BLE001
                with lock:
                    errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,))
                   for i in range(n)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(errors, [])
        return results

    def test_concurrent_same_task_deliver_sends_exactly_once(self):
        sent = []
        results = self._run_threads(lambda i: ContextDeduper(
            self.ledger).deliver("task-1", "agent-a", bundle(),
                                 sent.append).action)
        self.assertEqual(sorted(results),
                         ["full"] + ["reference"] * 7)
        self.assertEqual(len(sent), 1)
        self.assertEqual(query(
            self.ledger, "SELECT COUNT(*) FROM context_deliveries"),
            [(1,)])
        self.assertEqual(query(
            self.ledger,
            "SELECT COUNT(*) FROM context_delivery_attempts"), [(1,)])

    def test_concurrent_distinct_tasks_all_land(self):
        results = self._run_threads(lambda i: ContextDeduper(
            self.ledger).deliver(f"task-{i}", "agent-a", bundle(),
                                 lambda dec: None).action)
        self.assertEqual(sorted(results), ["full"] * 8)
        self.assertEqual(query(
            self.ledger, "SELECT COUNT(*) FROM context_deliveries"),
            [(8,)])

    def test_concurrent_plans_on_legacy_do_not_migrate_or_error(self):
        make_legacy(self.ledger)
        before = sha(self.ledger)
        results = self._run_threads(lambda i: ContextDeduper(
            self.ledger).plan("task-1", "agent-a", bundle()).action)
        self.assertEqual(results, ["reference"] * 8)
        self.assertEqual(sha(self.ledger), before)
        self.assertEqual(tables(self.ledger), {"context_deliveries"})

    def test_multiprocess_same_task_deliver_sends_exactly_once(self):
        marker = self.dir / "sent.log"
        ctx = multiprocessing.get_context("fork")
        procs = [ctx.Process(target=_mp_deliver,
                             args=(str(self.ledger), str(marker)))
                 for _ in range(4)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=30)
        self.assertEqual([p.exitcode for p in procs], [0, 0, 0, 0])
        lines = marker.read_text().splitlines() \
            if marker.exists() else []
        self.assertEqual(len(lines), 1)
        self.assertEqual(query(
            self.ledger, "SELECT COUNT(*) FROM context_deliveries"),
            [(1,)])

    def test_reader_not_blocked_by_open_write_transaction(self):
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda dec: None)
        conn = sqlite3.connect(self.ledger, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE context_deliveries"
                         " SET delivered_at=delivered_at")
            dec = ContextDeduper(self.ledger).plan(
                "task-1", "agent-a", bundle())
            self.assertEqual(dec.action, "reference")
        finally:
            conn.execute("ROLLBACK")
            conn.close()


def _mp_deliver(ledger_path, marker_path):
    def send(dec):
        with open(marker_path, "a") as fh:
            fh.write(dec.task_id + "\n")

    ContextDeduper(ledger_path).deliver(
        "task-1", "agent-a", bundle(), send)


# ----------------------------------------------------------------------
class TestCorruptFailClosed(LaneBCase):
    def test_zero_byte_file(self):
        self.ledger.write_bytes(b"")
        self.assert_fail_closed(self.ledger, "ledger_schema_missing")

    def test_garbage_file(self):
        self.ledger.write_bytes(b"not a sqlite database" * 64)
        self.assert_fail_closed(self.ledger, "ledger_unreadable")

    def test_empty_sqlite_no_tables(self):
        conn = sqlite3.connect(self.ledger)
        conn.execute("CREATE TABLE t (x TEXT)")
        conn.execute("DROP TABLE t")
        conn.commit(); conn.close()
        self.assert_fail_closed(self.ledger, "ledger_schema_missing")

    def test_foreign_table_only(self):
        conn = sqlite3.connect(self.ledger)
        conn.execute("CREATE TABLE other (x TEXT)")
        conn.commit(); conn.close()
        self.assert_fail_closed(self.ledger, "ledger_schema_missing")

    def test_extra_table_alongside_current(self):
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda dec: None)
        conn = sqlite3.connect(self.ledger)
        conn.execute("CREATE TABLE extra (x TEXT)")
        conn.commit(); conn.close()
        self.assert_fail_closed(self.ledger, "ledger_schema_missing")

    def test_future_schema_extra_columns_fail_closed(self):
        # Forward incompatibility is explicit: a newer schema with
        # added columns is unidentified, never silently read.
        for ddl in (
                "ALTER TABLE context_deliveries ADD COLUMN future TEXT",
                "ALTER TABLE context_delivery_attempts"
                " ADD COLUMN future TEXT"):
            with self.subTest(ddl=ddl):
                path = self.dir / f"future-{abs(hash(ddl))}.sqlite3"
                ContextDeduper(path).deliver(
                    "task-1", "agent-a", bundle(), lambda dec: None)
                conn = sqlite3.connect(path)
                conn.execute(ddl)
                conn.commit(); conn.close()
                self.assert_fail_closed(path, "ledger_schema_missing")

    def test_schema_deviations_fail_closed(self):
        cases = {
            "missing_column": (
                "CREATE TABLE context_deliveries ("
                " task_id TEXT NOT NULL, agent_id TEXT NOT NULL,"
                " context_revision TEXT NOT NULL,"
                " fingerprint TEXT NOT NULL,"
                " section_hashes_json TEXT NOT NULL,"
                " record_checksum TEXT NOT NULL,"
                " PRIMARY KEY (task_id, agent_id, context_revision))"),
            "wrong_type": LEGACY_DDL.replace(
                "fingerprint TEXT", "fingerprint BLOB"),
            "nullable_column": LEGACY_DDL.replace(
                "fingerprint TEXT NOT NULL", "fingerprint TEXT"),
            "column_order_swapped": (
                "CREATE TABLE context_deliveries ("
                " agent_id TEXT NOT NULL, task_id TEXT NOT NULL,"
                " context_revision TEXT NOT NULL,"
                " fingerprint TEXT NOT NULL,"
                " section_hashes_json TEXT NOT NULL,"
                " record_checksum TEXT NOT NULL,"
                " delivered_at TEXT NOT NULL,"
                " PRIMARY KEY (task_id, agent_id, context_revision))"),
            "default_value": LEGACY_DDL.replace(
                "delivered_at TEXT NOT NULL",
                "delivered_at TEXT NOT NULL DEFAULT 'x'"),
        }
        for name, ddl in cases.items():
            with self.subTest(case=name):
                path = self.dir / f"{name}.sqlite3"
                conn = sqlite3.connect(path)
                conn.execute(ddl)
                conn.commit(); conn.close()
                self.assert_fail_closed(path, "ledger_schema_missing")

    def test_extra_trigger_or_view_fails_closed(self):
        for name, ddl in (
                ("trigger",
                 "CREATE TRIGGER trg AFTER INSERT"
                 " ON context_deliveries BEGIN SELECT 1; END"),
                ("view", "CREATE VIEW v AS"
                         " SELECT * FROM context_deliveries")):
            with self.subTest(case=name):
                path = self.dir / f"{name}.sqlite3"
                ContextDeduper(path).deliver(
                    "task-1", "agent-a", bundle(), lambda dec: None)
                conn = sqlite3.connect(path)
                conn.execute(ddl)
                conn.commit(); conn.close()
                self.assert_fail_closed(path, "ledger_schema_missing")

    def _tamper(self, sql, args=()):
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda dec: None)
        conn = sqlite3.connect(self.ledger)
        conn.execute(sql, args)
        conn.commit(); conn.close()

    def test_checksum_tamper_fails_closed(self):
        self._tamper("UPDATE context_deliveries"
                     " SET record_checksum=?", ("0" * 64,))
        self.assert_fail_closed(self.ledger, "record_hash_mismatch")

    def test_fingerprint_tamper_fails_closed(self):
        self._tamper("UPDATE context_deliveries SET fingerprint=?",
                     ("a" * 64,))
        self.assert_fail_closed(self.ledger, "record_hash_mismatch")

    def test_malformed_section_hashes_fail_closed(self):
        self._tamper("UPDATE context_deliveries"
                     " SET section_hashes_json='not json'")
        self.assert_fail_closed(self.ledger, "record_malformed")

    def test_truncated_valid_db_fails_closed(self):
        ContextDeduper(self.ledger).deliver(
            "task-1", "agent-a", bundle(), lambda dec: None)
        data = self.ledger.read_bytes()
        self.assertGreater(len(data), 1024)
        self.ledger.write_bytes(data[:512])
        self.assert_fail_closed(self.ledger)  # unreadable or missing

    def test_corrupt_garbage_discard_cannot_repair(self):
        self.ledger.write_bytes(b"garbage" * 256)
        before = sha(self.ledger)
        with self.assertRaises(LedgerCorruptError):
            ContextDeduper(self.ledger).discard_untrusted_history(
                "task-1", "agent-a", operator_confirmed=True)
        self.assertEqual(sha(self.ledger), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
