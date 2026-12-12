"""Negative/positive tests for the offline secret-file boundary.

Fake material only; no real secret is read or written.
"""
import os
import stat
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hark_stageB_secret_file import (
    SecretFileError,
    cleanup_secret,
    ensure_secret_dir,
    read_secret,
    read_secret_str,
    secret_metadata,
    write_secret,
)

FAKE = b"fake-secret-material-for-offline-test"


def fresh_dir():
    base = tempfile.mkdtemp(prefix="hark-secret-")
    os.chmod(base, 0o700)
    return ensure_secret_dir(os.path.join(base, "vault"))


def expect_error(fn, needle):
    try:
        fn()
    except SecretFileError as exc:
        assert needle in str(exc), f"{needle!r} not in {exc}"
        return
    raise AssertionError(f"expected SecretFileError containing {needle!r}")


def test_write_read_cleanup_happy_path():
    d = fresh_dir()
    assert stat.S_IMODE(os.lstat(d).st_mode) == 0o700
    meta = write_secret(d, "token", FAKE)
    assert meta["exists"] and meta["mode"] == "0o600" and meta["owner_ok"]
    assert FAKE.decode() not in repr(meta)
    path = os.path.join(d, "token")
    assert stat.S_IMODE(os.lstat(path).st_mode) == 0o600
    assert read_secret(d, "token") == FAKE
    result = cleanup_secret(d, "token")
    assert result == {"existed": True, "deleted_verified": True}
    assert not os.path.lexists(path)
    assert secret_metadata(d, "token") == {"exists": False}


def test_overwrite_refused_original_unchanged():
    d = fresh_dir()
    write_secret(d, "token", FAKE)
    expect_error(lambda: write_secret(d, "token", b"other-fake"),
                 "already_exists")
    assert read_secret(d, "token") == FAKE


def test_write_through_symlink_refused_target_untouched():
    d = fresh_dir()
    target = os.path.join(d, "target")
    with open(target, "wb") as fh:
        fh.write(b"original")
    os.chmod(target, 0o600)
    os.symlink(target, os.path.join(d, "token"))
    expect_error(lambda: write_secret(d, "token", FAKE), "already_exists")
    with open(target, "rb") as fh:
        assert fh.read() == b"original"


def test_read_symlink_refused():
    d = fresh_dir()
    target = os.path.join(d, "target")
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.write(fd, FAKE)
    os.close(fd)
    os.symlink(target, os.path.join(d, "token"))
    expect_error(lambda: read_secret(d, "token"), "open_failed")


def test_cleanup_symlink_refused_target_untouched():
    d = fresh_dir()
    target = os.path.join(d, "target")
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.write(fd, FAKE)
    os.close(fd)
    os.symlink(target, os.path.join(d, "token"))
    expect_error(lambda: cleanup_secret(d, "token"), "symlink")
    assert os.path.lexists(target)


def test_loose_dir_mode_refused():
    d = fresh_dir()
    os.chmod(d, 0o755)
    expect_error(lambda: write_secret(d, "token", FAKE), "dir_mode")
    expect_error(lambda: ensure_secret_dir(d), "dir_mode")


def test_symlink_dir_refused():
    base = tempfile.mkdtemp(prefix="hark-secret-")
    os.chmod(base, 0o700)
    real = ensure_secret_dir(os.path.join(base, "real"))
    link = os.path.join(base, "link")
    os.symlink(real, link)
    expect_error(lambda: write_secret(link, "token", FAKE), "dir_not_plain")
    expect_error(lambda: ensure_secret_dir(link), "dir_not_plain")


def test_loose_file_mode_read_and_cleanup_refused():
    d = fresh_dir()
    write_secret(d, "token", FAKE)
    os.chmod(os.path.join(d, "token"), 0o644)
    expect_error(lambda: read_secret(d, "token"), "mode_not_0600")
    expect_error(lambda: cleanup_secret(d, "token"), "mode_not_0600")
    assert os.path.lexists(os.path.join(d, "token"))


