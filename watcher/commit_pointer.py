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
* Already ``committed`` with all identity fields matching the arguments
  -> print ``already``, exit 0, no new commit (idempotent).
* ``replied`` with task_id / delivery_sha / review_round / run_id /
  result_ref / review_commit_sha all matching -> check the working tree
  is clean (dirty -> error, never force), check out origin/master
  (detached, so a local master branch is never clobbered), rewrite only
  ``status`` -> ``committed`` and ``updated_at`` -> current UTC
  (RFC3339 ``Z``), commit only that file with message
  ``committed(<task_id>): r<review_round> run <run_id>``, push
  ``HEAD:master``, print ``committed``.
* Push rejected (non-fast-forward): fetch and re-verify from scratch,
  up to 3 attempts total.  If a concurrent writer already committed the
  same identity, that re-verification prints ``already``.
* Identity mismatch, unexpected status, missing/invalid pointer, dirty
  working tree, a failed full authoritative v1.1 validation of the old
  pointer (``validate_pointer()``: a proof-less ``replied`` pointer, e.g.
  missing/misbound ``submission`` UI evidence, is refused), a failed
  validation of the proposed committed pointer, or a failed
  replied->committed ``validate_transition`` check -> non-zero exit,
  repository untouched.  The validator is loaded from
  ``validate_pointer.py`` next to this module first, else
  ``../channel/validate_pointer.py``; if it cannot be loaded the
  committer fails closed (non-zero exit) -- validation is never skipped.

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


def _validate_pointer_candidates() -> list[Path]:
    """Where the authoritative ``validate_pointer.py`` may live, in order:
    a deployment copy next to this module first, then the repo layout
    ``../channel/validate_pointer.py``."""
    here = Path(__file__).resolve().parent
    return [here / "validate_pointer.py",
            here.parent / "channel" / "validate_pointer.py"]


def _load_validator() -> tuple[Callable[..., list], Callable[..., list]]:
    """Load (validate_pointer, validate_transition) from the authoritative
    module, or raise CommitPointerError.  Fail closed: a missing/broken
    validator never downgrades to skipping validation."""
    problems: list[str] = []
    for candidate in _validate_pointer_candidates():
        if not candidate.is_file():
            problems.append(f"{candidate}: not found")
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                "amos_validate_pointer_commit", candidate)
            if spec is None or spec.loader is None:
                problems.append(f"{candidate}: no loader")
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        except Exception as exc:
            problems.append(f"{candidate}: {type(exc).__name__}: {exc}")
            continue
        validate_pointer = getattr(module, "validate_pointer", None)
        validate_transition = getattr(module, "validate_transition", None)
        if callable(validate_pointer) and callable(validate_transition):
            return validate_pointer, validate_transition
        problems.append(
            f"{candidate}: missing callable validate_pointer/"
            "validate_transition")
    raise CommitPointerError(
        "authoritative validator unavailable (fail closed, not committing): "
        + ("; ".join(problems) or "no candidates"))


def _format_validation_errors(errors: Any) -> str:
    if not isinstance(errors, (list, tuple)):
        raise CommitPointerError(
            f"validator returned {type(errors).__name__}, not a list "
            "(fail closed, not committing)")
    return "; ".join(
        f"{e.get('field', '?')}: {e.get('message', e.get('code', e))}"
        if isinstance(e, dict) else str(e)
        for e in errors)


def _run_validator(what: str, fn: Callable[..., list], *args: Any) -> None:
    """Run one authoritative check; any error/refusal -> CommitPointerError."""
    try:
        errors = fn(*args)
    except CommitPointerError:
        raise
    except Exception as exc:
        raise CommitPointerError(
            f"{what} validator raised {type(exc).__name__}: {exc} "
            "(fail closed, not committing)") from exc
    if errors:
        raise CommitPointerError(
            f"{what} rejected by authoritative validator: "
            + _format_validation_errors(errors))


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


def _read_origin_pointer(repo_dir: str | Path, rel_path: str) -> dict[str, Any]:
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
    return pointer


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
    validate_transition: Optional[Callable[..., list]] = None,
    validate_pointer: Optional[Callable[..., list]] = None,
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
    if validate_pointer is None or validate_transition is None:
        # Fail closed: load failure raises before any fetch/commit.
        loaded_pointer, loaded_transition = _load_validator()
        if validate_pointer is None:
            validate_pointer = loaded_pointer
        if validate_transition is None:
            validate_transition = loaded_transition
    if not callable(validate_pointer) or not callable(validate_transition):
        raise CommitPointerError(
            "injected validator is not callable (fail closed, not committing)")

    last_push_error = ""
    for _attempt in range(1, MAX_ATTEMPTS + 1):
        _git(repo, "fetch", "origin", BRANCH)
        pointer = _read_origin_pointer(repo, rel_path)
        mismatches = _identity_mismatches(pointer, expected)
        if mismatches:
            raise CommitPointerError(
                f"identity mismatch on {rel_path}: {', '.join(mismatches)}")
        # F3: independently full-validate the old pointer as fetched from
        # origin/master (incl. its submission UI proof for replied /
        # committed) -- never trust that readback already checked it.
        _run_validator(f"old pointer {rel_path}", validate_pointer, pointer)
        status = pointer.get("status")
        if status == "committed":
            return "already"
        if status != "replied":
            raise CommitPointerError(
                f"pointer status is {status!r}, expected 'replied': {rel_path}")

        updated = deepcopy(pointer)
        updated["status"] = "committed"
        updated["updated_at"] = _utc_now_rfc3339(now_fn)
        _run_validator("proposed committed pointer",
                       validate_pointer, updated)
        _run_validator("replied->committed transition",
                       validate_transition, pointer, updated)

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
        target.write_text(
            json.dumps(updated, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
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
