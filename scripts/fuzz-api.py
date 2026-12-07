#!/usr/bin/env python3
"""Point every route at hostile input and report only the 5xx.

    python3 scripts/fuzz-api.py                       # http://127.0.0.1:8080
    python3 scripts/fuzz-api.py http://127.0.0.1:8127

A 4xx is a route doing its job. A **5xx is always a bug**: it means a value
reached code that could not cope with it, and the client is told "Internal Server
Error" for what is usually a bad field. `server/tests/test_merged.py` has guards
for this shape, and they run against the default configuration with the schemas
the tests know about; this asks the running app's own OpenAPI document what it
accepts, which is how it found one they did not.

It reads routes and body schemas from `/openapi.json`, so a new endpoint is
covered the day it exists without anyone adding it here.

**Run it against a throwaway instance.** It sends writes and deletes. Boot one
with its own empty data directory; never point it at the deployment.

Three passes:

  every GET            each route once, with placeholder path parameters
  query parameters     20 hostile values per documented query parameter
  request bodies       garbage bodies, then **null for every field of every
                       documented body schema**

That last pass is the one that matters, and it is the one this script was
rewritten to include. A hand-written corpus containing `{"name": null}` found
exactly one bug — `PATCH /api/dining/restaurants/1`, a 500 from
`IntegrityError: NOT NULL constraint failed`. Asking the schema for its fields and
nulling each in turn found that five more fields on three endpoints had the same
fault. The corpus was the limit, not the app.

Routes that reach a model provider or a third-party site are skipped: they spend
real budget and their result depends on the network rather than on the code.
"""

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

PLACEHOLDERS = {
    "date": "2026-09-12", "filename": "nope.md", "event_key": "abc",
    "recipe_id": "1", "discovery_id": "1", "restaurant_id": "1", "alarm_id": "1",
    "role_id": "1", "id": "1", "name": "x", "path": "x", "section": "city",
    "night_id": "1", "schedule_id": "dining:nightly_backup", "achievement_id": "1",
}

SKIP = ("generate", "audit", "improve", "validate", "research", "/run", "scan",
        "suggest", "ai/", "sync", "reconcile", "import")

NASTY_VALUES = ["", "0", "-1", "999999999999", "abc", "9e99", "null", "true",
                "' OR 1=1--", "<script>", "../../etc/passwd", "%00", "a" * 3000,
                "2026-13-45", "NaN", "-0", "1e-9", "\u0000", "\U0001F642"]

NASTY_BODIES = [None, "", "{}", "[]", "null", "0", '{"x":1}', "not json at all",
                '{"name":""}', '{"name":"' + "a" * 4000 + '"}',
                '{"date":"2026-13-45"}', '{"id":-1}', '{"events":"notalist"}',
                '{"neighborhood":"../../etc/passwd"}', '{"rating":99}',
                '[{"nested":[{"deep":[1,2,3]}]}]']


def request(base, method, path, body=None):
    data = None if body is None else body.encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception as exc:                      # a socket error is not a 5xx
        return type(exc).__name__


def fill(path):
    out = path
    for token in re.findall(r"\{([^}]+)\}", path):
        out = out.replace("{%s}" % token, PLACEHOLDERS.get(token.split(":")[0], "1"))
    return out


def main(base):
    base = base.rstrip("/")
    spec = json.loads(request_body(base + "/openapi.json"))
    schemas = (spec.get("components") or {}).get("schemas") or {}
    paths = spec["paths"]
    failures = []
    counts = {"get": 0, "query": 0, "body": 0, "nulls": 0}

    for path, ops in paths.items():
        if "get" in ops:
            counts["get"] += 1
            url = fill(path)
            code = request(base, "GET", url)
            if isinstance(code, int) and code >= 500:
                failures.append(("GET", url, "-", code))

            for parameter in ops["get"].get("parameters", []):
                if parameter.get("in") != "query":
                    continue
                for value in NASTY_VALUES:
                    counts["query"] += 1
                    query = urllib.parse.urlencode({parameter["name"]: value})
                    code = request(base, "GET", url + "?" + query)
                    if isinstance(code, int) and code >= 500:
                        failures.append(
                            ("GET", url, "%s=%r" % (parameter["name"], value[:40]), code))

    for path, ops in paths.items():
        if any(token in path.lower() for token in SKIP):
            continue
        url = fill(path)
        for method, op in ops.items():
            if method.upper() not in ("POST", "PUT", "PATCH", "DELETE"):
                continue
            for body in NASTY_BODIES:
                counts["body"] += 1
                code = request(base, method.upper(), url, body)
                if isinstance(code, int) and code >= 500:
                    failures.append((method.upper(), url, (body or "")[:40], code))

            ref = (((op.get("requestBody") or {}).get("content") or {})
                   .get("application/json", {}).get("schema") or {}).get("$ref")
            if not ref:
                continue
            fields = list((schemas.get(ref.rsplit("/", 1)[-1]) or {})
                          .get("properties") or {})
            for field in fields:
                counts["nulls"] += 1
                code = request(base, method.upper(), url,
                               json.dumps({field: None}))
                if isinstance(code, int) and code >= 500:
                    failures.append((method.upper(), url, "%s=null" % field, code))

    print("%d GET routes, %d query values, %d hostile bodies, %d explicit nulls"
          % (counts["get"], counts["query"], counts["body"], counts["nulls"]))
    if not failures:
        print("\nno 5xx.")
        return 0
    print("\n%d 5xx responses:" % len(failures))
    for method, url, what, code in failures:
        print("  %-6s %-48s %-34s -> %s" % (method, url, what, code))
    return 1


def request_body(url):
    with urllib.request.urlopen(url, timeout=30) as resp:
        return resp.read().decode("utf-8")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080"))
