#!/usr/bin/env python3
"""Committer for watcher/readback_auto.py: mark one inbox pointer committed.

Contract (the readback poller's idempotent committer, via --commit-cmd):

    python3 watcher/commit_pointer.py --repo-dir <local deliveries clone> \
        --task-id {task_id} --delivery-sha {delivery_sha} \
        --review-round {review_round} --run-id {run_id} \
        --result-ref {result_ref} --review-commit-sha {review_commit_sha}

Behaviour, per attempt (max 3, re-verifying after every fetch):

* ``git fetch origin master``; origin/master is the source of truth for
  ``chatgpt-inbox/<task_id>.json``.
* The authoritative v1.1 validator (channel/validate_pointer.py) is
  mandatory: if it cannot be loaded, or lacks ``validate_pointer`` /
  ``validate_transition``, the committer fails closed (non-zero exit,
  nothing pushed) -- validation is never optional (F3).
* Already ``committed`` with all identity fields matching the arguments
  *and* the complete pointer passing full v1.1 validation plus the
  explicit submitted/ui_confirmed proof binding -> print ``already``,
  exit 0, no new commit (idempotent).  A proof-less committed pointer
  is refused, not rubber-stamped.
* ``replied`` with task_id / delivery_sha / review_round / run_id /
  result_ref / review_commit_sha all matching, the complete old pointer
  passing the same full validation + proof binding, and the proposed
  ``replied -> committed`` pointer passing full validation and
  ``validate_transition`` -> check the working tree
  is clean (dirty -> error, never force), check out origin/master
  (detached, so a local master branch is never clobbered), rewrite only
  ``status`` -> ``committed`` and ``updated_at`` -> current UTC
  (RFC3339 ``Z``), commit only that file with message
  ``committed(<task_id>): r<review_round> run <run_id>``, push
  ``HEAD:master``, print ``committed``.
* Push rejected (non-fast-forward): fetch and re-verify from scratch,
  up to 3 attempts total.  If a concurrent writer already committed the
  same identity, that re-verification prints ``already``.
* Identity mismatch, unexpected status, missing/invalid pointer
  (including missing/malformed/wrong-run/wrong-kind/bad-time submission
  evidence), dirty working tree, or a failed replied->committed
  transition check -> non-zero exit, repository untouched.

Stdlib + git CLI only.  No credential is read, printed, or written here;
push authentication is whatever the clone's origin already uses.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

INBOX_DIR = "chatgpt-inbox"
BRANCH = "master"
MAX_ATTEMPTS = 3
TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
IDENTITY_FIELDS = ("task_id", "delivery_sha", "review_round", "run_id",
                   "result_ref", "review_commit_sha")


class CommitPointerError(Exception):
    """Refusal / failure: non-zero exit, no commit made by this call."""


def _git(repo_dir: str | Path, *args: str,
         check: bool = True) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    proc = subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True, text=True, timeout=300, env=env)
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()[:500]
        raise CommitPointerError(
            f"git {' '.join(args[:2])} failed ({proc.returncode}): {detail}")
    return proc


class ValidatorUnavailable(Exception):
    """Authoritative validator missing/broken: fail closed, push nothing."""


def _load_authoritative_validator() -> Any:
    """Load channel/validate_pointer.py (../channel/ relative to this
    file, or alongside it).  Raise ValidatorUnavailable if it cannot be
    located, imported, or lacks validate_pointer/validate_transition:
    the transition check is never optional (F3)."""
    here = Path(__file__).resolve().parent
    problems: list[str] = []
    for candidate in (here.parent / "channel" / "validate_pointer.py",
                      here / "validate_pointer.py"):
        if not candidate.is_file():
            problems.append(f"not found: {candidate}")
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                "amos_validate_pointer", candidate)
            if spec is None or spec.loader is None:
                problems.append(f"no loader for {candidate}")
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as exc:  # broken validator == no validator
            problems.append(f"{candidate}: {type(exc).__name__}: {exc}")
            continue
        if (callable(getattr(module, "validate_pointer", None))
                and callable(getattr(module, "validate_transition", None))):
            return module
        problems.append(
            f"{candidate}: validate_pointer/validate_transition missing")
    raise ValidatorUnavailable("; ".join(problems)[:500])


_EVIDENCE_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


def _submission_proof_problems(
    pointer: dict[str, Any], *, expected_status: str
) -> list[str]:
    """Explicit F3 binding, checked on top of the full v1.1 validator
    (defense in depth; keep in sync with watcher/readback_auto.py)."""
    problems: list[str] = []
    if pointer.get("schema_version") != "1.1":
        problems.append("schema_version_invalid")
    if pointer.get("status") != expected_status:
        problems.append(
            f"status_invalid:{str(pointer.get('status'))[:32]}")
    attempt = pointer.get("attempt")
    if (not isinstance(attempt, int) or isinstance(attempt, bool)
            or not (1 <= attempt <= 5)):
        problems.append("attempt_invalid")
    submission = pointer.get("submission")
    if not isinstance(submission, dict):
        problems.append("submission_missing_or_malformed")
        return problems
    if submission.get("phase") != "submitted":
        problems.append(
            f"submission_phase_invalid:{str(submission.get('phase'))[:32]}")
    run_id = pointer.get("run_id")
    if not run_id or submission.get("attempt_id") != run_id:
        problems.append("submission_attempt_id_mismatch")
    evidence = submission.get("evidence")
    if not isinstance(evidence, dict):
        problems.append("submission_evidence_missing_or_malformed")
        return problems
    if evidence.get("kind") != "ui_confirmed":
        problems.append(
            f"submission_evidence_kind_invalid:"
            f"{str(evidence.get('kind'))[:32]}")
    at = evidence.get("at")
    parsed_at = None
    if isinstance(at, str) and _EVIDENCE_TS_RE.match(at):
        try:
            parsed_at = datetime.fromisoformat(at.replace("Z", "+00:00"))
        except ValueError:
            parsed_at = None
    if parsed_at is None:
        problems.append("submission_evidence_at_invalid")
    detail = evidence.get("detail")
    if (not isinstance(detail, str) or not detail.strip()
            or len(detail) > 2000):
        problems.append("submission_evidence_detail_invalid")
    return problems


def _validate_pointer_or_refuse(
    validator: Any,
    pointer: dict[str, Any],
    *,
    raw_bytes: bytes,
    expected_status: str,
    now: datetime,
    what: str,
) -> None:
    """Full v1.1 validation + explicit proof binding, or refuse.

    A validator that raises/returns junk is a fail-closed refusal, not
    a pass."""
    try:
        errors = validator.validate_pointer(
            pointer, raw_bytes=raw_bytes, now=now)
    except Exception as exc:
        raise CommitPointerError(
            "authoritative pointer validator failed "
            f"(fail closed, nothing pushed): {type(exc).__name__}: {exc}"
        ) from exc
    if not isinstance(errors, list):
        raise CommitPointerError(
            "authoritative pointer validator returned "
            f"{type(errors).__name__}, not a list "
            "(fail closed, nothing pushed)")
    problems: list[str] = []
    for error in errors[:20]:
        if isinstance(error, dict):
            problems.append(
                f"{error.get('code', 'SCHEMA_INVALID')}:"
                f"{error.get('field', '$')}:"
                f"{str(error.get('message', ''))[:160]}")
        else:
            problems.append(str(error)[:160])
    for problem in _submission_proof_problems(
            pointer, expected_status=expected_status):
        if problem not in problems:
            problems.append(problem)
    if problems:
        raise CommitPointerError(
            f"invalid {what} pointer (refusing to commit): "
            + "; ".join(problems))


def _identity_mismatches(pointer: dict[str, Any],
                         expected: dict[str, Any]) -> list[str]:
    bad = []
    for field in IDENTITY_FIELDS:
        actual = pointer.get(field)
        if field == "review_round":
            try:
                ok = int(actual) == int(expected[field])  # type: ignore[arg-type]
            except (TypeError, ValueError):
                ok = False
        else:
            ok = actual == expected[field]
        if not ok:
            bad.append(field)
    return bad


def _read_origin_pointer(
    repo_dir: str | Path, rel_path: str
) -> tuple[dict[str, Any], bytes]:
    proc = _git(repo_dir, "show", f"origin/{BRANCH}:{rel_path}", check=False)
    if proc.returncode != 0:
        raise CommitPointerError(
            f"pointer not found on origin/{BRANCH}: {rel_path}")
    try:
        pointer = json.loads(proc.stdout)
    except ValueError as exc:
        raise CommitPointerError(f"pointer is not valid JSON: {rel_path}") from exc
    if not isinstance(pointer, dict):
        raise CommitPointerError(f"pointer is not a JSON object: {rel_path}")
    return pointer, proc.stdout.encode("utf-8")


def _utc_now_rfc3339(now_fn: Callable[[], datetime]) -> str:
    return now_fn().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def commit_pointer(
    repo_dir: str | Path,
    *,
    task_id: str,
    delivery_sha: str,
    review_round: int,
    run_id: str,
    result_ref: str,
    review_commit_sha: str,
    now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> str:
    """Mark the pointer committed; return "committed" or "already".

    Raise CommitPointerError on any refusal/failure (nothing pushed)."""
    if not TASK_ID_RE.match(task_id) or ".." in task_id:
        raise CommitPointerError(f"invalid task_id: {task_id!r}")
    repo = Path(repo_dir).expanduser()
    if not repo.is_dir():
        raise CommitPointerError(f"repo dir does not exist: {repo}")
    rel_path = f"{INBOX_DIR}/{task_id}.json"
    expected = {
        "task_id": task_id,
        "delivery_sha": delivery_sha,
        "review_round": int(review_round),
        "run_id": run_id,
        "result_ref": result_ref,
        "review_commit_sha": review_commit_sha,
    }
    # F3: mandatory authoritative validator, loaded before touching the
    # repo; any load failure fails closed with nothing pushed.
    try:
        validator = _load_authoritative_validator()
    except Exception as exc:
        raise CommitPointerError(
            "authoritative pointer validator unavailable "
            f"(fail closed, nothing pushed): {type(exc).__name__}: {exc}"
        ) from exc

    last_push_error = ""
    for _attempt in range(1, MAX_ATTEMPTS + 1):
        _git(repo, "fetch", "origin", BRANCH)
        pointer, raw_pointer = _read_origin_pointer(repo, rel_path)
        mismatches = _identity_mismatches(pointer, expected)
        if mismatches:
            raise CommitPointerError(
                f"identity mismatch on {rel_path}: {', '.join(mismatches)}")
        status = pointer.get("status")
        if status == "committed":
            # "already" acknowledges a commit: only for a complete,
            # proof-bearing committed pointer.
            _validate_pointer_or_refuse(
                validator, pointer, raw_bytes=raw_pointer,
                expected_status="committed", now=now_fn(),
                what="already-committed")
            return "already"
        if status != "replied":
            raise CommitPointerError(
                f"pointer status is {status!r}, expected 'replied': {rel_path}")

        # Independently validate the complete old pointer (full v1.1 +
        # explicit submitted/ui_confirmed binding) before proposing
        # anything; the readback gate having passed proves nothing here.
        _validate_pointer_or_refuse(
            validator, pointer, raw_bytes=raw_pointer,
            expected_status="replied", now=now_fn(), what="replied")

        updated = deepcopy(pointer)
        updated["status"] = "committed"
        updated["updated_at"] = _utc_now_rfc3339(now_fn)
        serialized = (json.dumps(updated, ensure_ascii=False, indent=2)
                      + "\n")
        _validate_pointer_or_refuse(
            validator, updated,
            raw_bytes=serialized.encode("utf-8"),
            expected_status="committed", now=now_fn(),
            what="proposed committed")
        try:
            errors = validator.validate_transition(pointer, updated)
        except Exception as exc:
            raise CommitPointerError(
                "authoritative transition validator failed "
                f"(fail closed, nothing pushed): "
                f"{type(exc).__name__}: {exc}") from exc
        if not isinstance(errors, list):
            raise CommitPointerError(
                "authoritative transition validator returned "
                f"{type(errors).__name__}, not a list "
                "(fail closed, nothing pushed)")
        if errors:
            raise CommitPointerError(
                "replied->committed transition rejected: "
                + "; ".join(str(e.get("message", e))
                            if isinstance(e, dict) else str(e)
                            for e in errors))

        dirty = _git(repo, "status", "--porcelain").stdout.strip()
        if dirty:
            raise CommitPointerError(
                "working tree is not clean; refusing to switch: "
                + dirty.splitlines()[0])
        _git(repo, "checkout", "--detach", f"origin/{BRANCH}")

        # Re-verify what is actually in the working tree before editing.
        target = repo / rel_path
        try:
            on_disk = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CommitPointerError(f"cannot read {rel_path}: {exc}") from exc
        if not isinstance(on_disk, dict) or on_disk != pointer:
            raise CommitPointerError(
                f"working-tree pointer differs from origin/{BRANCH}: {rel_path}")
        target.write_text(serialized, encoding="utf-8")
        _git(repo, "add", "--", rel_path)
        message = f"committed({task_id}): r{expected['review_round']} run {run_id}"
        commit_args = []
        if not _git(repo, "config", "user.email", check=False).stdout.strip():
            commit_args += ["-c", "user.name=amos-readback",
                            "-c", "user.email=amos-readback@localhost"]
        _git(repo, *commit_args, "commit", "-m", message, "--", rel_path)

        push = _git(repo, "push", "origin", f"HEAD:{BRANCH}", check=False)
        if push.returncode == 0:
            return "committed"
        # Non-fast-forward (or any push failure): loop fetches and
        # re-verifies from origin/master before trying again.
        last_push_error = (push.stderr or push.stdout).strip()[:500]

    raise CommitPointerError(
        f"push failed after {MAX_ATTEMPTS} attempts: {last_push_error}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Mark one chatgpt-inbox pointer committed (idempotent)")
    p.add_argument("--repo-dir", required=True,
                   help="local clone of the deliveries repo")
    p.add_argument("--task-id", required=True)
    p.add_argument("--delivery-sha", required=True)
    p.add_argument("--review-round", required=True, type=int)
    p.add_argument("--run-id", required=True)
    p.add_argument("--result-ref", required=True)
    p.add_argument("--review-commit-sha", required=True)
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = commit_pointer(
            args.repo_dir,
            task_id=args.task_id,
            delivery_sha=args.delivery_sha,
            review_round=args.review_round,
            run_id=args.run_id,
            result_ref=args.result_ref,
            review_commit_sha=args.review_commit_sha,
        )
    except CommitPointerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
