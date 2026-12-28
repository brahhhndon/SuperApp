#!/usr/bin/env python3
"""Point every route at hostile input and report every 500.

    .venv/bin/python scripts/fuzz-api.py                      # about a minute
    .venv/bin/python scripts/fuzz-api.py --only /api/dining   # one section

A 4xx is a route doing its job. A **500 is always a bug**: it means a value
reached code that could not cope with it, and the client is told "Internal Server
Error" for what is usually a bad field. `server/tests/test_merged.py` has guards
for this shape, and they run against the default configuration with the schemas
the tests know about; this asks the app itself what it accepts, which is how it
found one they did not.

It reads routes and body schemas from the app's own OpenAPI document, so a new
endpoint is covered the day it exists without anyone adding it here. The app
stopped serving that document on Nov 5 (it told anyone on the LAN every route),
so this loads the app and asks it directly.

**It starts its own copy and can reach no other.** It sends writes and deletes.
The app runs inside this process, set up as scripts/demo-seed.py does: empty
databases in a temporary directory, no `.env`, made-up records, and the network
blocked. It used to take an address, which could have been the deployment's.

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

A 502, 503 or 504 is usually the app saying, on purpose, that something outside
can't be reached or isn't set up, which is so for everything here. Those don't
fail the run, but their routes are named: one that needs nothing outside has
caught a fault of its own and called it that.

Routes that reach a model provider or a third-party site are skipped: their result
depends on the network rather than on the code.
"""

import argparse
import atexit
import contextlib
import importlib.util
import io
import json
import logging
import os
import re
import shutil
import signal
import sys
import tempfile
import urllib.parse
from collections import Counter
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PLACEHOLDERS = {
    "date": "2026-09-12", "filename": "nope.md", "event_key": "abc",
    "recipe_id": "1", "discovery_id": "1", "restaurant_id": "1", "alarm_id": "1",
    "role_id": "1", "id": "1", "name": "x", "path": "x", "section": "city",
    "night_id": "1", "schedule_id": "dining:nightly_backup", "achievement_id": "1",
}

SKIP = ("generate", "audit", "improve", "validate", "research", "/run", "scan",
        "suggest", "ai/", "sync", "reconcile", "import")

# Never finish by design: the change feed (server/sync_api.py).
STREAMS = ("/api/events",)
ANSWER_WITHIN = 60
ON_PURPOSE = (502, 503, 504)

NASTY_VALUES = ["", "0", "-1", "999999999999", "abc", "9e99", "null", "true",
                "' OR 1=1--", "<script>", "../../etc/passwd", "%00", "a" * 3000,
                "2026-13-45", "NaN", "-0", "1e-9", "\u0000", "\U0001F642"]

NASTY_BODIES = [None, "", "{}", "[]", "null", "0", '{"x":1}', "not json at all",
                '{"name":""}', '{"name":"' + "a" * 4000 + '"}',
                '{"date":"2026-13-45"}', '{"id":-1}', '{"events":"notalist"}',
                '{"neighborhood":"../../etc/passwd"}', '{"rating":99}',
                '[{"nested":[{"deep":[1,2,3]}]}]']


def stop_when_stuck(scratch):
    """End the run, naming the route, when one gives no answer in time."""
    def stuck(*_):
        print("%s had no answer after %d seconds. A route that never ends belongs in STREAMS; "
              "any other is a bug." % (" ".join(asking), ANSWER_WITHIN), file=sys.__stdout__, flush=True)
        shutil.rmtree(scratch, ignore_errors=True)
        os._exit(1)                    # the request can't be called off, so nothing after it can run

    signal.signal(signal.SIGALRM, stuck)


asking = ["", ""]                      # the method and path asked last


def request(client, method, path, body=None):
    asking[:] = method, path
    signal.alarm(ANSWER_WITHIN)
    data = None if body is None else body.encode("utf-8")
    code = client.request(method, path, content=data,
                          headers={"Content-Type": "application/json"}).status_code
    signal.alarm(0)
    return code


def fill(path):
    out = path
    for token in re.findall(r"\{([^}]+)\}", path):
        out = out.replace("{%s}" % token, PLACEHOLDERS.get(token.split(":")[0], "1"))
    return out


