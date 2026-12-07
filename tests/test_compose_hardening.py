"""The containers' privileges (review Nov 20, L3).

super-app starts as root only for docker-entrypoint.sh, so the capabilities
it keeps must be exactly the ones that script's commands use: one missing
and the container fails at boot, one extra and it is kept for nothing.
"""

from __future__ import annotations

import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SERVICES = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
ENTRYPOINT = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")

# Each capability, and the entrypoint command that needs it.
NEEDS = {"CHOWN": r"^\s*chown ", "DAC_OVERRIDE": r"^\s*mkdir ", "FOWNER": r"^\s*chmod ",
         "SETUID": r"^exec gosu ", "SETGID": r"^exec gosu "}


def _used():
    return {cap for cap, pattern in NEEDS.items() if re.search(pattern, ENTRYPOINT, re.M)}


def test_super_app_keeps_only_the_capabilities_its_entrypoint_uses():
    app = SERVICES["super-app"]
    assert app["cap_drop"] == ["ALL"]
    assert set(app["cap_add"]) == _used() == set(NEEDS)
    assert "no-new-privileges:true" in app["security_opt"]


# Shell words that start or join commands rather than being one. A `for` header's words are data.
_KEYWORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "!", "{", "}", "(", ")"}
_ALLOWED = {"mkdir", "chown", "cp", "chmod", "exec", "[", "test", "true", "set"}


def _root_commands(script: str) -> set:
    """Every command word the script runs: after `;`, `&&`, `||`, `|`, `then`, `do`, inside `$(...)` and
    backticks, and after `if`/`while` (second review: only each line's first word was read, and lines
    starting with `if` were skipped, so `if setfacl ...; then` or `mkdir x && mount y` was never seen)."""
    found = set()
    for raw in script.splitlines():
        line = re.sub(r"(^|\s)#.*", "", raw)
        for segment in re.split(r";|&&|\|\||\||\$\(|`|\)", line):
            words = segment.split()
            while words and words[0] in _KEYWORDS:
                words = words[1:]
            if not words or words[0] == "for" or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
                continue
            found.add(words[0])
    return found


def test_the_entrypoint_runs_nothing_else_as_root_that_would_need_a_capability():
    # A new root-time command (chgrp, setfacl, mount...) must come with its capability.
    commands = _root_commands(ENTRYPOINT)
    assert {"mkdir", "chown", "cp", "chmod", "exec"} <= commands
    assert commands <= _ALLOWED, commands - _ALLOWED


def test_the_scan_sees_commands_wherever_the_shell_runs_them():
    script = ("if setfacl -m u:99:rwx /data; then\n  echo ok\nfi\n"
              "mkdir -p /x && mount /dev/x /x\n"
              "owner=$(stat -c %u /data)\n"
              "[ -d /y ] || chgrp 100 /y\n"
              "for d in /a /b; do setcap cap_net_raw+ep \"$d\"; done\n"
              "while true; do capsh --print; done\n"
              "# a comment: mount nothing\n")
    assert {"setfacl", "echo", "mount", "stat", "chgrp", "setcap", "capsh"} <= _root_commands(script)
    assert not {"for", "if", "d", "#", "a"} & _root_commands(script)


def test_both_services_are_bounded():
    app, embedder = SERVICES["super-app"], SERVICES["embedder"]
    assert app["mem_limit"] and app["pids_limit"]
    assert embedder["mem_limit"] and embedder["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in embedder["security_opt"]


def test_the_app_users_home_exists_and_is_theirs():
    """Neon review Nov 22 #37: the Dockerfile set HOME=/home/app for the 99:100 user and
    the entrypoint chowned it, but nothing made it, so the chown failed quietly and
    $HOME did not exist (fontconfig, under WeasyPrint, keeps its cache there)."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    home = re.search(r"^ENV HOME=(\S+)", dockerfile, re.M).group(1)
    made = re.search(r"^RUN mkdir -p {}$".format(re.escape(home)), dockerfile, re.M)
    assert made and made.start() < dockerfile.index("ENTRYPOINT")
    assert re.search(r"^chown -R \"\$PUID:\$PGID\" .*{}".format(re.escape(home)), ENTRYPOINT, re.M)
