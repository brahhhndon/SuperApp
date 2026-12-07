"""Every API call the web app's screens make, as (file, method, path).

Read by test_partner_screens.py: a call the partner's allow-list refuses must be one a person has
looked at and kept from her screen. Paths are the code's own, with each `${...}` as `x1`.
"""
from __future__ import annotations

import os
import re
from typing import List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WEB = os.path.join(ROOT, "web", "src")

_CALL = re.compile(r"\b(dining|kitchen|city|career|trip|money|capture|today)\.(get|post|put|patch|del|upload)\(\s*"
                   r"(`[^`]*`|'[^']*'|\"[^\"]*\"|[A-Za-z_][\w.]*)")
_IMPORT = re.compile(r"import\s*\{([^}]*)\}\s*from\s*['\"][./]*shared/api\.js['\"]")
_ALIAS = re.compile(r"\b(dining|kitchen|city|career|trip|money|capture|today)\s+as\s+([A-Za-z_]\w*)")
_METHOD = {"get": "GET", "post": "POST", "put": "PUT", "patch": "PATCH", "del": "DELETE", "upload": "POST"}
# Date Night's own client: `name: (...) => request("/api/...", { method: "X" })`.
# NYC Today's client (sections/city/api.js): `export function name(...) { return request('/path', {method}) }`,
# or `const body = await request(...)`. Read from Nov 14, when Follows added a route refused to her.
_CITY = re.compile(r"export (?:async )?function (\w+)\([^)]*\)\s*\{(.*?)\n\}", re.S)
_CITY_REQUEST = re.compile(r"request\(\s*([`'\"])(.*?)\1(.*?)\)\s*;", re.S)
# An entry ends at the next entry, a comment line or a blank line (Nov 15: eight entries followed
# by a comment or a blank line were missed, `board` and `recordOutcome` among them).
_DINING = re.compile(r"\n\s+(\w+):\s*\([^)]*\)\s*=>\s*\n?\s*request\(\s*([`\"'])(.*?)\2(.*?)\)\s*,?[ \t]*"
                     r"(?=\n\s+\w+:|\n\s*//|\n[ \t]*\n|\n\};)", re.S)
# Clients made with clientFor(...) outside the section ones above (Nov 15: "That felt slow" called
# clientFor('usage') inline, which is refused to her, and the scan read none of these):
# `const api = clientFor('mail')` then `api.get(...)`, `clientFor('usage').post(...)` inline, and an exported
# one imported elsewhere (`import { api } from '../../shared/push.js'`).
_VERBS = r"(get|post|put|patch|del|upload)"
_ARG = r"(`[^`]*`|'[^']*'|\"[^\"]*\"|[A-Za-z_][\w.]*)"
_BOUND = re.compile(r"(export\s+)?(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*clientFor\(\s*(['\"`])([\w-]+)\3\s*\)")
_INLINE = re.compile(r"clientFor\(\s*(['\"`])([\w-]+)\1\s*\)\s*\.\s*" + _VERBS + r"\(\s*" + _ARG)
_ANY_IMPORT = re.compile(r"import\s*\{([^}]*)\}\s*from\s*['\"]([^'\"]+)['\"]")
# The calls that skip the section clients: apiFetch('/api/...') with a written path (Today's store), and
# shared/api.js's own request('section', path) helpers (review, schedules, the day, search).
_FETCH = re.compile(r"apiFetch\(\s*(`[^`]*`|'[^']*'|\"[^\"]*\")")
_REQUEST = re.compile(r"request\(\s*'([\w-]+)'\s*,\s*(`[^`]*`|'[^']*'|\"[^\"]*\")")
_METHOD_OPT = re.compile(r"method:\s*['\"](\w+)['\"]")
_API_JS = os.path.join("shared", "api.js")


def _path(raw: str) -> str:
    return re.sub(r"\$\{[^}]*\}", "x1", raw).split("?")[0]


def _sources():
    for folder, _, files in os.walk(WEB):
        for name in files:
            if name.endswith((".js", ".jsx")) and ".test." not in name:
                full = os.path.join(folder, name)
                yield os.path.relpath(full, WEB), open(full, encoding="utf-8").read()


def _resolve(rel: str, spec: str) -> str:
    """An import's file, relative to web/src (only relative imports can be ours)."""
    if not spec.startswith("."):
        return ""
    target = os.path.normpath(os.path.join(os.path.dirname(rel), spec))
    return target if target.endswith((".js", ".jsx")) else target + ".js"