def own_copy():
    """The app, loaded here over an empty temporary directory with made-up records."""
    spec = importlib.util.spec_from_file_location("demo_seed", os.path.join(ROOT, "scripts", "demo-seed.py"))
    assert spec and spec.loader
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    tmp = tempfile.mkdtemp(prefix="superapp-fuzz-")
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    demo.clean_environment(tmp)
    # An empty build: what is asked here is the API.
    os.environ["STATIC_DIR"] = tmp
    demo.block_network()
    sys.path.insert(0, os.path.join(ROOT, "server"))
    sys.path.insert(0, ROOT)
    import main as server

    return demo, server.app, tmp


def hammer(client, spec):
    """Every pass over every route. Returns the counts and [(method, url, what was sent, code)]."""
    schemas = (spec.get("components") or {}).get("schemas") or {}
    paths = spec["paths"]
    failures = []
    counts = {"get": 0, "query": 0, "body": 0, "nulls": 0}

    def ask(method, url, what, query="", body=None):
        code = request(client, method, url + query, body)
        if code >= 500:
            failures.append((method, url, what, code))

    for path, ops in paths.items():
        if "get" in ops and path not in STREAMS:
            counts["get"] += 1
            url = fill(path)
            ask("GET", url, "-")
            for parameter in ops["get"].get("parameters", []):
                if parameter.get("in") != "query":
                    continue
                for value in NASTY_VALUES:
                    counts["query"] += 1
                    ask("GET", url, "%s=%r" % (parameter["name"], value[:40]),
                        query="?" + urllib.parse.urlencode({parameter["name"]: value}))

    for path, ops in paths.items():
        if any(token in path.lower() for token in SKIP):
            continue
        url = fill(path)
        for method, op in ops.items():
            if method.upper() not in ("POST", "PUT", "PATCH", "DELETE"):
                continue
            for body in NASTY_BODIES:
                counts["body"] += 1
                ask(method.upper(), url, (body or "")[:40], body=body)

            ref = (((op.get("requestBody") or {}).get("content") or {})
                   .get("application/json", {}).get("schema") or {}).get("$ref")
            if not ref:
                continue
            for field in (schemas.get(ref.rsplit("/", 1)[-1]) or {}).get("properties") or {}:
                counts["nulls"] += 1
                ask(method.upper(), url, "%s=null" % field, body=json.dumps({field: None}))
    return counts, failures


def main():
    parser = argparse.ArgumentParser(description="Hostile input for every route of a private copy of the app.")
    parser.add_argument("--only", default="/", metavar="PREFIX", help="routes that start with this")
    only = parser.parse_args().only
    # The app's log of thousands of refused requests; only what this prints matters.
    logging.disable(logging.CRITICAL)
    demo, app, scratch = own_copy()
    stop_when_stuck(scratch)
    from core.access import CSRF_HEADER, CSRF_VALUE
    from fastapi.testclient import TestClient

    # Without the header every write is refused before it reaches its route (core/access.py).
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False,
                    headers={CSRF_HEADER: CSRF_VALUE}) as client:
        today = date.today()
        demo.seed_dining(client, today)
        demo.seed_kitchen(client, today)
        demo.seed_career(client)
        demo.seed_city(client, today)
        demo.seed_trip(today)
        demo.seed_money(today)
        spec = app.openapi()
        spec = dict(spec, paths={path: ops for path, ops in spec["paths"].items() if path.startswith(only)})
        if not spec["paths"]:
            raise SystemExit("no route starts with %s" % only)
        with contextlib.redirect_stdout(io.StringIO()):      # NYC Today prints what each source said
            counts, failures = hammer(client, spec)

    print("%d GET routes, %d query values, %d hostile bodies, %d explicit nulls"
          % (counts["get"], counts["query"], counts["body"], counts["nulls"]))
    bugs = [f for f in failures if f[3] not in ON_PURPOSE]
    outside = Counter((method, url, code) for method, url, _, code in failures if code in ON_PURPOSE)
    if outside:
        print("\nSaid something outside was missing. Is that so for each of these?")
        for (method, url, code), times in sorted(outside.items()):
            print("  %-6s %-48s %4d times -> %s" % (method, url, times, code))
    if not bugs:
        print("\nno 500.")
        return 0
    print("\n%d answers of 500:" % len(bugs))
    for method, url, what, code in bugs:
        print("  %-6s %-48s %-34s -> %s" % (method, url, what, code))
    return 1


if __name__ == "__main__":
    sys.exit(main())
