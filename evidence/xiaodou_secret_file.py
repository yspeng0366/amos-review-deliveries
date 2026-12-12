"""Offline secret-file boundary implementation for Hark Stage B (Rev4).

Implements and tests the filesystem controls the plan previously
only described in prose (r2 review B4), hardened for the r3
review (HARK-R3-2/R3-3). All tests use fake material; this module
itself never logs, prints or returns secret values except
read_secret()/read_secret_str(), whose return values are for the
in-memory transport caller only.

Controls:
- containing directory must be a plain (non-symlink) directory,
  owned by the expected uid, mode exactly 0700. It is opened once
  with O_DIRECTORY|O_NOFOLLOW and every name operation is
  dir_fd-relative to that anchored descriptor, so replacing the
  directory path after the check cannot redirect operations;
- write is atomic and no-overwrite: value goes to a fresh temp
  file in the anchored directory (O_CREAT|O_EXCL|O_NOFOLLOW,
  0600), is fsynced, then hard-linked to the final name relative
  to the same dir_fd (link fails if the final name exists,
  including as a symlink), temp unlinked, directory fsynced. An
  existing file or symlink is never overwritten and a symlink
  target is never touched;
- read opens dir_fd-relative O_RDONLY|O_NOFOLLOW and verifies
  via fstat that the file is regular, owned by the expected uid,
  mode exactly 0600. read_secret_str additionally decodes strict
  UTF-8 and validates nonempty visible ASCII, matching the
  transport client's Authorization interface;
- cleanup opens the file dir_fd-relative O_NOFOLLOW, verifies
  owner/mode and that the name still resolves to the same
  dev+inode, then unlinks relative to the dir_fd, fsyncs the
  directory and verifies the name no longer exists. Symlinks are
  refused and their targets untouched;
- metadata reports existence/mode/owner only, never the value.

Residual race, stated plainly: within the anchored 0700
owner-only directory, a concurrent writer with write access to
that directory could still swap a name between the inode check
and unlink/link. The dir_fd anchoring removes path-replacement
races outside the directory; the 0700 owner-only mode is the
enforceable no-concurrent-writer boundary inside it. Unlink and
link never follow symlinks, so a swapped-in symlink's target is
never written or deleted through these operations.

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


def _open_dir(dir_path, expected_uid):
    """Open and validate the directory once; return anchored fd."""
    try:
        dir_fd = os.open(dir_path, os.O_RDONLY
                         | getattr(os, "O_DIRECTORY", 0)
                         | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        if exc.errno in (20, 40):  # ENOTDIR / ELOOP: symlink or file
            raise SecretFileError("dir_not_plain_directory") from None
        raise SecretFileError(f"dir_open_failed:{exc.errno}") from None
    try:
        st = os.fstat(dir_fd)
        if not stat.S_ISDIR(st.st_mode):
            raise SecretFileError("dir_not_plain_directory")
        if st.st_uid != _uid(expected_uid):
            raise SecretFileError("dir_wrong_owner")
        if stat.S_IMODE(st.st_mode) != 0o700:
            raise SecretFileError("dir_mode_not_0700")
    except BaseException:
        os.close(dir_fd)
        raise
    return dir_fd


def ensure_secret_dir(dir_path, expected_uid=None):
    """Create the 0700 directory if absent; validate if present.

    An existing directory with loose permissions or a symlink is
    rejected, never silently chmodded or followed. Validation is
    on the opened descriptor, not the path.
    """
    dir_path = os.fspath(dir_path)
    if not os.path.lexists(dir_path):
        os.makedirs(dir_path, mode=0o700)
        # makedirs mode is masked by umask; tighten via the opened
        # descriptor only if it is ours, then validate exactly.
        dir_fd = os.open(dir_path, os.O_RDONLY
                         | getattr(os, "O_DIRECTORY", 0)
                         | getattr(os, "O_NOFOLLOW", 0))
        try:
            st = os.fstat(dir_fd)
            if st.st_uid == _uid(expected_uid):
                os.fchmod(dir_fd, 0o700)
        finally:
            os.close(dir_fd)
    dir_fd = _open_dir(dir_path, expected_uid)
    os.close(dir_fd)
    return dir_path


def _exists(dir_fd, filename):
    try:
        os.stat(filename, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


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
    dir_fd = _open_dir(dir_path, expected_uid)
    try:
        if _exists(dir_fd, filename):
            raise SecretFileError("already_exists_refusing_overwrite")
        tmp = f".tmp-{secrets.token_hex(8)}"
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY
                     | getattr(os, "O_NOFOLLOW", 0), 0o600,
                     dir_fd=dir_fd)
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
            # link() is atomic and fails with EEXIST if the final
            # name appeared meanwhile (file or symlink): no
            # overwrite, symlink target never written through.
            os.link(tmp, filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        except FileExistsError:
            os.unlink(tmp, dir_fd=dir_fd)
            raise SecretFileError(
                "already_exists_refusing_overwrite") from None
        except OSError as exc:
            os.unlink(tmp, dir_fd=dir_fd)
            raise SecretFileError(f"link_failed:{exc.errno}") from None
        os.unlink(tmp, dir_fd=dir_fd)
        os.fsync(dir_fd)
        return _metadata(dir_fd, filename, expected_uid)
    finally:
        os.close(dir_fd)


def read_secret(dir_path, filename, expected_uid=None):
    """Read the value in memory after owner/mode/type verification."""
    dir_path = os.fspath(dir_path)
    _check_name(filename)
    dir_fd = _open_dir(dir_path, expected_uid)
    try:
        try:
            fd = os.open(filename,
                         os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
                         dir_fd=dir_fd)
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
    finally:
        os.close(dir_fd)


def read_secret_str(dir_path, filename, expected_uid=None):
    """Validated string form matching the transport interface.

    Strict UTF-8, nonempty, visible ASCII only (no whitespace or
    control characters), bounded length. Invalid content fails
    closed without leaking the value.
    """
    raw = read_secret(dir_path, filename, expected_uid)
    try:
        value = raw.decode("utf-8", "strict")
    except UnicodeDecodeError:
        raise SecretFileError("value_not_utf8") from None
    if not value or len(value) > MAX_SECRET_BYTES \
            or any(not (33 <= ord(ch) <= 126) for ch in value):
        raise SecretFileError("value_not_visible_ascii")
    return value


def _metadata(dir_fd, filename, expected_uid):
    try:
        st = os.stat(filename, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        return {"exists": False}
    return {
        "exists": True,
        "is_symlink": stat.S_ISLNK(st.st_mode),
        "is_regular": stat.S_ISREG(st.st_mode),
        "mode": oct(stat.S_IMODE(st.st_mode)),
        "owner_ok": st.st_uid == _uid(expected_uid),
    }


def secret_metadata(dir_path, filename, expected_uid=None):
    """Existence/mode/owner metadata only; never the value."""
    dir_path = os.fspath(dir_path)
    _check_name(filename)
    dir_fd = _open_dir(dir_path, expected_uid)
    try:
        return _metadata(dir_fd, filename, expected_uid)
    finally:
        os.close(dir_fd)


def cleanup_secret(dir_path, filename, expected_uid=None):
    """Delete the secret file and verify the name is gone.

    Refuses symlinks (target untouched) and owner/mode violations.
    Returns {"existed": bool, "deleted_verified": bool}.
    """
    dir_path = os.fspath(dir_path)
    _check_name(filename)
    dir_fd = _open_dir(dir_path, expected_uid)
    try:
        if not _exists(dir_fd, filename):
            return {"existed": False, "deleted_verified": True}
        pre = os.stat(filename, dir_fd=dir_fd, follow_symlinks=False)
        if stat.S_ISLNK(pre.st_mode):
            raise SecretFileError("refusing_to_delete_symlink")
        try:
            fd = os.open(filename,
                         os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
                         dir_fd=dir_fd)
        except OSError as exc:
            # ELOOP here means the name is a symlink: refuse, and
            # never touch its target.
            raise SecretFileError(
                f"refusing_to_delete_unopenable:{exc.errno}") from None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise SecretFileError("not_plain_file")
            if st.st_uid != _uid(expected_uid):
                raise SecretFileError("wrong_owner")
            if stat.S_IMODE(st.st_mode) != 0o600:
                raise SecretFileError("mode_not_0600")
            identity = (st.st_dev, st.st_ino)
        finally:
            os.close(fd)
        # The name must still resolve to the exact file verified.
        now = os.stat(filename, dir_fd=dir_fd, follow_symlinks=False)
        if stat.S_ISLNK(now.st_mode) \
                or (now.st_dev, now.st_ino) != identity:
            raise SecretFileError("identity_changed_refusing_delete")
        os.unlink(filename, dir_fd=dir_fd)
        os.fsync(dir_fd)
        return {"existed": True,
                "deleted_verified": not _exists(dir_fd, filename)}
    finally:
        os.close(dir_fd)
