"""verify-deploy.sh's image-age and /healthz checks (review Nov 15, server-deploy F3 and F10).

The helpers are sourced out of the script and run on their own, as
test_verify_access_state.py does for `access_state`."""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "verify-deploy.sh"

# A git hook runs these tests with GIT_DIR / GIT_INDEX_FILE pointing at the repository being
# committed; a `git` run in tmp_path with them still set acts on that repository instead (on Nov 15 it
# committed the hook's staged index as "code"). Every git and bash call here gets them removed.
_REPO_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY",
              "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR")


def _clean_env(**extra) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in _REPO_VARS}
    env.update(extra)
    return env


def _helpers() -> str:
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("say()  {")
    end = text.index('echo "── Code')
    return "FAIL=0\n" + text[start:end]


def _bash(program: str, cwd=None) -> str:
    out = subprocess.run(["bash", "-c", _helpers() + program], capture_output=True, text=True, timeout=20, cwd=cwd,
                         env=_clean_env())
    return out.stdout + out.stderr


# verify-deploy.sh runs on the server's host, where git is; the image has none (scripts/unraid-test.sh).
@pytest.mark.skipif(shutil.which("git") is None, reason="no git here (the image); verify-deploy runs on the host")
def test_a_commit_in_new_york_time_is_compared_in_utc(tmp_path):
    """Image built 10:00 EST (15:00Z); code committed at 12:00 EST (17:00Z). As strings
    cut to 19 characters it was 15:00 against 12:00 and the stale image passed."""
    env = {**_clean_env(), "GIT_AUTHOR_DATE": "2026-11-15T12:00:00-05:00",
           "GIT_COMMITTER_DATE": "2026-11-15T12:00:00-05:00", "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, env=_clean_env())
    (tmp_path / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "a.py"], cwd=tmp_path, check=True, env=_clean_env())
    subprocess.run(["git", "commit", "-qm", "code"], cwd=tmp_path, check=True, env=env)
    out = _bash('LAST=$(commit_utc a.py); echo "LAST=$LAST"\n'
                'image_predates "2026-11-15T15:00:00" "$LAST" && echo STALE || echo FRESH\n'
                'image_predates "2026-11-15T18:00:00" "$LAST" && echo STALE || echo FRESH\n', cwd=tmp_path)
    assert "LAST=2026-11-15T17:00:00" in out
    assert out.split().count("STALE") == 1 and out.split().count("FRESH") == 1


def test_no_shipped_commit_is_never_stale():
    assert "FRESH" in _bash('image_predates "2026-11-15T15:00:00" "" && echo STALE || echo FRESH\n')


def test_a_degraded_healthz_is_a_fail_naming_the_section():
    out = _bash('healthz_verdict \'{"ok": false, "status": "degraded", "sections": {}, "failed": ["career"]}\'\n'
                'echo "FAIL=$FAIL"\n')
    assert "FAIL" in out and '["career"]' in out and "FAIL=1" in out


def test_a_healthy_healthz_is_ok():
    out = _bash('healthz_verdict \'{"ok": true, "status": "ok", "sections": {}}\'\necho "FAIL=$FAIL"\n')
    assert "ok" in out and "FAIL=0" in out


def test_the_probe_prints_the_body_of_a_503():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "except urllib.error.HTTPError as e:" in text and '"$HEALTHZ_PY"' in text


