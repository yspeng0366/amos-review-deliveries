#!/usr/bin/env python3
"""Resident watcher: auto-discover fixed-SHA review pointers and dispatch once.

Lane 1 of the AMOS zero-cost E2E. This module is the *discovery* layer that
sits in front of the existing manual single-task runner (``runner_p2.py``,
which does claim -> submission_started -> submitted -> replied -> done with
its own ledger de-duplication). It does not submit anything itself; it finds
new pointers, records them in a local SQLite discovery ledger, and hands each
new executable pointer to an injected ``dispatch`` callable exactly once.

Pointer protocol v1.1 (as specified for this lane):

* Pointers live at ``chatgpt-inbox/<task_id>.json`` in the delivery repo.
* Fields: ``schema_version``, ``task_id``, ``delivery_sha`` (40 hex),
  ``review_round``, ``artifact_refs``, ``requested_at``, ``updated_at``,
  ``status`` (pending|claimed|submitted|replied|committed|failed),
  ``run_id``, ``result_ref``, ``review_commit_sha``, ``attempt``,
  ``submission``, ``last_error``.
* De-duplication key: ``(task_id, delivery_sha, review_round)``.
* Poll interval <= 60s; pointers are processed serially in ``requested_at``
  ascending order.
* Only a ``pending`` pointer whose key has never been seen may EXECUTE.

Safety invariants implemented here:

* **Ledger before dispatch.** A new pointer is written to the discovery
  ledger *before* ``dispatch`` is called. If dispatch raises, the row stays
  with ``outcome=dispatch_error:...`` and the pointer is never auto-resent;
  recovery is decided at the runner-ledger layer, not by blind resend.
  This also means skipped pointers (non-pending / decide != EXECUTE /
  dry-run) are ledgered and will not execute later under the same key:
  re-issuing work requires a new key (new ``delivery_sha`` or
  ``review_round``). That is the fail-closed reading of "only pending and
  never-seen may EXECUTE".
* **Offline is atomic.** If fetching the head SHA or the pointer list fails
  with :class:`NetworkUnavailable`, the whole poll is ``state=offline``,
  the ledger is untouched, nothing is dispatched, and the next poll retries.
  Because the GitHub source fetches *all* pointers before returning, a
  mid-list network failure can never cause a partial dispatch round.
* **Authoritative decide by default.** With no injected ``decide``
  callback, the watcher uses :func:`authoritative_decide`, which delegates
  to ``channel/validate_pointer.py``'s ``decide_action(pointer, seen_keys)``
  (a same-directory deployment copy of ``validate_pointer.py`` wins over
  ``../channel/``), passing the discovery ledger's already-seen keys as
  ``seen_keys``. If the authoritative module cannot be located or loaded,
  the adapter fails closed with SKIP -- it never falls back to the legacy
  simplified rule (:func:`default_decide`, kept for tests/reference only).
* **Dry-run is explicit.** With no dispatch callable / no
  ``--dispatch-cmd`` / no ``--runner-path`` the watcher only discovers and
  ledgers (``action=dry_run``) and says so in its status/CLI output. Use a
  separate state DB for dry-run exploration, since dry-run rows count as
  "seen" (see above).

Pure standard library. No credentials are used for GitHub reads. The
preferred production source is :class:`GitPointerSource` (git protocol
via a local bare clone): unauthenticated GitHub REST is limited to
60 requests/hour/IP, which a 30-60s poll would exhaust, while
``git fetch`` has no such quota. :class:`GitHubPointerSource` remains
as a fallback.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

__all__ = [
    "NetworkUnavailable",
    "PointerSource",
    "GitHubPointerSource",
    "GitPointerSource",
    "ResidentWatcher",
    "authoritative_decide",
    "build_pointer_text",
    "default_decide",
    "make_run_id",
    "make_runner_dispatch",
    "main",
]

_HEX40 = re.compile(r"^[0-9a-fA-F]{40}$")
_UNSAFE_RUN_ID = re.compile(r"[^A-Za-z0-9._-]+")
_USER_AGENT = "amos-zero-cost-watcher/1.0 (+stdlib urllib)"
MAX_POLL_INTERVAL = 60.0
RUN_ID_MAX_LEN = 64


class NetworkUnavailable(Exception):
    """Raised by a PointerSource when the pointer set cannot be fetched."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# Pointer sources
# ---------------------------------------------------------------------------


class PointerSource(ABC):
    """Abstract source of fixed-SHA pointers."""

    @abstractmethod
    def head_sha(self) -> str:
        """Return the current head commit SHA of the pointer branch."""

    @abstractmethod
    def list_pointers(self) -> list[tuple[str, dict]]:
        """Return ``[(path, pointer_dict), ...]`` read at a fixed head SHA.

        Implementations must fetch the complete set or raise
        :class:`NetworkUnavailable`; returning a partial set would break
        the watcher's offline-atomicity invariant.
        """


