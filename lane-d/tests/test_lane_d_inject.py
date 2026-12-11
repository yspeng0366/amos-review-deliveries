"""Lane D Rev3 isolated behavioral/fault-injection tests for
amos-cue-inject.sh: temp dirs, stubbed docker/curl/sleep/date,
stub verify script. Production paths/commands never touched."""
import os, pwd, stat, subprocess, textwrap
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "amos-cue-inject.sh")
KEY = "sk-test-" + "y" * 32
ORIG = "ADMIN_BOOTSTRAP_TOKEN=t\nMANUS_API_KEY=CHANGE_ME\nOTHER=1\n"

@pytest.fixture()
def env(tmp_path):
    amos = tmp_path / "amos"; amos.mkdir()
    (amos / ".env").write_text(ORIG); os.chmod(amos / ".env", 0o600)
    (amos / "docker-compose.yml").write_text("services: {}\n")
    stub = tmp_path / "bin"; stub.mkdir()
    ctl = tmp_path / "ctl"; ctl.mkdir()
    # docker stub: logs argv; compose fails if ctl/compose_fail exists
    (stub / "docker").write_text(textwrap.dedent(f"""\
        #!/bin/bash
        echo "docker $*" >> "{ctl}/docker.log"
        if [ "$1" = compose ] && [ -e "{ctl}/compose_fail" ]; then exit 1; fi
        if [ "$1" = compose ] && [ -e "{ctl}/compose_fail_rollback" ] && [ -e "{ctl}/verify_dump.txt" ]; then exit 1; fi
        if [ "$1" = compose ] && [ -e "{ctl}/compose_fail_once" ] && [ ! -e "{ctl}/compose_failed_once" ]; then touch "{ctl}/compose_failed_once"; exit 1; fi
        echo "amos-api|Up"
        exit 0
        """))
    (stub / "curl").write_text(textwrap.dedent(f"""\
        #!/bin/bash
        echo "curl $*" >> "{ctl}/curl.log"
        [ -e "{ctl}/health_fail" ] && exit 7
        echo '{{"status":"ok"}}'
        """))
    (stub / "sleep").write_text("#!/bin/bash\nexit 0\n")
    (stub / "date").write_text("#!/bin/bash\necho 20261211-120000\n")
    for f in stub.iterdir(): os.chmod(f, 0o755)
    # verify stub: dumps argv+env (leak check), exits ctl/verify_exit
    verify = tmp_path / "verify.py"
    verify.write_text(textwrap.dedent(f"""\
        import os, sys
        open("{ctl}/verify_dump.txt", "w").write(
            repr(sys.argv) + "\\n" + repr(dict(os.environ)))
        print("stub verify ran")
        sys.exit(int(open("{ctl}/verify_exit").read())
                 if os.path.exists("{ctl}/verify_exit") else 0)
        """))
    me = pwd.getpwuid(os.getuid())
    e = dict(os.environ,
             PATH=f"{stub}:{os.environ['PATH']}",
             AMOS_CUE_AMOS_DIR=str(amos),
             AMOS_CUE_BACKUP_DIR=str(tmp_path / "backups"),
             AMOS_CUE_VERIFY_SCRIPT=str(verify),
             AMOS_CUE_LOG=str(tmp_path / "verify.log"),
             AMOS_CUE_EXPECTED_OWNER=me.pw_name,
             AMOS_CUE_EXPECTED_UID=str(os.getuid()))
    return tmp_path, amos, ctl, e

def run(env, key=KEY, args=()):
    tmp, amos, ctl, e = env
    return subprocess.run(["bash", SCRIPT, *args], input=key + "\n",
                          capture_output=True, text=True, env=e, timeout=60)

def env_text(amos): return (amos / ".env").read_text()

def test_success_key_only_via_stdin(env):
    tmp, amos, ctl, _ = env
    ino = os.stat(amos / ".env").st_ino
    r = run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"MANUS_API_KEY={KEY}" in env_text(amos)
    assert "OTHER=1" in env_text(amos)
    assert stat.S_IMODE(os.stat(amos / ".env").st_mode) == 0o600
    assert os.stat(amos / ".env").st_ino != ino  # atomic replace
    assert KEY not in r.stdout and KEY not in r.stderr
    dump = (ctl / "verify_dump.txt").read_text()
    assert KEY not in dump  # not in child argv/env
    assert KEY not in (tmp / "verify.log").read_text()
    backups = list((tmp / "backups").glob("env.*.bak"))
    assert len(backups) == 1 and backups[0].read_text() == ORIG
    assert stat.S_IMODE(os.stat(backups[0]).st_mode) == 0o600
    assert not list(amos.glob(".env.tmp.*"))

def test_symlink_env_refused(env):
    tmp, amos, ctl, _ = env
    (amos / ".env").unlink(); (tmp / "real").write_text(ORIG)
    os.symlink(tmp / "real", amos / ".env")
    r = run(env)
    assert r.returncode == 3 and "symlink" in (r.stdout + r.stderr)
    assert (tmp / "real").read_text() == ORIG

def test_duplicate_key_def_refused(env):
    tmp, amos, ctl, _ = env
    (amos / ".env").write_text(ORIG + "MANUS_API_KEY=other\n")
    r = run(env)
    assert r.returncode == 3 and KEY not in env_text(amos)

@pytest.mark.parametrize("bad", ["short", "has space in the key value....."])
def test_invalid_key_refused(env, bad):
    tmp, amos, ctl, _ = env
    r = run(env, key=bad)
    assert r.returncode == 3 and env_text(amos) == ORIG

