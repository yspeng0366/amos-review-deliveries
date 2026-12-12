"""Offline secret-file boundary implementation for Hark Stage B (Rev3).

Implements and tests the filesystem controls the plan previously
only described in prose (r2 review B4). All tests use fake material;
this module itself never logs, prints or returns secret values
except read_secret(), whose return value is for the in-memory
transport caller only.

Controls:
- containing directory must be a plain (non-symlink) directory,
  owned by the expected uid, mode exactly 0700;
- write is atomic and no-overwrite: value goes to a fresh temp file
  in the same directory (O_CREAT|O_EXCL|O_NOFOLLOW, 0600), is
  fsynced, then hard-linked to the final name (link fails if the
  final name exists, including as a symlink), temp unlinked,
  directory fsynced. An existing file or symlink is never
  overwritten and a symlink target is never touched;
- read opens O_RDONLY|O_NOFOLLOW and verifies via fstat that the
  file is regular, owned by the expected uid, mode exactly 0600;
- cleanup refuses symlinks, verifies owner/mode, unlinks, fsyncs
  the directory and verifies the name no longer exists;
- metadata reports existence/mode/owner only, never the value.

Not covered here (remain explicit pre-real-use gates in the plan):
process arguments/environment hygiene, debug/core-dump policy and
backup exclusion. No real secret may be entered until the plan
review passes and the user confirms and enters it in person.
"""
from __future__ import annotations

import os
import secrets
import stat

MAX_SECRET_BYTES = 65536


class SecretFileError(Exception):
    pass


def _uid(expected_uid):
    return os.geteuid() if expected_uid is None else expected_uid


def _check_name(filename):
    if not isinstance(filename, str) or not filename \
            or filename in (".", "..") \
            or "/" in filename or "\x00" in filename:
        raise SecretFileError("bad_filename")
    return filename


def _check_dir(dir_path, expected_uid):
    st = os.lstat(dir_path)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise SecretFileError("dir_not_plain_directory")
    if st.st_uid != _uid(expected_uid):
        raise SecretFileError("dir_wrong_owner")
    if stat.S_IMODE(st.st_mode) != 0o700:
        raise SecretFileError("dir_mode_not_0700")


def ensure_secret_dir(dir_path, expected_uid=None):
    """Create the 0700 directory if absent; validate if present.

    An existing directory with loose permissions or a symlink is
    rejected, never silently chmodded or followed.
    """
    dir_path = os.fspath(dir_path)
    if not os.path.lexists(dir_path):
        os.makedirs(dir_path, mode=0o700)
        # makedirs mode is masked by umask; tighten only the
        # directory we just created, then validate.
        os.chmod(dir_path, 0o700)
    _check_dir(dir_path, expected_uid)
    return dir_path


def _fsync_dir(dir_path):
    fd = os.open(dir_path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_secret(dir_path, filename, value, expected_uid=None):
    """Atomically create dir_path/filename with mode 0600.

    Refuses to overwrite anything (regular file or symlink).
    Returns value-free metadata.
    """
    dir_path = os.fspath(dir_path)
    _check_name(filename)
    if not isinstance(value, (bytes, bytearray)) \
            or not (0 < len(value) <= MAX_SECRET_BYTES):
        raise SecretFileError("bad_value")
    _check_dir(dir_path, expected_uid)
    final = os.path.join(dir_path, filename)
    if os.path.lexists(final):
        raise SecretFileError("already_exists_refusing_overwrite")
    tmp = os.path.join(
        dir_path, f".tmp-{secrets.token_hex(8)}")
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY
                 | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(bytes(value))
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        # link() is atomic and fails with EEXIST if the final name
        # appeared meanwhile (file or symlink): no overwrite, and
        # a symlink target is never written through.
        os.link(tmp, final)
    except FileExistsError:
        os.unlink(tmp)
        raise SecretFileError(
            "already_exists_refusing_overwrite") from None
    except OSError as exc:
        os.unlink(tmp)
        raise SecretFileError(f"link_failed:{exc.errno}") from None
    os.unlink(tmp)
    _fsync_dir(dir_path)
    return secret_metadata(dir_path, filename, expected_uid)


def read_secret(dir_path, filename, expected_uid=None):
    """Read the value in memory after owner/mode/type verification."""
    dir_path = os.fspath(dir_path)
    _check_name(filename)
    _check_dir(dir_path, expected_uid)
    path = os.path.join(dir_path, filename)
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise SecretFileError(f"open_failed:{exc.errno}") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SecretFileError("not_plain_file")
        if st.st_uid != _uid(expected_uid):
            raise SecretFileError("wrong_owner")
        if stat.S_IMODE(st.st_mode) != 0o600:
            raise SecretFileError("mode_not_0600")
        chunks = []
        total = 0
        while True:
            chunk = os.read(fd, 8192)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_SECRET_BYTES:
                raise SecretFileError("too_large")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def secret_metadata(dir_path, filename, expected_uid=None):
    """Existence/mode/owner metadata only; never the value."""
    dir_path = os.fspath(dir_path)
    _check_name(filename)
    _check_dir(dir_path, expected_uid)
    path = os.path.join(dir_path, filename)
    if not os.path.lexists(path):
        return {"exists": False}
    st = os.lstat(path)
    return {
        "exists": True,
        "is_symlink": stat.S_ISLNK(st.st_mode),
        "is_regular": stat.S_ISREG(st.st_mode),
        "mode": oct(stat.S_IMODE(st.st_mode)),
        "owner_ok": st.st_uid == _uid(expected_uid),
    }


def cleanup_secret(dir_path, filename, expected_uid=None):
    """Delete the secret file and verify the name is gone.

    Refuses symlinks (target untouched) and owner/mode violations.
    Returns {"existed": bool, "deleted_verified": bool}.
    """
    dir_path = os.fspath(dir_path)
    _check_name(filename)
    _check_dir(dir_path, expected_uid)
    path = os.path.join(dir_path, filename)
    if not os.path.lexists(path):
        return {"existed": False, "deleted_verified": True}
    st = os.lstat(path)
    if stat.S_ISLNK(st.st_mode):
        raise SecretFileError("refusing_to_delete_symlink")
    if not stat.S_ISREG(st.st_mode):
        raise SecretFileError("not_plain_file")
    if st.st_uid != _uid(expected_uid):
        raise SecretFileError("wrong_owner")
    if stat.S_IMODE(st.st_mode) != 0o600:
        raise SecretFileError("mode_not_0600")
    os.unlink(path)
    _fsync_dir(dir_path)
    return {"existed": True,
            "deleted_verified": not os.path.lexists(path)}