class GitHubPointerSource(PointerSource):
    """Read pointers from a public GitHub repo without credentials.

    * ``head_sha()``: ``GET api.github.com/repos/<owner>/<repo>/branches/<branch>``
    * ``list_pointers()``: ``GET .../contents/chatgpt-inbox?ref=<branch>`` to
      list ``.json`` files, then each pointer is read from
      ``raw.githubusercontent.com/<owner>/<repo>/<head_sha>/<path>`` so the
      content is pinned to the fixed head SHA, never to a moving branch.

    A 404 on the inbox directory means "no pointers yet" and yields ``[]``.
    Every other network/HTTP/parse failure of the listing or head lookup
    raises :class:`NetworkUnavailable`. An individual pointer file that is
    not a JSON object is skipped (fail-closed: it can never EXECUTE, and one
    malformed file must not block the rest of the inbox).
    """

    def __init__(
        self,
        owner: str,
        repo: str,
        branch: str = "master",
        timeout: float = 15.0,
        opener: Optional[Callable[..., Any]] = None,
    ) -> None:
        if not owner or not repo:
            raise ValueError("owner and repo are required")
        self.owner = owner
        self.repo = repo
        self.branch = branch
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen
        self._cached_head: Optional[str] = None

    # -- HTTP plumbing -----------------------------------------------------

    def _get(self, url: str, accept: str) -> bytes:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": _USER_AGENT, "Accept": accept},
            method="GET",
        )
        try:
            with self._opener(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            # Re-raise 404 distinctly so callers can treat a missing inbox
            # as empty; everything else is "offline" for this poll.
            if exc.code == 404:
                raise
            raise NetworkUnavailable(f"HTTP {exc.code} for {url}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise NetworkUnavailable(f"network error for {url}: {exc}") from exc

    def _get_json(self, url: str) -> Any:
        raw = self._get(url, "application/vnd.github+json")
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise NetworkUnavailable(f"invalid JSON from {url}") from exc

    # -- PointerSource ------------------------------------------------------

    def head_sha(self) -> str:
        branch = urllib.parse.quote(self.branch, safe="")
        url = (
            f"https://api.github.com/repos/{self.owner}/{self.repo}"
            f"/branches/{branch}"
        )
        try:
            payload = self._get_json(url)
        except urllib.error.HTTPError as exc:  # 404: repo/branch missing
            raise NetworkUnavailable(f"HTTP {exc.code} for {url}") from exc
        sha = None
        if isinstance(payload, dict):
            commit = payload.get("commit")
            if isinstance(commit, dict):
                sha = commit.get("sha")
        if not isinstance(sha, str) or not _HEX40.match(sha):
            raise NetworkUnavailable(f"no valid head SHA from {url}")
        self._cached_head = sha
        return sha

    def list_pointers(self) -> list[tuple[str, dict]]:
        head = self._cached_head or self.head_sha()
        try:
            ref = urllib.parse.quote(self.branch, safe="")
            list_url = (
                f"https://api.github.com/repos/{self.owner}/{self.repo}"
                f"/contents/chatgpt-inbox?ref={ref}"
            )
            try:
                listing = self._get_json(list_url)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    return []  # inbox does not exist yet: no pointers
                raise NetworkUnavailable(
                    f"HTTP {exc.code} for {list_url}"
                ) from exc
            if not isinstance(listing, list):
                raise NetworkUnavailable(f"unexpected listing from {list_url}")

            pointers: list[tuple[str, dict]] = []
            for entry in listing:
                if not isinstance(entry, dict):
                    continue
                path = entry.get("path")
                name = entry.get("name")
                if entry.get("type") not in (None, "file"):
                    continue
                if not isinstance(path, str) or not isinstance(name, str):
                    continue
                if not name.endswith(".json"):
                    continue
                raw_url = (
                    f"https://raw.githubusercontent.com/{self.owner}/"
                    f"{self.repo}/{head}/"
                    f"{urllib.parse.quote(path, safe='/')}"
                )
                try:
                    raw = self._get(raw_url, "application/json")
                except urllib.error.HTTPError as exc:
                    raise NetworkUnavailable(
                        f"HTTP {exc.code} for {raw_url}"
                    ) from exc
                try:
                    pointer = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue  # malformed pointer: fail-closed skip
                if isinstance(pointer, dict):
                    pointers.append((path, pointer))
            return pointers
        finally:
            # Force the next list_pointers() to re-resolve the head instead
            # of silently reusing a stale fixed SHA.
            self._cached_head = None


_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
GIT_TIMEOUT_SECONDS = 120.0


def _validate_branch(branch: str) -> str:
    if (not isinstance(branch, str) or not _BRANCH_RE.match(branch)
            or ".." in branch or "//" in branch
            or branch.endswith(("/", ".", ".lock"))):
        raise ValueError(f"invalid branch name: {branch!r}")
    return branch


class GitPointerSource(PointerSource):
    """Read pointers over the git protocol via a local bare clone.

    ``git_dir`` is a dedicated bare clone of ``url`` (created with a
    plain ``git clone --bare`` on first use; no partial-clone filter,
    since ``cat-file`` needs the blobs and the repo is small). Each
    poll fetches ``branch`` and reads the pointer files from the
    fetched head commit's tree, so content is pinned to a fixed SHA
    exactly like the GitHub source -- but without the unauthenticated
    REST rate limit (60/hour/IP) that a 30-60s poll would exhaust.

    * ``head_sha()``: ensure clone, ``git fetch origin <branch>``,
      ``rev-parse FETCH_HEAD`` (a bare clone has no
      ``origin/<branch>`` remote-tracking ref).
    * ``list_pointers()``: ``ls-tree -r --name-only <head> --
      chatgpt-inbox/``, keep top-level ``*.json`` (the pointer
      protocol places pointers at ``chatgpt-inbox/<task_id>.json``),
      ``cat-file -p <head>:<path>`` each and parse. A missing inbox
      directory yields ``[]``; a pointer file that is not a JSON
      object is skipped (fail-closed, same as the GitHub source).
    * Any clone/fetch/git command failure, timeout, or missing git
      binary raises :class:`NetworkUnavailable` (whole poll offline,
      retried next poll; never a partial pointer set).

    All git invocations are argv-only (no shell) with
    ``GIT_TERMINAL_PROMPT=0`` and a timeout, so a credential prompt
    can never hang the resident loop.
    """

    def __init__(
        self,
        url: str,
        git_dir: str | Path,
        branch: str = "master",
        timeout: float = GIT_TIMEOUT_SECONDS,
    ) -> None:
        if not url or not isinstance(url, str) or url.startswith("-") \
                or "::" in url.split("/", 1)[0]:
            # Leading '-' would be parsed as a git option; 'ext::'-style
            # transport syntax would run an arbitrary command.
            raise ValueError("a valid git url is required")
        if not git_dir:
            raise ValueError("git_dir is required")
        self.url = url
        self.git_dir = Path(git_dir)
        self.branch = _validate_branch(branch)
        self.timeout = timeout
        self._cached_head: Optional[str] = None

    # -- git plumbing -------------------------------------------------------

    def _run_git(self, args: list[str]) -> bytes:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
        try:
            proc = subprocess.run(
                ["git", *args], capture_output=True,
                timeout=self.timeout, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise NetworkUnavailable(
                f"git {args[0] if args else ''} failed to run: {exc}"
            ) from exc
        if proc.returncode != 0:
            detail = proc.stderr.decode("utf-8", "replace").strip()
            # Never echo a credential-bearing URL into status/logs.
            detail = detail.replace(self.url, "<git-url>")
            raise NetworkUnavailable(
                f"git {' '.join(args[:3])} exited {proc.returncode}: "
                f"{detail[-500:]}")
        return proc.stdout

    def _git(self, *args: str) -> bytes:
        return self._run_git(["-C", str(self.git_dir), *args])

    def _is_repo(self) -> bool:
        if not self.git_dir.is_dir():
            return False
        try:
            self._git("rev-parse", "--git-dir")
        except NetworkUnavailable:
            return False
        return True

    def _ensure_clone(self) -> None:
        if self._is_repo():
            # The configured URL is authoritative: if the operator
            # changed --git-url, point origin at the new location
            # instead of silently fetching the old one forever.
            try:
                current = self._git(
                    "remote", "get-url", "origin").decode(
                        "utf-8", "replace").strip()
            except NetworkUnavailable:
                self._git("remote", "add", "origin", self.url)
            else:
                if current != self.url:
                    self._git("remote", "set-url", "origin", self.url)
            return
        existed_before = self.git_dir.exists()
        self.git_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._run_git(["clone", "--bare", "--", self.url,
                           str(self.git_dir)])
        except NetworkUnavailable:
            if not existed_before and self.git_dir.exists():
                # Remove a partial clone we just created so the next
                # poll retries the clone instead of fetching from a
                # broken directory forever.
                shutil.rmtree(self.git_dir, ignore_errors=True)
            raise

    # -- PointerSource ------------------------------------------------------

    def head_sha(self) -> str:
        self._ensure_clone()
        self._git("fetch", "origin", self.branch)
        sha = self._git("rev-parse", "FETCH_HEAD").decode(
            "utf-8", "replace").strip()
        if not _HEX40.match(sha):
            raise NetworkUnavailable(
                f"no valid head SHA from git fetch of {self.branch}")
        self._cached_head = sha
        return sha

    def list_pointers(self) -> list[tuple[str, dict]]:
        try:
            head = self._cached_head or self.head_sha()
            raw = self._git("ls-tree", "-r", "--name-only", "-z", head,
                            "--", "chatgpt-inbox/")
            pointers: list[tuple[str, dict]] = []
            for path in raw.decode("utf-8", "replace").split("\0"):
                if not path.startswith("chatgpt-inbox/") \
                        or not path.endswith(".json"):
                    continue
                if "/" in path[len("chatgpt-inbox/"):]:
                    continue  # pointers live at the inbox top level
                blob = self._git("cat-file", "-p", f"{head}:{path}")
                try:
                    pointer = json.loads(blob.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    continue  # malformed pointer: fail-closed skip
                if isinstance(pointer, dict):
                    pointers.append((path, pointer))
            return pointers
        finally:
            # Force the next list_pointers() to re-fetch instead of
            # silently reusing a stale fixed SHA.
            self._cached_head = None


# ---------------------------------------------------------------------------
# Decide rule (authoritative by default; legacy simplified rule kept for
# tests/reference only)
# ---------------------------------------------------------------------------


def _validate_pointer_candidates() -> list[Path]:
    """Where the authoritative ``validate_pointer.py`` may live, in order:
    a deployment copy next to this module first, then the repo layout
    ``../channel/validate_pointer.py``."""
    here = Path(__file__).resolve().parent
    return [here / "validate_pointer.py",
            here.parent / "channel" / "validate_pointer.py"]


_validate_pointer_cache: dict[tuple[str, ...], Any] = {}


def _load_validate_pointer() -> Any:
    """Load the authoritative module, or return None if unavailable.

    Cached per candidate-path tuple so tests can monkeypatch
    :func:`_validate_pointer_candidates` to simulate a missing module.
    """
    candidates = _validate_pointer_candidates()
    cache_key = tuple(str(p) for p in candidates)
    if cache_key in _validate_pointer_cache:
        return _validate_pointer_cache[cache_key]
    module = None
    for path in candidates:
        if not path.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location(
                "amos_validate_pointer_authoritative", path)
            if spec is None or spec.loader is None:
                continue
            loaded = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(loaded)
        except Exception:  # noqa: BLE001 - unavailable => fail closed
            continue
        if callable(getattr(loaded, "decide_action", None)):
            module = loaded
            break
    _validate_pointer_cache[cache_key] = module
    return module


def authoritative_decide(pointer: dict, seen_keys=()) -> str:
    """Production decide: delegate to ``validate_pointer.decide_action``.

    ``seen_keys`` is the set of ``(task_id, delivery_sha, review_round)``
    keys already claimed/seen (the watcher passes its discovery ledger).
    Returns the authoritative verdict verbatim (``"EXECUTE"`` /
    ``"SKIP_REPLAY"`` / ``"SKIP_NOT_PENDING"`` /
    ``"SKIP_INVALID_OR_UNPROVEN"`` / ``"SKIP_SUBMITTED_HISTORY"``).

    Fail-closed: if ``validate_pointer.py`` cannot be located/loaded, or
    ``decide_action`` raises, return SKIP. This adapter NEVER falls back
    to :func:`default_decide` -- a missing authority must not silently
    downgrade to the legacy simplified rule and let work through.
    """
    module = _load_validate_pointer()
    if module is None:
        return "SKIP:validate_pointer_unavailable"
    try:
        return module.decide_action(pointer, seen_keys)
    except Exception as exc:  # noqa: BLE001 - fail closed, never EXECUTE
        return f"SKIP:validate_pointer_error:{type(exc).__name__}"


def default_decide(pointer: dict) -> str:
    """TEST/REFERENCE ONLY -- not the production default.

    Legacy simplified fail-closed decide: return ``"EXECUTE"`` or
    ``"SKIP:<why>"``. Production code (``ResidentWatcher`` with no
    injected decide, and the CLI) uses :func:`authoritative_decide`
    instead; this function survives only so old tests/reference material
    keep working. Note its not-started proof shape
    (``submission.state``/``not_started_proof``) is NOT the authoritative
    format (``submission.phase``/``attempt_id``/``evidence``) and must not
    be used to gate real submissions.

    Rules:
    * ``status`` must be ``pending``;
    * ``task_id`` non-empty string, ``delivery_sha`` 40 hex,
      ``review_round`` integer >= 0, ``attempt`` integer >= 0
      (missing ``attempt`` counts as 0);
    * ``attempt == 0``: ``submission`` must be absent/None or already in a
      ``not_started`` state -- a started/submitted/unknown submission state
      is never re-executed;
    * ``attempt >= 1``: a *complete* not-started proof is required, i.e.
      ``submission == {"state": "not_started", "not_started_proof":
      {"attempt": <same attempt>, "verified_at": <non-empty>,
      "evidence_ref": <non-empty>}}``. Anything less is SKIP, because a
      retry without proof that the previous attempt never started risks a
      duplicate submission.

    A custom rule may still be injected via
    ``ResidentWatcher(decide=...)``; any return value other than EXECUTE
    (string ``"EXECUTE"``, ``True``, or a dict whose ``decision``/``action``
    is ``"EXECUTE"``) is treated as skip.
    """
    if pointer.get("status") != "pending":
        return f"SKIP:status={pointer.get('status')!r}"
    task_id = pointer.get("task_id")
    if not isinstance(task_id, str) or not task_id.strip():
        return "SKIP:missing_task_id"
    delivery_sha = pointer.get("delivery_sha")
    if not isinstance(delivery_sha, str) or not _HEX40.match(delivery_sha):
        return "SKIP:bad_delivery_sha"
    review_round = pointer.get("review_round")
    if not _is_int(review_round) or review_round < 0:
        return "SKIP:bad_review_round"
    attempt = pointer.get("attempt", 0)
    if not _is_int(attempt) or attempt < 0:
        return "SKIP:bad_attempt"

    submission = pointer.get("submission")
    if attempt == 0:
        if submission is None:
            return "EXECUTE"
        if isinstance(submission, dict) and submission.get("state") in (
            None,
            "not_started",
        ):
            return "EXECUTE"
        return "SKIP:submission_already_started"

    # attempt >= 1: require the complete not-started proof.
    if not isinstance(submission, dict):
        return "SKIP:missing_not_started_proof"
    if submission.get("state") != "not_started":
        return "SKIP:missing_not_started_proof"
    proof = submission.get("not_started_proof")
    if not isinstance(proof, dict):
        return "SKIP:missing_not_started_proof"
    if proof.get("attempt") != attempt:
        return "SKIP:incomplete_not_started_proof"
    for field in ("verified_at", "evidence_ref"):
        value = proof.get(field)
        if not isinstance(value, str) or not value.strip():
            return "SKIP:incomplete_not_started_proof"
    return "EXECUTE"


def _decide_is_execute(result: Any) -> bool:
    if result is True:
        return True
    if isinstance(result, str):
        return result == "EXECUTE"
    if isinstance(result, dict):
        return result.get("decision") == "EXECUTE" or result.get("action") == "EXECUTE"
    return False


def make_run_id(pointer: dict) -> str:
    """``run-<task_id>-r<review_round>-<attempt+1>``, sanitized and truncated.

    Truncation preserves the ``-r<round>-<n>`` suffix (the part that makes
    the id unique per attempt) and caps the total at 64 chars using only
    ``[A-Za-z0-9._-]``.
    """
    task_id = str(pointer.get("task_id") or "task")
    task_id = _UNSAFE_RUN_ID.sub("-", task_id).strip("-._") or "task"
    review_round = pointer.get("review_round")
    review_round = review_round if _is_int(review_round) else 0
    attempt = pointer.get("attempt", 0)
    attempt = attempt if _is_int(attempt) and attempt >= 0 else 0
    suffix = f"-r{review_round}-{attempt + 1}"
    prefix = "run-"
    budget = RUN_ID_MAX_LEN - len(prefix) - len(suffix)
    if budget < 1:  # pathological round/attempt digits; keep suffix only
        return (prefix + suffix)[:RUN_ID_MAX_LEN]
    return f"{prefix}{task_id[:budget]}{suffix}"


def _requested_sort_key(item: tuple[str, dict]) -> tuple:
    path, pointer = item
    requested_at = pointer.get("requested_at")
    # ISO-8601 strings sort chronologically; missing/invalid go last.
    if isinstance(requested_at, str) and requested_at:
        primary = (0, requested_at)
    else:
        primary = (1, "")
    review_round = pointer.get("review_round")
    return (
        primary,
        str(pointer.get("task_id") or ""),
        review_round if _is_int(review_round) else -1,
        path,
    )


# ---------------------------------------------------------------------------
# Resident watcher
# ---------------------------------------------------------------------------


class ResidentWatcher:
    """Poll a PointerSource and dispatch each new executable pointer once.

    ``dispatch`` is an injected ``callable(pointer) -> outcome dict``; the
    pointer passed in is a copy enriched with the generated ``run_id`` and
    ``_path``. In integration this callable shells out to ``runner_p2.py``.
    ``dispatch=None`` means dry-run: discover and ledger only.

    ``decide`` is an injected ``callable(pointer) -> verdict``. With no
    injected decide, the authoritative rule is used
    (:func:`authoritative_decide` with the discovery ledger's seen keys,
    looked up at poll time); the legacy :func:`default_decide` is never
    the production default.
    """

    def __init__(
        self,
        source: PointerSource,
        state_db: str | Path,
        status_path: str | Path,
        dispatch: Optional[Callable[[dict], dict]] = None,
        decide: Optional[Callable[[dict], Any]] = None,
        clock: Callable[[], str] = _utc_now_iso,
    ) -> None:
        self.source = source
        self.state_db = Path(state_db)
        self.status_path = Path(status_path)
        self.dispatch = dispatch
        # No injected decide => authoritative decide_action with the
        # discovery ledger's seen keys (queried per poll, see
        # _authoritative_decide). Never the legacy default_decide.
        self.decide = decide if decide is not None \
            else self._authoritative_decide
        self.clock = clock
        self.state_db.parent.mkdir(parents=True, exist_ok=True)
        self.status_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(self.state_db))
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS discovered (
                task_id       TEXT    NOT NULL,
                delivery_sha  TEXT    NOT NULL,
                review_round  INTEGER NOT NULL,
                first_seen_at TEXT    NOT NULL,
                head_sha      TEXT,
                action        TEXT    NOT NULL,
                run_id        TEXT,
                outcome       TEXT,
                PRIMARY KEY (task_id, delivery_sha, review_round)
            )
            """
        )
        self._db.commit()
        self._last_head: Optional[str] = None
        self._last_dispatch: Optional[dict] = None
        self._restore_status_memory()

    # -- lifecycle ----------------------------------------------------------

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "ResidentWatcher":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def dry_run(self) -> bool:
        return self.dispatch is None

    # -- status -------------------------------------------------------------

    def _restore_status_memory(self) -> None:
        """Recover last_head/last_dispatch across restarts (best effort)."""
        try:
            previous = json.loads(self.status_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = {}
        if isinstance(previous, dict):
            if isinstance(previous.get("last_head"), str):
                self._last_head = previous["last_head"]
            if isinstance(previous.get("last_dispatch"), dict):
                self._last_dispatch = previous["last_dispatch"]

    def _discovered_total(self) -> int:
        row = self._db.execute("SELECT COUNT(*) FROM discovered").fetchone()
        return int(row[0])

    def _write_status(self, state: str) -> dict:
        status = {
            "last_poll_at": self.clock(),
            "last_head": self._last_head,
            "state": state,
            "dry_run": self.dry_run,
            "discovered_total": self._discovered_total(),
            "last_dispatch": self._last_dispatch,
        }
        tmp = self.status_path.with_suffix(self.status_path.suffix + ".tmp")
        tmp.write_text(json.dumps(status, indent=2, sort_keys=True) + "\n",
                       encoding="utf-8")
        os.replace(tmp, self.status_path)
        return status

    # -- ledger -------------------------------------------------------------

    def _seen_keys(self) -> set[tuple[str, str, int]]:
        """Discovery-ledger keys, as authoritative ``seen_keys``."""
        return {
            (row[0], row[1], row[2])
            for row in self._db.execute(
                "SELECT task_id, delivery_sha, review_round FROM discovered")
        }

    def _authoritative_decide(self, pointer: dict) -> str:
        return authoritative_decide(pointer, self._seen_keys())

    def _already_discovered(self, key: tuple[str, str, int]) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM discovered WHERE task_id=? AND delivery_sha=? "
            "AND review_round=?",
            key,
        ).fetchone()
        return row is not None

    def _ledger_insert(
        self,
        key: tuple[str, str, int],
        head_sha: Optional[str],
        action: str,
        run_id: Optional[str],
        outcome: Optional[str],
    ) -> None:
        self._db.execute(
            "INSERT INTO discovered (task_id, delivery_sha, review_round, "
            "first_seen_at, head_sha, action, run_id, outcome) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (key[0], key[1], key[2], self.clock(), head_sha, action, run_id,
             outcome),
        )
        self._db.commit()

    def _ledger_update_outcome(
        self, key: tuple[str, str, int], outcome: str
    ) -> None:
        self._db.execute(
            "UPDATE discovered SET outcome=? WHERE task_id=? AND "
            "delivery_sha=? AND review_round=?",
            (outcome, key[0], key[1], key[2]),
        )
        self._db.commit()

    # -- polling ------------------------------------------------------------

    def poll_once(self) -> dict:
        """Run one poll. Returns a summary dict; never raises for network
        failure (that is ``state="offline"``), and a dispatch exception is
        ledgered as ``dispatch_error`` rather than propagated, so one bad
        dispatch cannot kill the resident loop or cause a resend."""
        try:
            head_sha = self.source.head_sha()
            pointers = self.source.list_pointers()
        except NetworkUnavailable as exc:
            status = self._write_status("offline")
            return {
                "state": "offline",
                "error": str(exc),
                "head_sha": self._last_head,
                "discovered": [],
                "dispatched": [],
                "skipped": [],
                "dry_run": self.dry_run,
                "status": status,
            }

        self._last_head = head_sha
        discovered: list[dict] = []
        dispatched: list[dict] = []
        skipped: list[dict] = []

        for path, pointer in sorted(pointers, key=_requested_sort_key):
            task_id = pointer.get("task_id")
            delivery_sha = pointer.get("delivery_sha")
            review_round = pointer.get("review_round")
            if (
                not isinstance(task_id, str)
                or not task_id
                or not isinstance(delivery_sha, str)
                or not delivery_sha
                or not _is_int(review_round)
            ):
                # No de-duplication key can be formed: fail-closed skip,
                # nothing to ledger against.
                skipped.append({"path": path, "reason": "malformed_pointer"})
                continue
            key = (task_id, delivery_sha, review_round)
            entry = {
                "task_id": task_id,
                "delivery_sha": delivery_sha,
                "review_round": review_round,
                "path": path,
            }
            if self._already_discovered(key):
                skipped.append({**entry, "reason": "already_discovered"})
                continue

            # New key: decide its fate, ledger it, then (maybe) dispatch.
            if pointer.get("status") != "pending":
                action = "skipped_non_pending"
                outcome = f"skipped:status={pointer.get('status')!r}"
                self._ledger_insert(key, head_sha, action, None, outcome)
                discovered.append({**entry, "action": action})
                skipped.append({**entry, "reason": outcome})
                continue

            verdict = self.decide(pointer)
            if not _decide_is_execute(verdict):
                action = "skipped_decide"
                outcome = f"skipped:decide={verdict!r}"
                self._ledger_insert(key, head_sha, action, None, outcome)
                discovered.append({**entry, "action": action})
                skipped.append({**entry, "reason": outcome})
                continue

            run_id = make_run_id(pointer)
            if self.dry_run:
                action = "dry_run"
                outcome = "dry_run:not_dispatched"
                self._ledger_insert(key, head_sha, action, run_id, outcome)
                discovered.append({**entry, "action": action, "run_id": run_id})
                skipped.append({**entry, "reason": outcome, "run_id": run_id})
                continue

            # Ledger BEFORE dispatch: from here on this key can never be
            # dispatched again, whatever happens below.
            self._ledger_insert(
                key, head_sha, "dispatched", run_id, "dispatching"
            )
            discovered.append(
                {**entry, "action": "dispatched", "run_id": run_id}
            )
            dispatch_pointer = dict(pointer)
            dispatch_pointer["run_id"] = run_id
            dispatch_pointer["_path"] = path
            try:
                result = self.dispatch(dispatch_pointer)  # type: ignore[misc]
            except Exception as exc:  # noqa: BLE001 - ledgered, not resent
                outcome = f"dispatch_error:{type(exc).__name__}:{exc}"
                self._ledger_update_outcome(key, outcome)
                self._last_dispatch = {
                    **entry,
                    "run_id": run_id,
                    "outcome": outcome,
                    "at": self.clock(),
                }
                dispatched.append({**entry, "run_id": run_id, "outcome": outcome})
                continue
            outcome = (
                json.dumps(result, sort_keys=True, default=str)
                if isinstance(result, dict)
                else f"ok:{result!r}"
            )
            self._ledger_update_outcome(key, outcome)
            self._last_dispatch = {
                **entry,
                "run_id": run_id,
                "outcome": outcome,
                "at": self.clock(),
            }
            dispatched.append({**entry, "run_id": run_id, "outcome": outcome})

        status = self._write_status("online")
        return {
            "state": "online",
            "head_sha": head_sha,
            "discovered": discovered,
            "dispatched": dispatched,
            "skipped": skipped,
            "dry_run": self.dry_run,
            "status": status,
        }

    def loop(self, interval: float = 30.0) -> None:
        """Poll forever (serially), sleeping ``interval`` between polls."""
        if not 0 < interval <= MAX_POLL_INTERVAL:
            raise ValueError(
                f"interval must be in (0, {MAX_POLL_INTERVAL:g}] seconds"
            )
        while True:
            self.poll_once()
            time.sleep(interval)


# ---------------------------------------------------------------------------
# Runner direct dispatch (runner_p2.py)
# ---------------------------------------------------------------------------

RUNNER_TIMEOUT_SECONDS = 3600


def _result_ref(pointer: dict) -> str:
    return (f"REVIEWS/{pointer['task_id']}-r{pointer['review_round']}"
            f"-{pointer['run_id']}.md")


def build_pointer_text(pointer: dict) -> str:
    """Minimal pointer text sent to ChatGPT for one review round.

    ``pointer`` must already carry the generated ``run_id`` (the watcher
    enriches it before dispatch). The text pins the artifact at
    ``delivery_sha`` and spells out the two-commit reply protocol:
    result file first, then a separate inbox-pointer update to
    ``status=replied`` with the authoritative submission record.
    """
    task_id = pointer["task_id"]
    delivery_sha = pointer["delivery_sha"]
    review_round = pointer["review_round"]
    run_id = pointer["run_id"]
    result_ref = _result_ref(pointer)
    artifact_refs = pointer.get("artifact_refs") or []
    refs_text = "\n".join(f"- {ref}" for ref in artifact_refs) \
        or "- (none listed; use the delivery commit itself)"
    attempt = pointer.get("attempt", 0)
    next_attempt = attempt + 1 if _is_int(attempt) and attempt >= 0 \
        else "attempt+1"
    return f"""\
[AMOS review pointer] task_id={task_id} delivery_sha={delivery_sha} \
review_round={review_round} run_id={run_id}

Please review the artifact(s) below exactly as they exist at commit \
{delivery_sha} (fixed SHA, not a moving branch):
{refs_text}

Reply protocol (two separate commits, in this order):
1. First commit: write the review result to {result_ref}. Its first five \
lines must be exactly:
task_id: {task_id}
delivery_sha: {delivery_sha}
review_round: {review_round}
run_id: {run_id}
verdict: <PASS|REVISE|NEEDS REVISION|FAIL|BLOCKED>
followed by one line: next_action: <one-line next action>
Then the review body. Commit message: \
review({task_id}): r{review_round} <verdict> run {run_id}
2. Second, separate commit: update chatgpt-inbox/{task_id}.json to \
status="replied", run_id="{run_id}", result_ref="{result_ref}", \
review_commit_sha=<SHA of the result commit from step 1>, \
submission={{"phase": "submitted", "attempt_id": "{run_id}", "evidence": \
{{"kind": "ui_confirmed", "at": "<current UTC time, ISO8601 Z>", \
"detail": "<how submission was confirmed>"}}}}, attempt={next_attempt}, \
updated_at=<current UTC time, ISO8601 Z>. Keep every other identity field \
(schema_version, task_id, delivery_sha, review_round, artifact_refs, \
requested_at) unchanged."""


def make_runner_dispatch(
    runner_path: str | Path,
    url: str,
    python: str = sys.executable,
) -> Callable[[dict], dict]:
    """Dispatch callable that invokes ``runner_p2.py`` directly.

    Builds argv (no shell) with the pointer identity, the minimal pointer
    text from :func:`build_pointer_text`, and the canonical result ref
    ``REVIEWS/<task_id>-r<round>-<run_id>.md``. Runs with a
    :data:`RUNNER_TIMEOUT_SECONDS` timeout and returns a dict containing
    at least ``returncode`` and ``stdout_tail`` (``returncode`` is None
    on timeout, with ``status="timeout"``).
    """
    if not runner_path:
        raise ValueError("runner_path is required")
    if not url:
        raise ValueError("runner url is required")

    def dispatch(pointer: dict) -> dict:
        argv = [
            python,
            str(runner_path),
            "--task-id", str(pointer["task_id"]),
            "--delivery-sha", str(pointer["delivery_sha"]),
            "--review-round", str(pointer["review_round"]),
            "--run-id", str(pointer["run_id"]),
            "--url", url,
            "--text", build_pointer_text(pointer),
            "--result-ref", _result_ref(pointer),
        ]
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True,
                timeout=RUNNER_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) \
                else (exc.stdout or "")
            stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) \
                else (exc.stderr or "")
            return {
                "status": "timeout",
                "returncode": None,
                "argv": argv,
                "stdout_tail": stdout[-2000:],
                "stderr_tail": stderr[-2000:],
            }
        return {
            "status": "ok" if proc.returncode == 0 else "failed",
            "returncode": proc.returncode,
            "argv": argv,
            "stdout_tail": proc.stdout[-2000:],
            "stderr_tail": proc.stderr[-2000:],
        }

    return dispatch


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _build_dispatch_cmd(template: str) -> Callable[[dict], dict]:
    """Turn a ``--dispatch-cmd`` template into a dispatch callable.

    Placeholders: ``{task_id} {delivery_sha} {review_round} {run_id}``.
    The template is split with ``shlex`` and executed without a shell, so
    pointer fields can never inject shell syntax. A non-zero exit is
    reported in the outcome dict (and ledgered); it is not retried here.
    """
    argv_template = shlex.split(template)
    if not argv_template:
        raise ValueError("--dispatch-cmd must not be empty")
    allowed = {"task_id", "delivery_sha", "review_round", "run_id"}
    for token in argv_template:
        for name in re.findall(r"\{([^{}]+)\}", token):
            if name not in allowed:
                raise ValueError(
                    f"unknown placeholder {{{name}}} in --dispatch-cmd; "
                    f"allowed: {sorted(allowed)}"
                )

    def dispatch(pointer: dict) -> dict:
        values = {
            "task_id": str(pointer["task_id"]),
            "delivery_sha": str(pointer["delivery_sha"]),
            "review_round": str(pointer["review_round"]),
            "run_id": str(pointer["run_id"]),
        }
        argv = [token.format(**values) for token in argv_template]
        proc = subprocess.run(argv, capture_output=True, text=True)
        return {
            "status": "ok" if proc.returncode == 0 else "failed",
            "returncode": proc.returncode,
            "argv": argv,
            "stdout_tail": proc.stdout[-2000:],
            "stderr_tail": proc.stderr[-2000:],
        }

    return dispatch


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Resident watcher: auto-discover chatgpt-inbox pointers "
        "at a fixed head SHA and dispatch each new pending pointer once."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true",
                      help="poll once and exit (default)")
    mode.add_argument("--loop", action="store_true",
                      help="poll forever")
    parser.add_argument("--interval", type=float, default=30.0,
                        help="poll interval seconds for --loop (<= 60)")
    parser.add_argument("--owner", default=None,
                        help="GitHub repo owner (REST source; "
                        "alternative to --git-url/--git-dir)")
    parser.add_argument("--repo", default=None,
                        help="GitHub repo name (REST source; "
                        "alternative to --git-url/--git-dir)")
    parser.add_argument("--git-url", default=None,
                        help="git clone URL/path for the git-protocol "
                        "source (preferred: no REST rate limit); "
                        "requires --git-dir")
    parser.add_argument("--git-dir", default=None,
                        help="local bare-clone directory for "
                        "--git-url (created on first use)")
    parser.add_argument("--branch", default="master")
    parser.add_argument("--state-db", required=True,
                        help="SQLite discovery ledger path")
    parser.add_argument("--status", required=True, help="status JSON path")
    dispatch_group = parser.add_mutually_exclusive_group()
    dispatch_group.add_argument(
        "--dispatch-cmd",
        default=None,
        help="command template with {task_id} {delivery_sha} "
        "{review_round} {run_id}; omit (with no --runner-path) for "
        "dry-run (discover + ledger only, nothing is sent)",
    )
    dispatch_group.add_argument(
        "--runner-path",
        default=None,
        help="path to runner_p2.py for direct dispatch; requires "
        "--runner-url; mutually exclusive with --dispatch-cmd",
    )
    parser.add_argument(
        "--runner-url",
        default=None,
        help="ChatGPT conversation URL passed to runner_p2.py; requires "
        "--runner-path",
    )
    args = parser.parse_args(argv)

    if not 0 < args.interval <= MAX_POLL_INTERVAL:
        parser.error(f"--interval must be in (0, {MAX_POLL_INTERVAL:g}]")
    if bool(args.git_url) != bool(args.git_dir):
        parser.error("--git-url and --git-dir must be given together")
    if not args.git_url and not (args.owner and args.repo):
        parser.error(
            "give either --git-url/--git-dir or --owner/--repo")
    if bool(args.runner_path) != bool(args.runner_url):
        parser.error("--runner-path and --runner-url must be given together")

    dispatch = None
    if args.runner_path:
        dispatch = make_runner_dispatch(args.runner_path, args.runner_url)
    elif args.dispatch_cmd:
        try:
            dispatch = _build_dispatch_cmd(args.dispatch_cmd)
        except ValueError as exc:
            parser.error(str(exc))
    else:
        print(
            "DRY-RUN: no --dispatch-cmd/--runner-path given; pointers will "
            "be discovered and ledgered only, nothing will be dispatched. "
            "Note dry-run rows count as seen -- use a separate --state-db "
            "for dry-run.",
            file=sys.stderr,
        )

    if args.git_url:
        source: PointerSource = GitPointerSource(
            args.git_url, args.git_dir, branch=args.branch)
    else:
        source = GitHubPointerSource(args.owner, args.repo,
                                     branch=args.branch)
    # No decide injected: ResidentWatcher uses the authoritative
    # validate_pointer.decide_action with ledger seen_keys (fail-closed
    # SKIP if validate_pointer.py is unavailable).
    with ResidentWatcher(source, args.state_db, args.status,
                         dispatch=dispatch) as watcher:
        if args.loop:
            try:
                watcher.loop(args.interval)
            except KeyboardInterrupt:
                return 0
        else:
            summary = watcher.poll_once()
            print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