@pytest.mark.skipif(shutil.which("git") is None, reason="no git here (the image); verify-deploy runs on the host")
def test_docker_created_with_an_offset_is_read_as_utc(tmp_path):
    """Unraid 7.3's Docker reports `.Created` in local time with an offset. Cut to 19
    characters, 15:52-05:00 read as 15:52Z, older than code committed at 18:49Z (Nov 19)."""
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, env=_clean_env())
    out = _bash('echo "A=$(utc_stamp 2026-11-19T15:52:29.735077107-05:00)"\n'
                'echo "B=$(utc_stamp 2026-11-19T20:52:29.123456789Z)"\n'
                'echo "C=$(utc_stamp 2026-11-19T23:30:00-05:00)"\n'
                'echo "D=$(utc_stamp "")"\n'
                'image_predates "$(utc_stamp 2026-11-19T15:52:29-05:00)" "2026-11-19T18:49:32" && echo STALE || echo FRESH\n',
                cwd=tmp_path)
    assert "A=2026-11-19T20:52:29" in out and "B=2026-11-19T20:52:29" in out
    assert "C=2026-11-20T04:30:00" in out and "D=\n" in out
    assert "FRESH" in out and "STALE" not in out


def test_a_failed_fetch_is_named_not_hidden():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "git fetch --quiet origin 2>/dev/null" not in text
    assert 'warn "git fetch origin"' in text


_EMBED_DOCKERFILE = """# syntax=docker/dockerfile:1.7
# A comment that mentions LLAMA_ARG_THREADS=99 is not a setting.
FROM ghcr.io/ggml-org/llama.cpp:server-b12464@sha256:5b43
ENV LLAMA_ARG_MODEL=/models/m.gguf \\
    LLAMA_ARG_CTX_SIZE=8192 \\
    LLAMA_ARG_THREADS=4
"""
_EMBED_ENV = "PATH=/usr/bin\nLLAMA_ARG_MODEL=/models/m.gguf\nLLAMA_ARG_CTX_SIZE=8192\nLLAMA_ARG_THREADS=4\n"


def _embedder_check(tmp_path, props, env=_EMBED_ENV, label="", dockerfile=_EMBED_DOCKERFILE):
    (tmp_path / "embedder").mkdir(exist_ok=True)
    (tmp_path / "embedder" / "Dockerfile").write_text(dockerfile)
    text = SCRIPT.read_text(encoding="utf-8")
    block = text[text.index("    EMBEDDER=super-app-embedder"):text.index('else\n    bad "container"')]
    (tmp_path / "props").write_text(props)
    (tmp_path / "env").write_text(env)
    stub = ('docker() { case "$*" in exec*) cat props ;; *Config.Env*) cat env ;; *Labels*) echo "%s" ;;'
            ' *) echo sha ;; esac; }\n' % label)
    return _bash(stub + block + 'echo "FAIL=$FAIL"\n', cwd=tmp_path)


def test_the_embedder_is_checked_by_its_build_not_its_date(tmp_path):
    """Second review Nov 20, #5: the image was dated against the last commit to
    embedder/, so a comment-only edit (every layer cached, same image, same date)
    was a FAIL that no rebuild could clear. Nothing here reads a date or git."""
    out = _embedder_check(tmp_path, '{"build_info":"b12464-d3c3e242","model_path":"/models/m.gguf"}')
    assert "FAIL=0" in out and "b12464, settings as embedder/Dockerfile" in out


def test_an_embedder_on_an_older_build_is_a_fail(tmp_path):
    out = _embedder_check(tmp_path, '{"build_info": "b12110-0a1b2c3d"}')
    assert "FAIL=1" in out and "running b12110, embedder/Dockerfile pins b12464" in out


def test_an_embedder_setting_the_image_lacks_is_a_fail(tmp_path):
    out = _embedder_check(tmp_path, '{"build_info":"b12464-d3c3e242"}',
                          env=_EMBED_ENV.replace("CTX_SIZE=8192", "CTX_SIZE=4096"))
    assert "FAIL=1" in out and "LLAMA_ARG_CTX_SIZE" in out and "LLAMA_ARG_THREADS" not in out


def test_the_image_label_stands_in_when_props_does_not_answer(tmp_path):
    assert "FAIL=0" in _embedder_check(tmp_path, "", label="server-b12464")
    out = _embedder_check(tmp_path, "")
    assert "FAIL=0" in out and "warn" in out and "not readable" in out
