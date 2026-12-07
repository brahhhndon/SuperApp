"""set-env.sh and refresh-env.sh write files that hold every secret (review Nov 15,
server-deploy F5): owner-only whatever the shell's umask, and a value is written as
given. Runs the real scripts on a throwaway file; no real .env is read."""

from __future__ import annotations

import os
import pathlib
import stat
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _run(script, env_file, *args, **env):
    return subprocess.run(["bash", "-c", "umask 022; bash \"$0\" \"$@\"", str(ROOT / "scripts" / script), *args],
                          capture_output=True, text=True, timeout=30,
                          env={**os.environ, "ENV_FILE": str(env_file), **env})


def _mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def test_set_env_keeps_the_file_owner_only_and_the_value_literal(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\nB=2\n")
    os.chmod(env, 0o600)
    out = _run("set-env.sh", env, "A=x\\ny\\\\z")
    assert out.returncode == 0, out.stderr
    assert _mode(env) == 0o600
    assert env.read_text().splitlines()[0] == "A=x\\ny\\\\z"
    backups = list(tmp_path.glob(".env.*.bak"))
    assert backups and all(_mode(b) == 0o600 for b in backups)


def test_refresh_env_writes_env_new_owner_only(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\n")
    os.chmod(env, 0o600)
    template = tmp_path / ".env.example"
    template.write_text("# a\nA=\nB=\n")
    out_file = tmp_path / ".env.new"
    out = _run("refresh-env.sh", env, TEMPLATE=str(template), OUT=str(out_file))
    assert out.returncode == 0, out.stdout + out.stderr
    assert _mode(out_file) == 0o600 and "A=1" in out_file.read_text()