def _option(text: str, start: int) -> str:
    """The `method:` written in the call that starts at `start`, else GET."""
    tail = text[start:start + 400]
    stop = min([i for i in (tail.find("apiFetch(", 1), tail.find("request(", 1), tail.find("\n}")) if i > 0] or [400])
    found = _METHOD_OPT.search(tail[:stop])
    return found.group(1).upper() if found else "GET"


def _target(base: str, arg: str) -> str:
    return base + _path(arg[1:-1]) if arg[0] in "`'\"" else "{}<{}>".format(base, arg)


def calls() -> List[Tuple[str, str, str]]:
    out = []
    sources = dict(_sources())
    exported = {rel: {m.group(2): m.group(4) for m in _BOUND.finditer(text) if m.group(1)}
                for rel, text in sources.items() if rel != _API_JS}
    for rel, text in sorted(sources.items()):
        # The clientFor clients this file can call: its own, and those it imports from another file.
        bound = {m.group(2): m.group(4) for m in _BOUND.finditer(text)} if rel != _API_JS else {}
        for imp in _ANY_IMPORT.finditer(text):
            theirs = exported.get(_resolve(rel, imp.group(2))) or {}
            for part in imp.group(1).split(","):
                bits = part.split()
                if bits and bits[0] in theirs:
                    bound[bits[-1]] = theirs[bits[0]]
        # Passed on under another name: `{ client = api } = {}` (push.js's functions take their client so
        # tests can swap it) or `const c = api`.
        for name, section in list(bound.items()):
            for other in re.findall(r"([A-Za-z_]\w*)\s*=\s*" + re.escape(name) + r"\b(?![\w.(])", text):
                bound.setdefault(other, section)
        if bound:
            bound_re = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, bound)) + r")\." + _VERBS + r"\(\s*" + _ARG)
            for m in bound_re.finditer(text):
                out.append((rel, _METHOD[m.group(2)], _target("/api/" + bound[m.group(1)], m.group(3))))
        for m in _INLINE.finditer(text):
            out.append((rel, _METHOD[m.group(3)], _target("/api/" + m.group(2), m.group(4))))
        for m in _FETCH.finditer(text):
            if m.group(1)[1:].startswith("/api/"):
                out.append((rel, _option(text, m.start()), _path(m.group(1)[1:-1])))
        if rel == _API_JS:
            for m in _REQUEST.finditer(text):
                out.append((rel, _option(text, m.start()), _target("/api/" + m.group(1), m.group(2))))
        # A client imported under another name (`import { trip as api } from '.../shared/api.js'`):
        # its calls are read as that section's (Trip's screens all do this; missed until Nov 13).
        aliases = {}
        for imp in _IMPORT.finditer(text):
            for section, alias in _ALIAS.findall(imp.group(1)):
                aliases[alias] = section
        calls_re = _CALL if not aliases else re.compile(
            r"\b(dining|kitchen|city|career|trip|money|capture|today|{})\.(get|post|put|patch|del|upload)\(\s*"
            r"(`[^`]*`|'[^']*'|\"[^\"]*\"|[A-Za-z_][\w.]*)".format("|".join(map(re.escape, aliases))))
        for m in calls_re.finditer(text):
            section, verb, arg = m.groups()
            section = aliases.get(section, section)
            path = "/api/{}{}".format(section, _path(arg[1:-1])) if arg[0] in "`'\"" else "/api/{}<{}>".format(section, arg)
            out.append((rel, _METHOD[verb], path))
        if rel == os.path.join("sections", "dining", "api.js"):
            for d in _DINING.finditer(text):
                method = re.search(r'method:\s*"(\w+)"', d.group(4))
                out.append((rel + ":" + d.group(1), method.group(1) if method else "GET",
                            _path(d.group(3)).replace("/api", "/api/dining", 1)))
        if rel == os.path.join("sections", "city", "api.js"):
            for fn in _CITY.finditer(text):
                req = _CITY_REQUEST.search(fn.group(2))
                if req:
                    method = re.search(r"method:\s*'(\w+)'", req.group(3))
                    out.append((rel + ":" + fn.group(1), method.group(1) if method else "GET",
                                "/api/city" + _path(req.group(2))))
    return sorted(set(out))
