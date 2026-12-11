#!/usr/bin/env python3
"""AMOS zero-cost E2E lane 2: automatic Muse read-back confirmation.

Protocol implemented here (stdlib only):

* A pointer in ``replied`` status carries
  ``result_ref = REVIEWS/<task_id>-r<review_round>-<run_id>.md`` and
  ``review_commit_sha`` (40 hex).
* The result file header contains, one per line (``key: value`` or
  ``key=value``): ``task_id``, ``delivery_sha``, ``review_round``,
  ``run_id``, ``verdict`` and ``next_action``.
  ``verdict`` must be one of PASS / REVISE / NEEDS REVISION / FAIL / BLOCKED.
* Before anything else, the complete pointer must pass the authoritative
  v1.1 validator (channel/validate_pointer.py ``validate_pointer``) plus
  the explicit submission-proof binding: ``submission.phase ==
  "submitted"``, ``submission.attempt_id == run_id``,
  ``submission.evidence.kind == "ui_confirmed"``, a valid RFC3339-UTC
  evidence timestamp, non-empty bounded evidence detail, and a legal
  attempt/status/schema combination.  A result file alone does not prove
  UI submission.  If the validator cannot be loaded (or raises), the
  poller fails closed: ``pending_retry``, committer never called, never
  committed, retried once the validator is back.  An invalid pointer is
  a terminal ``result_mismatch``.
* ``committed`` is marked only after Muse re-reads and verifies all of:
  review_commit_sha exists and is an ancestor of master, result_ref exists
  at that SHA, the four header identifiers (task_id / delivery_sha /
  review_round / run_id) match the pointer item-for-item, the verdict is in
  the enum, and next_action is present.
* Any verification failure is terminal: ledger outcome ``result_mismatch``
  (the protocol's failed + RESULT_MISMATCH), the committer is never called,
  it is never auto-retried and never becomes committed for that
  (task_id, delivery_sha, review_round, run_id, result_ref,
  review_commit_sha) key.  A corrected reply must arrive under a new
  review_commit_sha / result_ref, which is a new ledger key.
* Network failures are *not* terminal: outcome ``pending_retry``, poll state
  ``offline``, retried on the next poll.
* Committer failures are *not* terminal either: outcome ``commit_error``
  with a persisted attempt counter.  The committer contract is idempotent:
  if the pointer is already committed it returns ``"already"`` instead of
  committing again, so a crash between commit and ledger write is safe.
* A ``replied`` pointer older than 24h that is still uncommitted raises the
  ``replied_over_24h`` / ``alert_24h`` flag in the status JSON; its state is
  not changed by the alert.
* Without a committer (CLI: no ``--commit-cmd``) the poller is dry-run: it
  validates and records ``validated_dry_run`` but never marks committed.
  A later run *with* a committer re-processes a ``validated_dry_run`` row
  and can upgrade it to ``committed``.

Pointer source convention for the GitHub implementation: ``list_pointers``
enumerates the inbox directory (default ``chatgpt-inbox/`` on the branch),
one pointer per ``<task_id>.json`` file, each a complete v1.1 pointer
object (see channel/validate_pointer.py REQUIRED_FIELDS; strict, no
unknown fields).  ``updated_at`` (RFC3339 UTC) doubles as the replied-at
timestamp for the 24h alert.  A missing inbox directory (404) means no pointers; a single
file with bad JSON or a non-object document is skipped; any other HTTP /
network error is NetworkUnavailable (offline, retried next poll).
Integration can subclass / inject any other ReadbackSource without
touching the poller.  The committer side is watcher/commit_pointer.py.

The preferred production source is GitReadbackSource (git protocol
against an existing local clone): unauthenticated GitHub REST is
limited to 60 requests/hour/IP, which a 30-60s poll would exhaust,
while ``git fetch`` has no such quota.  GitHubReadbackSource remains
as a fallback.
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

VERDICTS = {"PASS", "REVISE", "NEEDS REVISION", "FAIL", "BLOCKED"}
TERMINAL_OUTCOMES = {"committed", "result_mismatch"}
SHA40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
ALERT_AGE_S = 24 * 3600


class NetworkUnavailable(Exception):
    """Transient source/network failure: retry next poll, never terminal."""


class ResultMissing(Exception):
    """result_ref does not exist at review_commit_sha: terminal mismatch."""


class CommitError(Exception):
    """Committer failed: retryable, not terminal."""


# --------------------------------------------------------------------------
# Source abstraction
# --------------------------------------------------------------------------

class ReadbackSource(ABC):
    @abstractmethod
    def list_pointers(self) -> list[dict[str, Any]]:
        """Return pointer dicts (see module docstring for the shape)."""

    @abstractmethod
    def fetch_result(self, review_commit_sha: str, result_ref: str) -> str:
        """Return result file text at exactly review_commit_sha.

        Raise ResultMissing if absent there, NetworkUnavailable on
        transient/network errors.
        """

    @abstractmethod
    def is_ancestor(self, sha: str) -> bool:
        """True iff sha exists and is an ancestor of master (or identical).

        Raise NetworkUnavailable on transient/network errors.
        """


class GitHubReadbackSource(ReadbackSource):
    """GitHub REST implementation (urllib only).

    * list_pointers: GET /repos/{owner}/{repo}/contents/{inbox_dir}
      ?ref={branch}, then GET each ``*.json`` entry's contents and
      base64-decode it into a pointer dict.  Directory 404 -> [];
      a file with bad JSON / non-dict JSON / undecodable content is
      skipped; non-JSON entries are ignored.
    * fetch_result: GET /repos/{owner}/{repo}/contents/{result_ref}
      ?ref={review_commit_sha}  (404 -> ResultMissing)
    * is_ancestor: GET /repos/{owner}/{repo}/compare/{sha}...{branch}
      status ``ahead``/``identical`` means branch is ahead of / equal to
      sha, i.e. sha is an ancestor.  404 (unknown sha) -> False.
    * Any other HTTP error / URLError / timeout -> NetworkUnavailable.

    The legacy ``pointers_path`` keyword (single pointers.json document)
    is rejected with TypeError rather than silently mapped: it named a
    file, ``inbox_dir`` names a directory, so a mapping would read the
    wrong place.  Pass ``inbox_dir=`` instead.
    """

    def __init__(
        self,
        owner: str,
        repo: str,
        *,
        branch: str = "master",
        inbox_dir: str = "chatgpt-inbox",
        token: Optional[str] = None,
        api_base: str = "https://api.github.com",
        timeout: float = 30.0,
        opener: Optional[Callable[..., Any]] = None,
        **kwargs: Any,
    ) -> None:
        if kwargs:
            if "pointers_path" in kwargs:
                raise TypeError(
                    "pointers_path is no longer supported; pointers live "
                    "one per file in an inbox directory, pass inbox_dir= "
                    "(default 'chatgpt-inbox')")
            raise TypeError(
                f"unexpected keyword argument(s): {', '.join(sorted(kwargs))}")
        self.owner = owner
        self.repo = repo
        self.branch = branch
        self.inbox_dir = inbox_dir.strip("/")
        self.token = token
        self.api_base = api_base.rstrip("/")
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen

    # -- low level ---------------------------------------------------------
    def _get_json(self, path: str, *, not_found: str = "network") -> Any:
        url = f"{self.api_base}{path}"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "amos-readback-auto",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with self._opener(req, timeout=self.timeout) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and not_found == "missing":
                raise ResultMissing(f"404 {path}") from exc
            if exc.code == 404 and not_found == "none":
                return None
            raise NetworkUnavailable(f"HTTP {exc.code} {path}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise NetworkUnavailable(f"{type(exc).__name__}: {exc}") from exc
        try:
            return json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise NetworkUnavailable(f"bad JSON from {path}") from exc

    @staticmethod
    def _quote_path(path: str) -> str:
        return "/".join(urllib.parse.quote(seg, safe="")
                        for seg in path.split("/") if seg)

    def _contents_text(self, path: str, ref: str, *, not_found: str) -> Optional[str]:
        quoted = self._quote_path(path)
        q = urllib.parse.urlencode({"ref": ref})
        data = self._get_json(
            f"/repos/{self.owner}/{self.repo}/contents/{quoted}?{q}",
            not_found=not_found,
        )
        if data is None:
            return None
        if not isinstance(data, dict) or data.get("type") != "file":
            if not_found == "missing":
                raise ResultMissing(f"not a file: {path}@{ref}")
            return None
        content = data.get("content") or ""
        if data.get("encoding") == "base64":
            try:
                return base64.b64decode("".join(content.split())).decode("utf-8")
            except (ValueError, UnicodeDecodeError) as exc:
                raise NetworkUnavailable(f"undecodable content {path}@{ref}") from exc
        return content

    # -- ReadbackSource ----------------------------------------------------
    def list_pointers(self) -> list[dict[str, Any]]:
        q = urllib.parse.urlencode({"ref": self.branch})
        entries = self._get_json(
            f"/repos/{self.owner}/{self.repo}/contents/"
            f"{self._quote_path(self.inbox_dir)}?{q}",
            not_found="none",
        )
        if entries is None:  # inbox directory does not exist yet
            return []
        if not isinstance(entries, list):
            raise NetworkUnavailable(
                f"inbox listing is not a list: {self.inbox_dir}")
        pointers: list[dict[str, Any]] = []
        for entry in sorted(entries,
                            key=lambda e: str(e.get("name", ""))
                            if isinstance(e, dict) else ""):
            if not isinstance(entry, dict) or entry.get("type") != "file":
                continue
            name = str(entry.get("name") or "")
            if not name.endswith(".json"):
                continue
            path = str(entry.get("path") or f"{self.inbox_dir}/{name}")
            # not_found="network": a listed file vanishing / any HTTP
            # error is transient (offline), never silently dropped.
            data = self._get_json(
                f"/repos/{self.owner}/{self.repo}/contents/"
                f"{self._quote_path(path)}?{q}",
                not_found="network",
            )
            pointer = self._decode_pointer_file(data)
            if pointer is not None:
                pointers.append(pointer)
        return pointers

    @staticmethod
    def _decode_pointer_file(data: Any) -> Optional[dict[str, Any]]:
        """Decode one contents-API file payload; None = skip this file
        (not a file, undecodable content, bad JSON, or non-dict JSON)."""
        if not isinstance(data, dict) or data.get("type") != "file":
            return None
        content = data.get("content") or ""
        if data.get("encoding") == "base64":
            try:
                text = base64.b64decode(
                    "".join(str(content).split()), validate=True
                ).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                return None
        else:
            text = str(content)
        try:
            pointer = json.loads(text)
        except ValueError:
            return None
        return pointer if isinstance(pointer, dict) else None

    def fetch_result(self, review_commit_sha: str, result_ref: str) -> str:
        text = self._contents_text(result_ref, review_commit_sha, not_found="missing")
        assert text is not None  # "missing" raises instead of returning None
        return text

    def is_ancestor(self, sha: str) -> bool:
        base = urllib.parse.quote(sha, safe="")
        head = urllib.parse.quote(self.branch, safe="")
        data = self._get_json(
            f"/repos/{self.owner}/{self.repo}/compare/{base}...{head}",
            not_found="none",
        )
        if data is None:  # unknown sha -> does not exist -> not an ancestor
            return False
        return isinstance(data, dict) and data.get("status") in ("ahead", "identical")


_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
GIT_TIMEOUT_SECONDS = 120.0


class GitReadbackSource(ReadbackSource):
    """Git-protocol implementation against an existing local clone.

    ``repo_dir`` is the operator's existing clone of the delivery repo
    (e.g. ``~/workspace/amos-review-deliveries``).  This source only
    ever runs ``git fetch`` plus read-only object queries
    (``ls-tree`` / ``cat-file`` / ``merge-base``): it never checks
    out, merges, or otherwise touches the working tree or the local
    branch, so uncommitted work in that clone is safe.

    * list_pointers: ``git fetch origin`` with an explicit refspec
      updating ``refs/remotes/origin/<branch>`` (so the update does
      not depend on the clone's configured fetch refspec), then
      ``ls-tree -r --name-only origin/<branch> -- <inbox_dir>/`` and
      ``cat-file -p`` each top-level ``*.json``.  A missing inbox
      directory yields ``[]``; bad-JSON / non-object files are
      skipped.  Fetch or git failure -> NetworkUnavailable.
    * fetch_result(sha, path): ``cat-file -p <sha>:<path>``.  Missing
      commit or path (or path is not a blob) -> ResultMissing;
      invalid repo / git failure / timeout -> NetworkUnavailable.
      No fetch here: the poller always lists (and thereby fetches)
      first, and an ancestor commit's blobs arrive with the branch.
    * is_ancestor(sha): ``merge-base --is-ancestor <sha>
      origin/<branch>``.  Unknown sha -> False (terminal mismatch,
      per protocol); missing ``origin/<branch>`` or invalid repo ->
      NetworkUnavailable (never a false terminal verdict).

    All git invocations are argv-only (no shell) with
    ``GIT_TERMINAL_PROMPT=0`` and a timeout.
    """

    def __init__(
        self,
        repo_dir: str | Path,
        branch: str = "master",
        *,
        inbox_dir: str = "chatgpt-inbox",
        timeout: float = GIT_TIMEOUT_SECONDS,
    ) -> None:
        if not repo_dir:
            raise ValueError("repo_dir is required")
        if (not isinstance(branch, str) or not _BRANCH_RE.match(branch)
                or ".." in branch or "//" in branch
                or branch.endswith(("/", ".", ".lock"))):
            raise ValueError(f"invalid branch name: {branch!r}")
        self.repo_dir = Path(repo_dir)
        self.branch = branch
        self.inbox_dir = inbox_dir.strip("/")
        self.timeout = timeout

    # -- git plumbing -------------------------------------------------------
    def _run_git(self, args: list[str]) -> tuple[int, bytes, bytes]:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
        try:
            proc = subprocess.run(
                ["git", "-C", str(self.repo_dir), *args],
                capture_output=True, timeout=self.timeout, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise NetworkUnavailable(
                f"git {args[0] if args else ''} failed to run: {exc}"
            ) from exc
        return proc.returncode, proc.stdout, proc.stderr

    def _git(self, *args: str) -> bytes:
        rc, stdout, stderr = self._run_git(list(args))
        if rc != 0:
            detail = stderr.decode("utf-8", "replace").strip()
            raise NetworkUnavailable(
                f"git {' '.join(args[:3])} exited {rc}: {detail[-500:]}")
        return stdout

    def _require_repo(self) -> None:
        # Distinguish "not a usable repo" (transient/setup, retry)
        # from "object does not exist" (terminal) before any query
        # whose failure would otherwise be read as the latter.
        self._git("rev-parse", "--git-dir")

    @staticmethod
    def _check_ref_arg(value: str, what: str) -> str:
        if (not isinstance(value, str) or not value
                or value.startswith("-")
                or any(c.isspace() or ord(c) < 0x20 for c in value)):
            raise ValueError(f"invalid {what}: {value!r}")
        return value

    # -- ReadbackSource -----------------------------------------------------
    def list_pointers(self) -> list[dict[str, Any]]:
        self._require_repo()
        self._git(
            "fetch", "origin",
            f"+refs/heads/{self.branch}:refs/remotes/origin/{self.branch}")
        head = f"origin/{self.branch}"
        raw = self._git("ls-tree", "-r", "--name-only", "-z", head,
                        "--", f"{self.inbox_dir}/")
        pointers: list[dict[str, Any]] = []
        prefix = f"{self.inbox_dir}/"
        for path in sorted(raw.decode("utf-8", "replace").split("\0")):
            if not path.startswith(prefix) or not path.endswith(".json"):
                continue
            if "/" in path[len(prefix):]:
                continue  # pointers live at the inbox top level
            blob = self._git("cat-file", "-p", f"{head}:{path}")
            try:
                pointer = json.loads(blob.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue  # bad pointer file: skip, never block the rest
            if isinstance(pointer, dict):
                pointers.append(pointer)
        return pointers

    def fetch_result(self, review_commit_sha: str, result_ref: str) -> str:
        sha = self._check_ref_arg(review_commit_sha, "review_commit_sha")
        if (not isinstance(result_ref, str) or not result_ref
                or result_ref.startswith(("-", "/"))):
            raise ValueError(f"invalid result_ref: {result_ref!r}")
        self._require_repo()
        rc, stdout, _ = self._run_git(
            ["cat-file", "-t", f"{sha}:{result_ref}"])
        if rc != 0 or stdout.decode("utf-8", "replace").strip() != "blob":
            raise ResultMissing(f"{result_ref}@{sha}")
        blob = self._git("cat-file", "-p", f"{sha}:{result_ref}")
        try:
            return blob.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise NetworkUnavailable(
                f"undecodable content {result_ref}@{sha}") from exc

    def is_ancestor(self, sha: str) -> bool:
        sha = self._check_ref_arg(sha, "sha")
        self._require_repo()
        # A missing remote-tracking branch is a setup/network problem,
        # not evidence against the pointer: never report False for it.
        rc, _, _ = self._run_git(
            ["rev-parse", "--verify", "--quiet",
             f"origin/{self.branch}^{{commit}}"])
        if rc != 0:
            raise NetworkUnavailable(
                f"origin/{self.branch} not present in {self.repo_dir}")
        rc, _, _ = self._run_git(
            ["cat-file", "-e", f"{sha}^{{commit}}"])
        if rc != 0:
            return False  # unknown sha: not an ancestor
        rc, _, stderr = self._run_git(
            ["merge-base", "--is-ancestor", sha, f"origin/{self.branch}"])
        if rc == 0:
            return True
        if rc == 1:
            return False
        detail = stderr.decode("utf-8", "replace").strip()
        raise NetworkUnavailable(
            f"git merge-base exited {rc}: {detail[-500:]}")


# --------------------------------------------------------------------------
# Header parsing / validation
# --------------------------------------------------------------------------

_HEADER_KEYS = {"task_id", "delivery_sha", "review_round", "run_id",
                "verdict", "next_action"}


def parse_result_header(text: str) -> tuple[dict[str, str], list[str]]:
    """Parse the fixed header from the first lines of a result file.

    Returns (fields, problems).  Only the first 12 lines are considered so a
    verdict mentioned in the body cannot fill a missing header field.
    """
    fields: dict[str, str] = {}
    problems: list[str] = []
    for raw in text.splitlines()[:12]:
        line = raw.strip().strip("`").lstrip("#-* ").strip()
        m = re.match(r"^([A-Za-z][A-Za-z0-9 _-]*)\s*[:=]\s*(.*?)\s*$", line)
        if not m:
            continue
        key = re.sub(r"[ -]+", "_", m.group(1).strip().lower())
        if key not in _HEADER_KEYS:
            continue
        value = m.group(2).strip().strip("`").strip().strip('"').strip("'")
        if key in fields and fields[key] != value:
            problems.append(f"duplicate_header_field:{key}")
        else:
            fields[key] = value
    return fields, problems


def _norm_verdict(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().upper())


def validate_pointer_against_header(
    pointer: dict[str, Any], header: dict[str, str]
) -> list[str]:
    """Return mismatch detail codes; empty list means header fully matches."""
    problems: list[str] = []
    for key in ("task_id", "delivery_sha", "review_round", "run_id",
                "verdict", "next_action"):
        if not header.get(key):
            problems.append(f"missing_header_field:{key}")
    if problems:
        # Still report identifier mismatches for fields that are present.
        pass
    if header.get("task_id") and header["task_id"] != str(pointer.get("task_id", "")):
        problems.append("task_id_mismatch")
    if header.get("delivery_sha") and (
        header["delivery_sha"].lower() != str(pointer.get("delivery_sha", "")).lower()
    ):
        problems.append("delivery_sha_mismatch")
    if header.get("run_id") and header["run_id"] != str(pointer.get("run_id", "")):
        problems.append("run_id_mismatch")
    if header.get("review_round"):
        try:
            if int(header["review_round"]) != int(pointer.get("review_round")):  # type: ignore[arg-type]
                problems.append("review_round_mismatch")
        except (TypeError, ValueError):
            problems.append("review_round_mismatch")
    if header.get("verdict") and _norm_verdict(header["verdict"]) not in VERDICTS:
        problems.append(f"verdict_invalid:{_norm_verdict(header['verdict'])}")
    return problems


def pointer_shape_problems(pointer: dict[str, Any]) -> list[str]:
    """Validate the pointer itself before any network read."""
    problems: list[str] = []
    for key in ("task_id", "delivery_sha", "run_id", "result_ref",
                "review_commit_sha"):
        if not str(pointer.get(key) or "").strip():
            problems.append(f"missing_pointer_field:{key}")
    try:
        review_round = int(pointer.get("review_round"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        problems.append("missing_pointer_field:review_round")
        review_round = None
    sha = str(pointer.get("review_commit_sha") or "")
    if sha and not SHA40_RE.match(sha):
        problems.append("review_commit_sha_invalid")
    if not problems and review_round is not None:
        expected_ref = (
            f"REVIEWS/{pointer['task_id']}-r{review_round}-{pointer['run_id']}.md"
        )
        if str(pointer["result_ref"]) != expected_ref:
            problems.append("result_ref_mismatch")
    return problems


class ValidatorUnavailable(Exception):
    """Authoritative validator missing/broken: fail closed, retry later."""


def _load_authoritative_validator() -> Any:
    """Load channel/validate_pointer.py (../channel/ relative to this
    file, or alongside it).  Raise ValidatorUnavailable if it cannot be
    located, imported, or lacks validate_pointer -- never fall back to
    the local shape checks alone (F3)."""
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
        if callable(getattr(module, "validate_pointer", None)):
            return module
        problems.append(f"{candidate}: validate_pointer missing")
    raise ValidatorUnavailable("; ".join(problems)[:500])


_EVIDENCE_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


def submission_proof_problems(
    pointer: dict[str, Any], *, expected_status: str = "replied"
) -> list[str]:
    """Explicit F3 binding, checked on top of the full v1.1 validator
    (defense in depth; keep in sync with watcher/commit_pointer.py)."""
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


def authoritative_pointer_problems(
    validator: Any, pointer: dict[str, Any], *, now_epoch: float
) -> list[str]:
    """Full v1.1 validation + explicit proof binding.

    Raise ValidatorUnavailable if the validator itself fails or returns
    junk: a broken validator must never read as "pointer valid"."""
    raw = json.dumps(pointer, ensure_ascii=False,
                     sort_keys=True).encode("utf-8")
    try:
        errors = validator.validate_pointer(
            pointer, raw_bytes=raw,
            now=datetime.fromtimestamp(now_epoch, timezone.utc))
    except Exception as exc:
        raise ValidatorUnavailable(
            f"validate_pointer raised {type(exc).__name__}: {exc}") from exc
    if not isinstance(errors, list):
        raise ValidatorUnavailable(
            f"validate_pointer returned {type(errors).__name__}, not a list")
    problems: list[str] = []
    for error in errors[:20]:
        if isinstance(error, dict):
            problems.append(
                f"{error.get('code', 'SCHEMA_INVALID')}:"
                f"{error.get('field', '$')}")
        else:
            problems.append(str(error)[:120])
    for problem in submission_proof_problems(pointer):
        if problem not in problems:
            problems.append(problem)
    return problems


def parse_replied_at(pointer: dict[str, Any]) -> Optional[float]:
    raw = pointer.get("replied_at", pointer.get("updated_at", pointer.get("at")))
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    try:
        return float(text)
    except ValueError:
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


# --------------------------------------------------------------------------
# Poller
# --------------------------------------------------------------------------

@dataclass
class PollSummary:
    examined: int = 0
    committed: int = 0
    already_committed: int = 0
    mismatches: int = 0
    dry_run_validated: int = 0
    pending_retry: int = 0
    commit_errors: int = 0
    skipped_committed: int = 0
    skipped_terminal: int = 0
    offline: bool = False
    details: list[dict[str, Any]] = field(default_factory=list)
    status: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "examined": self.examined,
            "committed": self.committed,
            "already_committed": self.already_committed,
            "mismatches": self.mismatches,
            "dry_run_validated": self.dry_run_validated,
            "pending_retry": self.pending_retry,
            "commit_errors": self.commit_errors,
            "skipped_committed": self.skipped_committed,
            "skipped_terminal": self.skipped_terminal,
            "offline": self.offline,
            "details": self.details,
            "status": self.status,
        }


# Committer contract: callable(pointer_dict) -> "committed" | "already" | None
# Must be idempotent: an already-committed pointer returns "already" and must
# not create a second commit.  Raise (any exception) on failure to retry.
Committer = Callable[[dict[str, Any]], Optional[str]]


class ReadbackPoller:
    def __init__(
        self,
        source: ReadbackSource,
        state_db: str | Path,
        *,
        committer: Optional[Committer] = None,
        status_path: Optional[str | Path] = None,
        now_fn: Callable[[], float] = time.time,
    ) -> None:
        self.source = source
        self.state_db = str(state_db)
        self.committer = committer  # None => dry-run
        self.status_path = Path(status_path) if status_path else None
        self.now_fn = now_fn
        # F3: authoritative validator is mandatory.  Load failure is
        # remembered, not raised here, so polling/status still work;
        # _process fails closed (pending_retry, never commit) until a
        # poller is constructed with the validator available again.
        try:
            self._validator: Optional[Any] = _load_authoritative_validator()
            self._validator_error = ""
        except Exception as exc:
            self._validator = None
            self._validator_error = f"{type(exc).__name__}: {exc}"[:500]
        self._init_db()

    # -- ledger ------------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.state_db)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        parent = Path(self.state_db).expanduser().parent
        if str(parent):
            parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS readbacks (
                    task_id TEXT NOT NULL,
                    delivery_sha TEXT NOT NULL,
                    review_round INTEGER NOT NULL,
                    run_id TEXT NOT NULL DEFAULT '',
                    result_ref TEXT NOT NULL DEFAULT '',
                    review_commit_sha TEXT NOT NULL DEFAULT '',
                    verdict TEXT,
                    outcome TEXT NOT NULL,
                    detail TEXT NOT NULL DEFAULT '',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    replied_at TEXT,
                    at TEXT NOT NULL,
                    UNIQUE (task_id, delivery_sha, review_round, run_id,
                            result_ref, review_commit_sha)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_readbacks_outcome "
                "ON readbacks(outcome)"
            )

    @staticmethod
    def _key(pointer: dict[str, Any]) -> tuple[Any, ...]:
        try:
            review_round = int(pointer.get("review_round"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            review_round = -1
        return (
            str(pointer.get("task_id") or ""),
            str(pointer.get("delivery_sha") or ""),
            review_round,
            str(pointer.get("run_id") or ""),
            str(pointer.get("result_ref") or ""),
            str(pointer.get("review_commit_sha") or ""),
        )

    def _ledger_row(self, pointer: dict[str, Any]) -> Optional[sqlite3.Row]:
        with self._connect() as conn:
            return conn.execute(
                "SELECT * FROM readbacks WHERE task_id=? AND delivery_sha=? "
                "AND review_round=? AND run_id=? AND result_ref=? "
                "AND review_commit_sha=?",
                self._key(pointer),
            ).fetchone()

    def _record(
        self,
        pointer: dict[str, Any],
        outcome: str,
        *,
        verdict: Optional[str] = None,
        detail: str = "",
        increment_attempts: bool = False,
    ) -> None:
        key = self._key(pointer)
        now_iso = datetime.fromtimestamp(self.now_fn(), timezone.utc).isoformat()
        replied = pointer.get("replied_at", pointer.get("updated_at"))
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO readbacks
                    (task_id, delivery_sha, review_round, run_id, result_ref,
                     review_commit_sha, verdict, outcome, detail, attempts,
                     replied_at, at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (task_id, delivery_sha, review_round, run_id,
                             result_ref, review_commit_sha)
                DO UPDATE SET
                    verdict = COALESCE(excluded.verdict, readbacks.verdict),
                    outcome = excluded.outcome,
                    detail = excluded.detail,
                    attempts = readbacks.attempts + ?,
                    replied_at = COALESCE(excluded.replied_at,
                                           readbacks.replied_at),
                    at = excluded.at
                """,
                (*key, verdict, outcome, detail,
                 1 if increment_attempts else 0,
                 None if replied is None else str(replied), now_iso,
                 1 if increment_attempts else 0),
            )

    def _totals(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT outcome, COUNT(*) AS n FROM readbacks GROUP BY outcome"
            ).fetchall()
        return {r["outcome"]: r["n"] for r in rows}

    # -- status ------------------------------------------------------------
    def _write_status(self, status: dict[str, Any]) -> None:
        if not self.status_path:
            return
        self.status_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.status_path.with_suffix(self.status_path.suffix + ".tmp")
        tmp.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        tmp.replace(self.status_path)

    def _build_status(
        self,
        *,
        state: str,
        pointers: list[dict[str, Any]],
        summary: PollSummary,
    ) -> dict[str, Any]:
        now = self.now_fn()
        totals = self._totals()
        oldest_age: Optional[float] = None
        for pointer in pointers:
            if str(pointer.get("status") or "") != "replied":
                continue
            row = self._ledger_row(pointer)
            if row is not None and row["outcome"] == "committed":
                continue
            replied_at = parse_replied_at(pointer)
            if replied_at is None:
                continue
            age = max(0.0, now - replied_at)
            oldest_age = age if oldest_age is None else max(oldest_age, age)
        over_24h = bool(oldest_age is not None and oldest_age > ALERT_AGE_S)
        status = {
            "last_poll_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "state": state,
            "dry_run": self.committer is None,
            "committed_total": totals.get("committed", 0),
            "mismatch_total": totals.get("result_mismatch", 0),
            "validated_dry_run_total": totals.get("validated_dry_run", 0),
            "pending_retry_total": totals.get("pending_retry", 0)
            + totals.get("commit_error", 0)
            + totals.get("commit_pending", 0),
            "oldest_replied_age_s": (
                None if oldest_age is None else round(oldest_age, 3)
            ),
            "replied_over_24h": over_24h,
            "alert_24h": over_24h,
            "last_poll": {
                "examined": summary.examined,
                "committed": summary.committed,
                "mismatches": summary.mismatches,
                "pending_retry": summary.pending_retry,
                "commit_errors": summary.commit_errors,
                "offline": summary.offline,
            },
        }
        self._write_status(status)
        return status

    # -- main poll ---------------------------------------------------------
    def poll_once(self) -> PollSummary:
        summary = PollSummary()
        try:
            pointers = self.source.list_pointers()
        except NetworkUnavailable as exc:
            summary.offline = True
            summary.pending_retry += 1
            summary.details.append(
                {"outcome": "pending_retry", "detail": f"list_pointers:{exc}"}
            )
            summary.status = self._build_status(
                state="offline", pointers=[], summary=summary
            )
            return summary

        for pointer in pointers:
            status_value = str(pointer.get("status") or "")
            if status_value == "committed":
                summary.skipped_committed += 1
                continue
            if status_value != "replied":
                continue
            summary.examined += 1
            self._process(pointer, summary)

        if summary.offline:
            state = "offline"
        elif summary.pending_retry or summary.commit_errors:
            state = "pending_retry"
        else:
            state = "ok"
        summary.status = self._build_status(
            state=state, pointers=pointers, summary=summary
        )
        return summary

    def _process(self, pointer: dict[str, Any], summary: PollSummary) -> None:
        task_id = str(pointer.get("task_id") or "")
        row = self._ledger_row(pointer)
        if row is not None:
            outcome = row["outcome"]
            if outcome in TERMINAL_OUTCOMES:
                summary.skipped_terminal += 1
                summary.details.append(
                    {"task_id": task_id, "outcome": outcome,
                     "detail": "skipped_terminal", "attempts": row["attempts"]}
                )
                return
            if outcome == "validated_dry_run" and self.committer is None:
                summary.skipped_terminal += 1
                summary.details.append(
                    {"task_id": task_id, "outcome": outcome,
                     "detail": "skipped_dry_run_validated"}
                )
                return
            # pending_retry / commit_error / commit_pending /
            # validated_dry_run-with-committer: fall through and retry.

        def mismatch(problems: list[str], verdict: Optional[str] = None) -> None:
            detail = ";".join(problems)
            self._record(pointer, "result_mismatch",
                         verdict=verdict, detail=detail)
            summary.mismatches += 1
            summary.details.append(
                {"task_id": task_id, "outcome": "result_mismatch",
                 "detail": detail, "verdict": verdict}
            )

        def pending(detail: str, *, offline: bool = True) -> None:
            self._record(pointer, "pending_retry", detail=detail)
            summary.pending_retry += 1
            summary.offline = summary.offline or offline
            summary.details.append(
                {"task_id": task_id, "outcome": "pending_retry",
                 "detail": detail}
            )

        # 1. Pointer shape (incl. 40-hex review_commit_sha, result_ref form).
        problems = pointer_shape_problems(pointer)
        if problems:
            mismatch(problems)
            return

        # 1b. F3: full authoritative v1.1 validation + explicit
        # submitted/ui_confirmed proof binding, before any network read
        # or committer call.  Validator unavailable/broken fails closed
        # as retryable pending (our deployment problem, not the
        # pointer's); an invalid pointer is terminal result_mismatch.
        if self._validator is None:
            pending(f"validator_unavailable:{self._validator_error}",
                    offline=False)
            return
        try:
            problems = authoritative_pointer_problems(
                self._validator, pointer, now_epoch=self.now_fn())
        except ValidatorUnavailable as exc:
            pending(f"validator_unavailable:{exc}", offline=False)
            return
        if problems:
            mismatch([f"pointer_invalid:{p}" for p in problems])
            return

        sha = str(pointer["review_commit_sha"])
        result_ref = str(pointer["result_ref"])

        # 2. review_commit_sha exists and is an ancestor of master.
        try:
            ancestor = self.source.is_ancestor(sha)
        except NetworkUnavailable as exc:
            pending(f"is_ancestor_network_unavailable:{exc}")
            return
        if not ancestor:
            mismatch(["review_commit_sha_not_ancestor"])
            return

        # 3. result_ref exists at that SHA.
        try:
            text = self.source.fetch_result(sha, result_ref)
        except ResultMissing:
            mismatch(["result_missing"])
            return
        except NetworkUnavailable as exc:
            pending(f"fetch_result_network_unavailable:{exc}")
            return

        # 4. Header: three identifiers + review_round + verdict + next_action.
        header, parse_problems = parse_result_header(text)
        verdict = _norm_verdict(header["verdict"]) if header.get("verdict") else None
        problems = parse_problems + validate_pointer_against_header(pointer, header)
        if problems:
            mismatch(problems, verdict=verdict)
            return

        # 5. All verified: dry-run records only; real run commits.
        if self.committer is None:
            self._record(pointer, "validated_dry_run", verdict=verdict,
                         detail="validated_no_commit_cmd")
            summary.dry_run_validated += 1
            summary.details.append(
                {"task_id": task_id, "outcome": "validated_dry_run",
                 "verdict": verdict}
            )
            return

        # Persist the attempt *before* calling the committer: if we crash
        # after the commit but before the ledger write, the next poll calls
        # the idempotent committer again and it returns "already".
        self._record(pointer, "commit_pending", verdict=verdict,
                     detail="committer_attempt", increment_attempts=True)
        enriched = dict(pointer)
        enriched["verdict"] = verdict
        enriched["next_action"] = header.get("next_action", "")
        try:
            result = self.committer(enriched)
        except Exception as exc:  # committer contract: any raise = retryable
            self._record(pointer, "commit_error", verdict=verdict,
                         detail=f"{type(exc).__name__}:{exc}")
            summary.commit_errors += 1
            summary.pending_retry += 1
            summary.details.append(
                {"task_id": task_id, "outcome": "commit_error",
                 "detail": f"{type(exc).__name__}:{exc}"}
            )
            return
        self._record(pointer, "committed", verdict=verdict,
                     detail="already_committed" if result == "already"
                     else "committed")
        if result == "already":
            summary.already_committed += 1
        summary.committed += 1
        summary.details.append(
            {"task_id": task_id, "outcome": "committed", "verdict": verdict,
             "committer_result": result or "committed"}
        )


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def make_commit_cmd_committer(template: str) -> Committer:
    """Build a committer from a shell command template.

    Placeholders {task_id} {delivery_sha} {review_round} {run_id}
    {result_ref} {review_commit_sha} {verdict} {next_action} are replaced
    with shell-quoted values.  The command itself must be idempotent
    (already-committed pointer -> exit 0 without a second commit); that is
    the integration-side contract this poller relies on for crash safety.
    """
    def committer(pointer: dict[str, Any]) -> str:
        values = {
            name: shlex.quote(str(pointer.get(name, "")))
            for name in ("task_id", "delivery_sha", "review_round", "run_id",
                         "result_ref", "review_commit_sha", "verdict",
                         "next_action")
        }
        cmd = template
        for name, value in values.items():
            cmd = cmd.replace("{" + name + "}", value)
        proc = subprocess.run(cmd, shell=True, capture_output=True,
                              text=True, timeout=600)
        if proc.returncode != 0:
            raise CommitError(
                f"commit-cmd exit {proc.returncode}: "
                f"{(proc.stderr or proc.stdout).strip()[:500]}"
            )
        return "already" if "already" in proc.stdout.lower() else "committed"

    return committer


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Muse automatic read-back confirmation poller")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true",
                      help="poll once and exit (default)")
    mode.add_argument("--loop", action="store_true", help="poll forever")
    p.add_argument("--interval", type=float, default=60.0,
                   help="loop interval seconds (default 60)")
    p.add_argument("--owner", default=None,
                   help="GitHub repo owner (REST source; alternative "
                        "to --git-repo-dir)")
    p.add_argument("--repo", default=None,
                   help="GitHub repo name (REST source; alternative "
                        "to --git-repo-dir)")
    p.add_argument("--git-repo-dir", default=None,
                   help="existing local clone for the git-protocol "
                        "source (preferred: no REST rate limit); "
                        "only fetch + object reads, working tree "
                        "is never touched")
    p.add_argument("--branch", default="master")
    p.add_argument("--inbox-dir", default="chatgpt-inbox",
                   help="repo directory holding one <task_id>.json "
                        "pointer file per task")
    p.add_argument("--token-env", default="GITHUB_TOKEN",
                   help="env var holding an optional GitHub token")
    p.add_argument("--state-db", default="readback_state.db")
    p.add_argument("--status", default="readback_status.json",
                   help="status JSON output path")
    p.add_argument("--commit-cmd", default=None,
                   help="idempotent commit command template; placeholders "
                        "{task_id} {delivery_sha} {review_round} {run_id} "
                        "{result_ref} {review_commit_sha}. "
                        "Omit for dry-run (validate + ledger only).")
    return p


def main(argv: Optional[list[str]] = None, *,
         source: Optional[ReadbackSource] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if source is None:
        if args.git_repo_dir:
            source = GitReadbackSource(
                args.git_repo_dir, branch=args.branch,
                inbox_dir=args.inbox_dir)
        elif args.owner and args.repo:
            source = GitHubReadbackSource(
                args.owner, args.repo, branch=args.branch,
                inbox_dir=args.inbox_dir,
                token=os.environ.get(args.token_env) or None,
            )
        else:
            parser.error(
                "give either --git-repo-dir or --owner/--repo")
    committer = (make_commit_cmd_committer(args.commit_cmd)
                 if args.commit_cmd else None)
    poller = ReadbackPoller(source, args.state_db, committer=committer,
                            status_path=args.status)
    while True:
        summary = poller.poll_once()
        print(json.dumps(summary.to_dict(), ensure_ascii=False))
        sys.stdout.flush()
        if not args.loop:
            if summary.mismatches:
                return 2
            if summary.offline or summary.pending_retry or summary.commit_errors:
                return 3
            return 0
        try:
            time.sleep(max(1.0, args.interval))
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