def test_wrong_owner_refused():
    d = fresh_dir()
    write_secret(d, "token", FAKE)
    wrong = os.geteuid() + 4242
    expect_error(lambda: read_secret(d, "token", expected_uid=wrong),
                 "dir_wrong_owner")
    # File-level owner check: same uid owns dir and file in this
    # test environment, so present a forged fstat uid to prove the
    # branch rejects rather than trusting the directory check.
    real_fstat = os.fstat

    def forged_fstat(fd):
        st = real_fstat(fd)
        fields = list(st)
        fields[4] = wrong  # st_uid
        return os.stat_result(fields)

    os.fstat = forged_fstat
    try:
        expect_error(lambda: read_secret(d, "token"), "wrong_owner")
    finally:
        os.fstat = real_fstat


def test_filename_traversal_refused():
    d = fresh_dir()
    for bad in ("../escape", "a/b", "..", ".", ""):
        expect_error(lambda bad=bad: write_secret(d, bad, FAKE),
                     "bad_filename")
        expect_error(lambda bad=bad: read_secret(d, bad), "bad_filename")
        expect_error(lambda bad=bad: cleanup_secret(d, bad), "bad_filename")


def test_bad_value_refused():
    d = fresh_dir()
    expect_error(lambda: write_secret(d, "token", b""), "bad_value")
    expect_error(lambda: write_secret(d, "token", "text-not-bytes"),
                 "bad_value")
    expect_error(lambda: write_secret(d, "token", b"x" * 70000),
                 "bad_value")
    assert secret_metadata(d, "token") == {"exists": False}


def test_cleanup_absent_is_verified_noop():
    d = fresh_dir()
    assert cleanup_secret(d, "token") == {
        "existed": False, "deleted_verified": True}


def test_no_temp_files_left_after_write():
    d = fresh_dir()
    write_secret(d, "token", FAKE)
    assert sorted(os.listdir(d)) == ["token"]


# --- Rev4 R3-2/R3-3: string interface + race-oriented tests ---

def test_read_secret_str_valid_and_invalid():
    d = fresh_dir()
    write_secret(d, "s", b"fake-token-123")
    assert read_secret_str(d, "s") == "fake-token-123"
    write_secret(d, "bad-utf8", b"\xff\xfe")
    try:
        read_secret_str(d, "bad-utf8")
        raise AssertionError("expected SecretFileError")
    except SecretFileError as exc:
        assert "utf8" in str(exc)
    write_secret(d, "spaced", b"has space")
    try:
        read_secret_str(d, "spaced")
        raise AssertionError("expected SecretFileError")
    except SecretFileError as exc:
        assert "visible_ascii" in str(exc)


def test_write_link_race_symlink_appears_target_untouched():
    # Final name is swapped in as a symlink between the existence
    # check and link(): write must refuse, target untouched, no
    # temp residue.
    d = fresh_dir()
    target = os.path.join(os.path.dirname(d), "target.txt")
    with open(target, "wb") as fh:
        fh.write(b"original")
    real_link = os.link

    def racing_link(src, dst, src_dir_fd=None, dst_dir_fd=None):
        os.symlink(target, os.path.join(d, dst))
        return real_link(src, dst, src_dir_fd=src_dir_fd,
                         dst_dir_fd=dst_dir_fd)

    os.link = racing_link
    try:
        write_secret(d, "s", FAKE)
        raise AssertionError("expected SecretFileError")
    except SecretFileError as exc:
        assert "already_exists" in str(exc)
    finally:
        os.link = real_link
    with open(target, "rb") as fh:
        assert fh.read() == b"original"
    assert os.path.islink(os.path.join(d, "s"))
    assert [n for n in os.listdir(d) if n.startswith(".tmp-")] == []


def test_dir_replaced_by_symlink_after_ensure_refused():
    base = tempfile.mkdtemp(prefix="hark-secret-")
    os.chmod(base, 0o700)
    vault = ensure_secret_dir(os.path.join(base, "vault"))
    write_secret(vault, "s", FAKE)
    os.rename(vault, vault + ".real")
    os.symlink(vault + ".real", vault)
    for fn in (lambda: read_secret(vault, "s"),
               lambda: write_secret(vault, "t", FAKE),
               lambda: cleanup_secret(vault, "s")):
        try:
            fn()
            raise AssertionError("expected SecretFileError")
        except SecretFileError as exc:
            assert "dir_not_plain" in str(exc)
    # Real file behind the symlink untouched.
    assert read_secret(vault + ".real", "s") == FAKE


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"{len(fns)} passed")