def test_backup_collision_never_overwrites(env):
    tmp, amos, ctl, _ = env
    bdir = tmp / "backups"; bdir.mkdir()
    sentinel = bdir / "env.20261211-120000.bak"
    sentinel.write_text("SENTINEL\n")
    r = run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert sentinel.read_text() == "SENTINEL\n"
    assert len(list(bdir.glob("env.*.bak"))) == 2

def test_compose_failure_auto_rollbacks(env):
    tmp, amos, ctl, _ = env
    (ctl / "compose_fail_once").touch()  # initial up fails, rollback up ok
    r = run(env)
    assert r.returncode == 3 and env_text(amos) == ORIG

def test_compose_failure_and_rollback_failure_exit6(env):
    tmp, amos, ctl, _ = env
    (ctl / "compose_fail").touch()  # every compose fails incl. rollback
    r = run(env)
    assert r.returncode == 6

def test_health_timeout_auto_rollbacks(env):
    tmp, amos, ctl, _ = env
    (ctl / "health_fail").touch()
    r = run(env)
    assert r.returncode == 3 and env_text(amos) == ORIG

def test_verify_exit3_rollbacks(env):
    tmp, amos, ctl, _ = env
    (ctl / "verify_exit").write_text("3")
    r = run(env)
    assert r.returncode == 3 and env_text(amos) == ORIG

@pytest.mark.parametrize("code", ["4", "5"])
def test_verify_waiting_unknown_exit_preserved_keeps_config(env, code):
    tmp, amos, ctl, _ = env
    (ctl / "verify_exit").write_text(code)
    r = run(env)
    assert r.returncode == int(code)  # Rev3: exact propagation, not 3
    assert f"MANUS_API_KEY={KEY}" in env_text(amos)  # kept for recovery
    assert "do NOT re-inject" in (r.stdout + r.stderr)

@pytest.mark.parametrize("code", ["2", "7"])
def test_verify_other_nonzero_preserved_keeps_config(env, code):
    tmp, amos, ctl, _ = env
    (ctl / "verify_exit").write_text(code)
    r = run(env)
    assert r.returncode == int(code)
    assert f"MANUS_API_KEY={KEY}" in env_text(amos)

def test_rollback_failure_exit6_distinct(env):
    tmp, amos, ctl, _ = env
    (ctl / "verify_exit").write_text("3")
    (ctl / "compose_fail_rollback").touch()
    r = run(env)
    assert r.returncode == 6  # not confused with definitive failure 3
    assert "ROLLBACK FAILED" in (r.stdout + r.stderr)

def test_registry_revert_failure_exit6(env):
    tmp, amos, ctl, _ = env
    # verify stub prints revert-failed marker and exits 3
    verify = tmp / "verify.py"
    verify.write_text("print('REGISTRY REVERT FAILED (x)')\n"
                      "import sys; sys.exit(3)\n")
    r = run(env)
    assert r.returncode == 6
    assert env_text(amos) == ORIG  # config still rolled back

def test_rollback_mode_and_symlink_source_refused(env):
    tmp, amos, ctl, _ = env
    src = tmp / "src.bak"; src.write_text(ORIG)
    (amos / ".env").write_text("MANUS_API_KEY=whatever\n")
    r = run(env, args=("--rollback", str(src)))
    assert r.returncode == 0 and env_text(amos) == ORIG
    link = tmp / "link.bak"; os.symlink(src, link)
    r = run(env, args=("--rollback", str(link)))
    assert r.returncode == 3

def test_unwritable_dir_fails_before_replace(env):
    # Writer mkstemp failure must leave original .env untouched.
    # Test process may be root (ignores mode bits), so drop to nobody.
    tmp, amos, ctl, e = env
    if os.getuid() == 0:
        for p in [tmp, *tmp.parents]:
            if str(p) == "/tmp": break
            os.chmod(p, 0o755)
        for p in [tmp, ctl]:
            os.chmod(p, 0o777)
        for p in tmp.rglob("*"):
            if p.is_dir(): os.chmod(p, 0o755)
        os.chmod(ctl, 0o777)
        os.chmod(amos / "docker-compose.yml", 0o644)
        os.chmod(tmp / "verify.py", 0o644)
        os.chown(amos / ".env", 65534, 65534)
        os.chmod(amos, 0o555)
        e = dict(e, AMOS_CUE_EXPECTED_OWNER="nobody",
                 AMOS_CUE_EXPECTED_UID="65534", HOME=str(tmp))
        # nobody cannot traverse the repo home; byte-identical copy
        import hashlib, shutil
        copy = tmp / "amos-cue-inject.sh"
        shutil.copyfile(SCRIPT, copy); os.chmod(copy, 0o755)
        assert hashlib.sha256(copy.read_bytes()).digest() == \
            hashlib.sha256(open(SCRIPT, "rb").read()).digest()
        cmd = ["setpriv", "--reuid=nobody", "--regid=nogroup",
               "--clear-groups", "bash", str(copy)]
        r = subprocess.run(cmd, input=KEY + "\n", capture_output=True,
                           text=True, env=e, timeout=60)
        os.chmod(amos, 0o700)
    else:
        os.chmod(amos, 0o500)
        try:
            r = run(env)
        finally:
            os.chmod(amos, 0o700)
    assert r.returncode == 3, r.stdout + r.stderr
    assert env_text(amos) == ORIG
    assert not list(amos.glob(".env.tmp.*"))


def test_rollback_mode_compose_failure_exit6(env):
    tmp, amos, ctl, _ = env
    src = tmp / "src.bak"; src.write_text(ORIG)
    (ctl / "compose_fail").touch()
    r = run(env, args=("--rollback", str(src)))
    assert r.returncode == 6
