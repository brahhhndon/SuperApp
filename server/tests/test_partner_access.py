"""The partner's access: identity and policy only (2026-11-11).

The owner's partner signs in with Google through Cloudflare Access and may use
Today, Date Night, Recipe Box, NYC Today, Trip and Money, and not Career. This is
the first of four slices and it settles *who is asking* and *what a partner may
call*, as an allow-list whose default is no (core/access.py PARTNER_RULES):

  * The owner is the owner wherever no one is told apart (a trusted network,
    loopback) and by his email, exactly as before.
  * A partner is only ever a verified token naming a listed partner email.
  * A partner is refused (403, `person-not-allowed`) at every route not named,
    in shadow mode too.

Her own profile (accents, saved searches, sent layouts) is kept per person
(core/prefs.py): what she saves is hers and never touches his. Money, Today and
Date Night's nights are refused to her in this slice on purpose:
each carries something (a private purchase's label, a surprise night's name,
Career, his Money signals) that later slices filter before opening it. The sweep
at the bottom fails on a route that is neither named here nor refused.
"""

from __future__ import annotations

import os
import re
import sys

import pytest
from fastapi.testclient import TestClient

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "server") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "server"))

OWNER_EMAIL = "owner@example.invalid"
PARTNER_EMAIL = "partner@example.invalid"
STRANGER_EMAIL = "stranger@example.invalid"
TAILNET_IP = "100.64.1.2"
OUTSIDE_IP = "203.0.113.9"
WRITE_HEADER = {"X-Requested-With": "XMLHttpRequest"}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    """A clean environment: every database in a temporary directory."""
    root = tmp_path_factory.mktemp("partner")
    values = {
        "DINING_DB_PATH": str(root / "dining.db"),
        "KITCHEN_DB_PATH": str(root / "kitchen.db"),
        "PUSH_DB_PATH": str(root / "push.db"),
        "DIGEST_DIR": str(root / "digests"),
        "SCHEDULES_DB_PATH": str(root / "schedules.db"),
        "TRIP_DB_PATH": str(root / "trip.db"),
        "MONEY_DB_PATH": str(root / "money.db"),
        "MONEY_SYNC_ENABLED": "false",
        "MIRROR_DB_PATH": str(root / "mirror.db"),
        "SEED_ON_STARTUP": "false",
        "BACKUP_ENABLED": "false",
        "BRIEF_PUSH_ENABLED": "false", "MODEL_CHECK_ENABLED": "false",
    }
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    yield values
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


@pytest.fixture(scope="module")
def app(env):
    """The merged app, started once.

    Trip and Money migrate their database the first time anything in the process
    boots them (`_booted`), so when another test module got there first this
    module's databases would never be migrated. Resetting the flags makes the
    start below migrate these ones, whatever ran before; they are put back after.
    """
    import main
    from apps.money import db as money_db
    from apps.trip import db as trip_db

    before = (money_db._booted, trip_db._booted)
    money_db._booted = trip_db._booted = False
    with TestClient(main.app):       # runs startup once, so every router is mounted and migrated
        yield main.app
    money_db._booted, trip_db._booted = before


@pytest.fixture
def gate(monkeypatch, app):
    """Enforcing, as deployed: the tunnel verifies a token, the tailnet is trusted.

    The verifier answers by token: "owner", "partner" and "stranger" name the
    three emails; anything else fails verification.
    """
    import main
    from core import access

    for name, value in {
        "CF_TEAM_DOMAIN": "someteam", "CF_ACCESS_AUD": "aud",
        "CF_ACCESS_ALLOWED_EMAILS": OWNER_EMAIL,
        "CF_ACCESS_PARTNER_EMAILS": PARTNER_EMAIL,
        "TRUSTED_NETWORKS": "100.64.0.0/10",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("TRUST_LOOPBACK", raising=False)
    monkeypatch.setattr(main, "_shadow", None)

    emails = {"owner": OWNER_EMAIL, "partner": PARTNER_EMAIL, "stranger": STRANGER_EMAIL}

    def verify(token, cfg):
        if token not in emails:
            raise ValueError("bad token")
        return {"email": emails[token]}

    monkeypatch.setattr(access, "verify_jwt", verify)
    return app


def tunnel(app, token, ip=OUTSIDE_IP):
    """A client arriving through the tunnel with this Access token."""
    return TestClient(app, client=(ip, 5000), headers={**WRITE_HEADER, "Cf-Access-Jwt-Assertion": token})


@pytest.fixture
def partner(gate):
    return tunnel(gate, "partner")


@pytest.fixture
def owner(gate):
    return tunnel(gate, "owner")


def refused(response, rule="person-not-allowed"):
    return response.status_code == 403 and response.json().get("rule") == rule


# What the partner may call: this list, exactly. A route added under an open
# prefix (Recipe Box, NYC Today, Trip, timers) opens to her the moment it exists,
# so it must be added here by a person who has thought about her seeing it.
PARTNER_OPEN = [
    "DELETE /api/city/follows/{follow_id}",
    "DELETE /api/city/saved/{event_key}",
    "DELETE /api/dining/calendar/blocks/{block_id}",
    "DELETE /api/dining/planned-nights/by-date/{target}",
    "DELETE /api/dining/planned-nights/{night_id}",
    "DELETE /api/dining/scans/{scan_id}",
    "DELETE /api/kitchen/planned/{planned_id}",
    "DELETE /api/kitchen/recipes/{recipe_id}",
    "DELETE /api/kitchen/recipes/{recipe_id}/cook-log/{log_id}",
    "DELETE /api/kitchen/shopping/items/{item_id}",
    "DELETE /api/money/goals/{goal_id}",
    "DELETE /api/money/goals/{goal_id}/amounts/{amount_id}",
    "DELETE /api/money/logins/{login_id}",
    "DELETE /api/money/rules/{rule_id}",
    "DELETE /api/money/shop-tags/{rule_id}",
    "DELETE /api/money/tags/{tag_id}",
    "DELETE /api/money/transactions/{tx_id}/repeats",
    "DELETE /api/money/trips/{trip_id}",
    "DELETE /api/timers/{timer_id}",
    "DELETE /api/trip/places/{place_id}",
    "DELETE /api/trip/stops/{stop_id}",
    "GET /api/attention",
    "GET /api/brief",
    "GET /api/city/boroughs",
    "GET /api/city/digests",
    "GET /api/city/digests/{filename:path}",
    "GET /api/city/follows",
    "GET /api/city/saved",
    "GET /api/city/sources",
    "GET /api/day/{date}",
    "GET /api/today/feedback",
    "DELETE /api/today/feedback/{row_id}",
    "POST /api/today/triage",
    "POST /api/today/triage/undo",
    "PUT /api/today/mode",
    "PUT /api/today/shutdown",
    "GET /api/dining/alarms",
    # The airport board (2026-11-14): her own targets, never a surprise's, and her own history.
    "GET /api/dining/board",
    "GET /api/dining/board/history",
    # Her own Google Calendar (2026-11-14): its state, and the consent's round-trip.
    "GET /api/dining/alarms/calendar",
    "GET /auth/my-calendar/start",
    "GET /auth/my-calendar/callback",
    "GET /api/dining/calendar/blocks",
    "GET /api/dining/calendar/months",
    "GET /api/dining/calendar/sync/status",
    "GET /api/dining/discoveries",
    "GET /api/dining/discoveries/run/progress",
    "GET /api/dining/discoveries/status",
    "GET /api/dining/discoveries/{discovery_id}",
    "GET /api/dining/drop-checks/pending",
    "GET /api/dining/drop-checks/{restaurant_id}",
    "GET /api/dining/first-screen",
    "GET /api/dining/launchpad/next",
    "GET /api/dining/launchpad/upcoming",
    "GET /api/dining/nights/{target}",
    "GET /api/dining/planned-nights",
    "GET /api/dining/planned-nights/{night_id}",
    "GET /api/dining/prime-speed",
    "GET /api/dining/restaurants",
    "GET /api/dining/restaurants/{restaurant_id}",
    "GET /api/dining/restaurants/{restaurant_id}/nights",
    "GET /api/dining/scans",
    "GET /api/dining/scans/summary",
    "GET /api/events",
    "GET /api/home",
    # The free rungs and their model families, for the Recipe Box's "Validate
    # with…" label (AI review Nov 19): provider names only, nothing of his.
    "GET /api/kitchen/generate/providers",
    "GET /api/kitchen/pantry",
    "GET /api/kitchen/pantry/",
    "GET /api/kitchen/planned",
    "GET /api/kitchen/recipes",
    "GET /api/kitchen/recipes/",
    # The trash: hers only (kitchen repo.list_trash); she restores what she added.
    "GET /api/kitchen/recipes/trash",
    "GET /api/kitchen/recipes/{recipe_id}",
    "GET /api/kitchen/recipes/{recipe_id}/cook-log",
    "GET /api/kitchen/recipes/{recipe_id}/cook-log/",
    "GET /api/kitchen/shopping",
    "GET /api/kitchen/shopping-list",
    "GET /api/me",
    "GET /api/money/accounts/{account_id}/balances",
    "GET /api/money/activity",
    "GET /api/money/ask/{job_id}",
    "GET /api/money/cards",
    "GET /api/money/cashflow",
    "GET /api/money/categories",
    "GET /api/money/debts",
    "GET /api/money/forecast",
    "GET /api/money/goals",
    "GET /api/money/holdings",
    "GET /api/money/holdings/summary",
    "GET /api/money/holdings/{security_id}",
    "GET /api/money/left-to-spend",
    "GET /api/money/month-review",
    "GET /api/money/month-review/months",
    "GET /api/money/net-worth",
    "GET /api/money/net-worth/days",
    "GET /api/money/overview",
    "GET /api/money/recurring",
    "GET /api/money/recurring/calendar",
    "GET /api/money/recurring/{stream_id}",
    "GET /api/money/review",
    "GET /api/money/review/need",
    "GET /api/money/rules",
    "GET /api/money/safe",
    "GET /api/money/settings",
    "GET /api/money/shops/{shop_key}",
    "GET /api/money/signals",
    "GET /api/money/spending",
    "GET /api/money/spending/category",
    "GET /api/money/spending/category/purchases",
    "GET /api/money/spending/days",
    "GET /api/money/spending/flow",
    "GET /api/money/spending/shops",
    "GET /api/money/staking",
    "GET /api/money/status",
    "GET /api/money/tags",
    "GET /api/money/transactions/{tx_id}",
    "GET /api/money/transactions/{tx_id}/repeats",
    "GET /api/money/transactions/{tx_id}/rule",
    "GET /api/money/transactions/{tx_id}/split",
    "GET /api/money/transactions/{tx_id}/tags",
    "GET /api/money/trips",
    "GET /api/money/who-paid",
    "GET /api/money/who-saved",
    "GET /api/money/with-partner",
    "GET /api/money/work",
    "GET /api/money/work/chart",
    "GET /api/money/work/trips",
    "GET /api/money/yearly",
    "GET /api/prefs/accents",
    "GET /api/prefs/layouts",
    "GET /api/prefs/searches",
    "GET /api/push/status",
    "GET /api/timers",
    "GET /api/trip/bookings",
    "GET /api/trip/digest",
    "GET /api/trip/flights",
    "GET /api/trip/fx",
    "GET /api/trip/gist/{page_id}",
    "POST /api/trip/nearby",
    "GET /api/trip/pages/{page_id}/body",
    "GET /api/trip/places",
    "GET /api/trip/plan",
    "GET /api/trip/research",
    "GET /api/trip/status",
    "GET /api/trip/stops/{stop_id}/tickets",
    "GET /api/trip/transit/legs",
    "GET /api/trip/trips",
    "GET /api/trip/weather",
    "GET /api/week-strip",
    "PATCH /api/dining/board/target",
    "PATCH /api/dining/planned-nights/{night_id}",
    "PATCH /api/dining/restaurants/{restaurant_id}",
    # Item by item, so two phones do not overwrite each other; her own star and heart.
    "PATCH /api/kitchen/pantry",
    "PATCH /api/kitchen/pantry/",
    "PATCH /api/kitchen/planned/{planned_id}",
    "PATCH /api/kitchen/recipes/{recipe_id}",
    "PATCH /api/kitchen/shopping/items/{item_id}",
    "PATCH /api/money/accounts/{account_id}",
    "PATCH /api/money/categories/{category_id}",
    "PATCH /api/money/goals/{goal_id}",
    "PATCH /api/money/recurring/{stream_id}",
    "PATCH /api/money/rules/{rule_id}",
    "PATCH /api/money/settings",
    "PATCH /api/money/tags/{tag_id}",
    "PATCH /api/money/transactions/{tx_id}",
    "PATCH /api/trip/stops/{stop_id}",
    "PATCH /api/trip/trips/{trip_id}",
    "POST /api/city/digest",
    "POST /api/city/event.ics",
    "POST /api/city/events",
    "POST /api/city/follows",
    # Undo of her own unfollow (2026-11-15): the token is hers alone.
    "POST /api/city/follows/restore",
    "POST /api/city/saved",
    "POST /api/city/venues/locate",
    "POST /api/dining/alarms/calendar/disconnect",
    "POST /api/dining/alarms/sync",
    "POST /api/dining/board/notify",
    "POST /api/dining/board/outcome",
    "POST /api/dining/calendar/blocks",
    "POST /api/dining/calendar/sync",
    "POST /api/dining/drop-checks",
    "POST /api/dining/drop-checks/{restaurant_id}/accept",
    "POST /api/dining/planned-nights",
    "POST /api/dining/planned-nights/{night_id}/confirm",
    "POST /api/dining/scans",
    "POST /api/dining/scans/live",
    "POST /api/dining/scans/queue",
    "POST /api/kitchen/generate/components",
    "POST /api/kitchen/generate/ideas",
    "POST /api/kitchen/generate/validate",
    "POST /api/kitchen/planned",
    "POST /api/kitchen/recipes",
    "POST /api/kitchen/recipes/",
    "POST /api/kitchen/recipes/{recipe_id}/audit",
    "POST /api/kitchen/recipes/{recipe_id}/cook-log",
    "POST /api/kitchen/recipes/{recipe_id}/cook-log/",
    "POST /api/kitchen/recipes/{recipe_id}/fetch-photo",
    "POST /api/kitchen/recipes/{recipe_id}/improve",
    "POST /api/kitchen/recipes/trash/{recipe_id}/restore",
    "POST /api/kitchen/shopping/build",
    "POST /api/kitchen/shopping/clear-checked",
    "POST /api/kitchen/shopping/items",
    "POST /api/kitchen/shopping/restore",
    "POST /api/money/ask",
    "POST /api/money/categories",
    "POST /api/money/categories/order",
    "POST /api/money/goals",
    "POST /api/money/goals/{goal_id}/amounts",
    "POST /api/money/goals/{goal_id}/restore",
    "POST /api/money/goals/{goal_id}/undo",
    "POST /api/money/link/exchange",
    "POST /api/money/link/token",
    "POST /api/money/logins/{login_id}/reconnected",
    "POST /api/money/recurring/{stream_id}/bill",
    "POST /api/money/recurring/{stream_id}/bill/undo",
    "POST /api/money/recurring/{stream_id}/edit",
    "POST /api/money/recurring/{stream_id}/edit/undo",
    "POST /api/money/recurring/{stream_id}/together",
    "POST /api/money/recurring/{stream_id}/together/undo",
    "POST /api/money/review/accept",
    "POST /api/money/review/accept-all",
    "POST /api/money/review/unaccept",
    "POST /api/money/rules",
    "POST /api/money/rules/preview",
    "POST /api/money/search",
    "POST /api/money/shops/find",
    "POST /api/money/shops/tag",
    "POST /api/money/sync",
    "POST /api/money/transactions/batch",
    "POST /api/money/transactions/batch/preview",
    "POST /api/money/transactions/batch/undo",
    "POST /api/money/transactions/{tx_id}/repeats",
    "POST /api/money/transactions/{tx_id}/repeats/undo",
    "POST /api/money/transactions/{tx_id}/split/undo",
    "POST /api/money/trips",
    "POST /api/push/prefs",
    "POST /api/push/subscribe",
    "POST /api/push/test",
    "POST /api/push/unsubscribe",
    "POST /api/search",
    "POST /api/trip/menu",
    "POST /api/trip/places",
    "POST /api/trip/places/{place_id}/live",
    "POST /api/trip/places/{place_id}/status",
    "POST /api/trip/research/{kind}",
    "POST /api/trip/stops",
    "POST /api/trip/stops/{stop_id}/booked",
    "POST /api/trip/stops/{stop_id}/booked/undo",
    "POST /api/trip/stops/{stop_id}/reservation",
    "POST /api/trip/stops/{stop_id}/restore",
    "POST /api/trip/sync",
    "POST /api/trip/transit/leave",
    "POST /api/trip/trips",
    "POST /api/trip/trips/geocode",
    "POST /api/trip/trips/{trip_id}/setup",
    "POST /api/trip/trips/{trip_id}/trash",
    "PUT /api/dining/restaurants/{restaurant_id}/vote",
    "PUT /api/kitchen/pantry",
    "PUT /api/kitchen/pantry/",
    "PUT /api/kitchen/recipes/{recipe_id}",
    "PUT /api/kitchen/recipes/{recipe_id}/cook-log/{log_id}",
    "PUT /api/money/transactions/{tx_id}/split",
    "PUT /api/money/transactions/{tx_id}/tags",
    "PUT /api/prefs/accents",
    "PUT /api/prefs/layouts/{scope}",
    "PUT /api/prefs/searches/{section}",
    "PUT /api/timers/{timer_id}",
]


def _flat_routes(app):
    """Every route as `(path, route)`, prefixes applied. FastAPI stopped flattening
    included routers into `app.routes`, so an included router is walked into
    (the same walk as test_merged.py's)."""
    out = []

    def walk(routes, prefix=""):
        for route in routes:
            inner = getattr(route, "original_router", None)
            if inner is not None:
                context = getattr(route, "include_context", None)
                walk(inner.routes, prefix + (getattr(context, "prefix", "") or ""))
                continue
            path = getattr(route, "path", None)
            if path is not None:
                out.append((prefix + path, route))

    walk(app.routes)
    return out


def _gated_routes(app):
    """Every `(method, path pattern)` the gate judges."""
    seen = set()
    for path, route in _flat_routes(app):
        if not path.startswith(("/api/", "/auth/", "/hooks/")):
            continue
        for method in getattr(route, "methods", None) or ():
            if method not in ("HEAD", "OPTIONS"):
                seen.add((method, path))
    return sorted(seen, key=lambda mp: (mp[1], mp[0]))


def _filled(path):
    return re.sub(r"\{[^}]+\}", "1", path)


# ── Who is asking ────────────────────────────────────────────────────────────


class TestWhoIsAsking:
    def test_the_owners_email_is_the_owner(self, owner):
        body = owner.get("/api/me").json()
        assert body["person"] == "owner" and body["email"] == OWNER_EMAIL

    def test_a_listed_partner_email_is_the_partner(self, partner):
        body = partner.get("/api/me").json()
        assert body["person"] == "partner" and body["email"] == PARTNER_EMAIL

    def test_the_owner_has_every_section_and_the_partner_every_one_but_career(self, owner, partner):
        assert owner.get("/api/me").json()["sections"] == [
            "today", "dining", "kitchen", "city", "trip", "money", "career"]
        # Money (PR 2), Today and Date Night (PR 3): the six she was given, and never Career.
        assert partner.get("/api/me").json()["sections"] == ["today", "dining", "kitchen", "city", "trip", "money"]

    def test_the_owners_name_for_her_screen_is_a_setting_and_never_blank(self, owner, partner, monkeypatch):
        monkeypatch.delenv("ACCESS_OWNER_NAME", raising=False)
        assert partner.get("/api/me").json()["owner_name"] == "Owner"
        monkeypatch.setenv("ACCESS_OWNER_NAME", "  Sam  ")
        assert partner.get("/api/me").json()["owner_name"] == "Sam"
        monkeypatch.setenv("ACCESS_OWNER_NAME", "   ")
        assert owner.get("/api/me").json()["owner_name"] == "Owner"

    def test_the_partners_name_for_his_screen_is_a_setting_and_never_blank(self, owner, monkeypatch):
        monkeypatch.delenv("ACCESS_PARTNER_NAME", raising=False)
        assert owner.get("/api/me").json()["partner_name"] == "Partner"
        monkeypatch.setenv("ACCESS_PARTNER_NAME", "  Alex ")
        assert owner.get("/api/me").json()["partner_name"] == "Alex"

    def test_an_email_on_neither_list_is_refused_at_the_door(self, gate):
        assert refused(tunnel(gate, "stranger").get("/api/me"), "email-not-allowed")

    def test_a_token_that_fails_verification_is_nobody(self, gate):
        assert refused(tunnel(gate, "forged").get("/api/me"), "token-invalid")

    def test_the_tailnet_is_the_owner(self, gate):
        """She must not join it: a tailnet request carries no identity and is his."""
        client = TestClient(gate, client=(TAILNET_IP, 5000), headers=WRITE_HEADER)
        assert client.get("/api/me").json() == {"person": "owner", "email": None, "owner_name": "Owner",
                                                 "partner_name": "Partner", "sections": [
            "today", "dining", "kitchen", "city", "trip", "money", "career"]}
        assert client.get("/api/career/stats").status_code == 200

    def test_a_plain_email_header_is_never_read(self, gate):
        """Anything that can reach the port can write a header: only a signature counts."""
        spoof = {**WRITE_HEADER, "Cf-Access-Authenticated-User-Email": OWNER_EMAIL,
                 "X-Forwarded-For": TAILNET_IP, "X-Real-IP": TAILNET_IP}
        assert refused(TestClient(gate, client=(OUTSIDE_IP, 5000), headers=spoof).get("/api/me"), "no-token")

    def test_a_partner_token_with_spoofed_headers_is_still_the_partner(self, gate):
        spoof = {**WRITE_HEADER, "Cf-Access-Jwt-Assertion": "partner",
                 "Cf-Access-Authenticated-User-Email": OWNER_EMAIL, "X-Forwarded-For": TAILNET_IP,
                 "X-Person": "owner"}
        client = TestClient(gate, client=(OUTSIDE_IP, 5000), headers=spoof)
        assert client.get("/api/me").json()["person"] == "partner"
        assert refused(client.get("/api/career/stats"))

    def test_an_address_on_both_lists_is_refused(self, gate, monkeypatch):
        monkeypatch.setenv("CF_ACCESS_PARTNER_EMAILS", "{},{}".format(PARTNER_EMAIL, OWNER_EMAIL))
        assert refused(tunnel(gate, "owner").get("/api/me"), "email-ambiguous")
        assert refused(tunnel(gate, "partner").get("/api/me"), "email-ambiguous") is False   # hers alone is fine

    def test_the_person_reaches_code_with_no_request_in_hand(self, gate, monkeypatch):
        """`viewer()` is what a privacy filter or a search will ask in the later slices."""
        import main
        from core import access

        monkeypatch.setattr(main, "sections_for", lambda person: [access.viewer(), person])
        assert tunnel(gate, "partner").get("/api/me").json()["sections"] == ["partner", "partner"]
        assert tunnel(gate, "owner").get("/api/me").json()["sections"] == ["owner", "owner"]
        assert access.viewer() == "owner"        # and the next request, or a job, starts as the owner

    def test_whoami_does_not_hand_the_partner_the_owners_allow_list(self, gate):
        mine = tunnel(gate, "owner").get("/whoami").json()
        hers = tunnel(gate, "partner").get("/whoami").json()
        assert mine["person"] == "owner" and mine["allowed_emails"] == [OWNER_EMAIL]
        assert hers["person"] == "partner" and "allowed_emails" not in hers and "trusted_networks" not in hers


# ── What the partner may call ────────────────────────────────────────────────


REFUSED_TO_THE_PARTNER = [
    # Career, whole.
    ("GET", "/api/career/profile"), ("GET", "/api/career/stats"), ("GET", "/api/career/coach"),
    # His own machinery and records.
    ("GET", "/api/capture"), ("POST", "/api/capture"), ("POST", "/api/capture/image"),
    ("GET", "/api/schedules"), ("POST", "/api/schedules/x/run"),
    ("GET", "/api/mcp"), ("POST", "/api/mcp"), ("GET", "/api/ai-log"), ("GET", "/api/review"),
    ("GET", "/api/usage"), ("GET", "/api/vitals"), ("GET", "/api/widgets"), ("GET", "/api/access-shadow"),
    ("GET", "/api/nights/costs"), ("POST", "/api/undo"),
    # A page he sends to his other devices.
    ("POST", "/api/handoff"),
    # Today (PR 3) is open with its filters; the ones that are not.
    ("GET", "/api/search"), ("POST", "/api/attention/act"), ("POST", "/api/review/done"), ("PUT", "/api/review/goals"),
    # Date Night's tools and its writes: the calendar hold is made and removed on HIS Google
    # Calendar; the rest is his tooling, his quota or his settings.
    ("POST", "/api/dining/restaurants"), ("DELETE", "/api/dining/restaurants/1"),
    ("GET", "/api/dining/restaurants/export"), ("GET", "/api/dining/restaurants/measure-all"),
    ("POST", "/api/dining/restaurants/measure-all"), ("POST", "/api/dining/restaurants/import"),
    # Check our nights is the owner's only (his choice, 2027-01-02), though Check now is open to her.
    ("POST", "/api/dining/restaurants/1/check-nights"),
    ("GET", "/api/dining/settings"), ("PATCH", "/api/dining/settings"), ("GET", "/api/dining/backups"),
    ("POST", "/api/dining/planned-nights/1/hold"), ("DELETE", "/api/dining/planned-nights/1/hold"),
    ("POST", "/api/dining/planned-nights/export.ics/confirm"), ("POST", "/api/dining/planned-nights/1/confirm/2"),
    ("GET", "/api/dining/planned-nights/1/confirm"), ("POST", "/api/dining/planned-nights/1%3F/confirm"),
    # Date Night's tools are hers (2026-11-13); which calendars, discoveries' decisions and the
    # prime-speed recompute stay his.
    ("GET", "/api/dining/calendar/available"), ("PATCH", "/api/dining/calendar/blocks/1"),
    ("POST", "/api/dining/discoveries/1/approve"), ("POST", "/api/dining/discoveries/run"),
    ("POST", "/api/dining/discoveries/1/dismiss"), ("POST", "/api/dining/discoveries/1/snooze"),
    ("POST", "/api/dining/discoveries/1/research"), ("POST", "/api/dining/prime-speed/recompute"),
    # Push: a phone is hers or his, and what is not a push route is not hers.
    ("GET", "/api/push/subscriptions"),
    # Money (PR 2): she sees it, all of it, except what is his privacy or his connections: Private,
    # Renamed, Merged, Your changes, Heads-up, Face ID, the subscription audit, the Coinbase key, a
    # sync of every bank, the export. (Since 2026-11-14 her own goals, trips, cushion and payday, and
    # Ask Money on her own accounts, are hers: test_partner_own_money.py.)
    ("GET", "/api/money/private-shops"), ("GET", "/api/money/shop-names"), ("GET", "/api/money/changes"),
    ("GET", "/api/money/heads-up"), ("GET", "/api/money/face-id"), ("POST", "/api/money/face-id/register"),
    ("GET", "/api/money/transactions/1/unlocked"),
    ("POST", "/api/money/face-id/unlock"), ("POST", "/api/money/face-id/begin"),
    ("DELETE", "/api/money/face-id/devices/1"), ("GET", "/api/money/labels"),
    ("GET", "/api/money/shop-merges"), ("POST", "/api/money/shop-merges"), ("POST", "/api/money/name-rules"),
    ("POST", "/api/money/shop-names"), ("POST", "/api/money/private-shops"), ("POST", "/api/money/private-shops/stop"),
    ("POST", "/api/money/heads-up"), ("GET", "/api/money/transactions/1/shop-private"),
    ("POST", "/api/money/transactions/1/private"), ("DELETE", "/api/money/transactions/1/private"),
    ("POST", "/api/money/transactions/1/name"), ("POST", "/api/money/transactions/1/name/undo"),
    ("POST", "/api/money/audit"), ("GET", "/api/money/audit"),
    ("POST", "/api/money/coinbase"), ("POST", "/api/money/activity/export"),
    # What a bank connected again sent that may be here already, and a connection he ends at Plaid himself.
    ("GET", "/api/money/logins/1/matches"), ("POST", "/api/money/logins/1/matches/1"),
    ("POST", "/api/money/ending/1/done"),
    # What costs the owner or writes to his accounts.
    ("GET", "/api/city/backups"), ("POST", "/api/city/backups"), ("GET", "/api/city/access-shadow"),
    ("GET", "/api/city/health/sources"), ("GET", "/api/trip/calendar"), ("POST", "/api/trip/calendar"),
    # His Lidarr library is his: she follows by hand.
    ("POST", "/api/city/follows/lidarr"), ("POST", "/api/city/follows/lidarr/undo"),
    # Which trip is current is the owner's choice, and a look at Travel Plans costs Notion requests.
    ("POST", "/api/trip/trips/1/pin"), ("DELETE", "/api/trip/trips/pin"), ("POST", "/api/trip/trips/refresh"),
    # (Making, changing and trashing a trip are open to her since 2026-11-12, each checked as hers: see PARTNER_OPEN.)
    # Bookings from mail (2026-11-14): the Unfiled tray may hold the surprise; filing, the itinerary confirm and
    # dismissing are his; the flight-status budget is his AeroAPI account's spend.
    ("GET", "/api/trip/bookings/unfiled"), ("POST", "/api/trip/bookings/1/file"),
    ("POST", "/api/trip/bookings/1/add"), ("POST", "/api/trip/bookings/1/dismiss"),
    ("POST", "/api/trip/bookings/1/change"),
    ("GET", "/api/trip/flights/settings"), ("POST", "/api/trip/flights/settings"),
    # Auth, hooks, and anything that is not a route.
    ("GET", "/auth/google/login"), ("GET", "/api/dining/auth/google/status"), ("GET", "/api/nope"),
]


class TestWhatThePartnerMayCall:
    @pytest.mark.parametrize("method,path", REFUSED_TO_THE_PARTNER)
    def test_refused(self, partner, method, path):
        r = partner.request(method, path, json={} if method in ("POST", "PUT", "PATCH") else None)
        assert refused(r), (method, path, r.status_code, r.text[:120])

    @pytest.mark.parametrize("method,path", REFUSED_TO_THE_PARTNER)
    def test_the_policy_never_refuses_the_owner_anything(self, method, path):
        from core import access

        assert access.allows("owner", method, path)

    @pytest.mark.parametrize("path", [
        "/api/career/stats", "/api/home", "/api/brief", "/api/attention", "/api/schedules", "/api/money/overview",
        "/api/day/2031-11-07", "/api/dining/first-screen", "/api/dining/calendar/months",
        "/api/money/private-shops", "/api/dining/planned-nights", "/api/dining/settings", "/api/review",
        "/api/prefs/layouts", "/api/city/backups", "/api/access-shadow",
    ])
    def test_the_owner_is_served_as_before(self, owner, path):
        """Owner unchanged: read-only routes only (nothing is run for this), and none is
        refused on person grounds. Whatever else the route answers is its own."""
        r = owner.get(path)
        assert not refused(r) and r.status_code != 403, (path, r.status_code, r.text[:100])

    @pytest.mark.parametrize("path", [
        "/api/me", "/api/kitchen/recipes", "/api/kitchen/shopping-list", "/api/kitchen/shopping", "/api/timers",
        "/api/city/saved",
        "/api/prefs/accents", "/api/prefs/searches", "/api/prefs/layouts",
        "/api/city/boroughs", "/api/trip/plan", "/api/trip/status", "/api/dining/restaurants",
        # Today and Date Night (PR 3), each served to her with its filter.
        "/api/home", "/api/brief", "/api/attention", "/api/day/2031-11-07",
        "/api/dining/first-screen", "/api/dining/planned-nights", "/api/dining/calendar/months",
        "/api/dining/calendar/blocks", "/api/dining/alarms", "/api/dining/scans", "/api/dining/scans/summary",
        "/api/dining/launchpad/upcoming", "/api/push/status",
    ])
    def test_open(self, partner, path):
        assert partner.get(path).status_code == 200, path

    def test_a_trip_edit_is_open_and_the_calendar_it_would_write_to_is_not(self, partner):
        assert not refused(partner.post("/api/trip/stops", json={}))
        assert not refused(partner.patch("/api/trip/stops/1", json={}))
        assert refused(partner.post("/api/trip/calendar", json={}))

    @pytest.mark.parametrize("path", ["/api/trip/stops/1/restore", "/api/trip/stops/1/booked/undo"])
    def test_undoing_a_removal_or_a_booking_is_open_to_both(self, partner, owner, path):
        """Whose change it was is the route's to check (apps/trip/tests/test_undo.py)."""
        assert not refused(partner.post(path, json={}))
        assert not refused(owner.post(path, json={}))

    @pytest.mark.parametrize("path", ["/api/trip/stops/1/undo", "/api/trip/stops/1/restore/all", "/api/trip/places/1/restore",
                                      "/api/trip/stops/1/reservation/undo"])
    def test_and_nothing_beside_those_two(self, partner, path):
        assert refused(partner.post(path, json={}))

    def test_the_restaurants_are_read_and_only_the_star_is_hers_to_write(self, partner):
        assert partner.get("/api/dining/restaurants").status_code == 200
        # The gate lets the star's PATCH through (the route holds it to the star: TestDateNight).
        assert not refused(partner.patch("/api/dining/restaurants/1", json={"starred": True}))
        assert refused(partner.delete("/api/dining/restaurants/1"))
        assert refused(partner.post("/api/dining/restaurants", json={}))

    def test_the_csrf_check_still_comes_first(self, gate):
        no_header = TestClient(gate, client=(OUTSIDE_IP, 5000), headers={"Cf-Access-Jwt-Assertion": "partner"})
        r = no_header.post("/api/kitchen/recipes", json={})
        assert r.status_code == 403 and r.json()["rule"] == "csrf"

    @pytest.mark.parametrize("path", [
        "/api/kitchen/../career/stats", "/api/kitchen/%2e%2e/career/stats",
        "/api/city//backups", "/api/trip/plan/../calendar", "/api/kitchen%2f..%2fcareer/stats",
        "/api/city/digests/../../backups", "/api/kitchen/recipes\\..\\..\\career", "/api/kitchen/recipes%00",
        "/API/career/stats", "/api/career/stats/", "/api/Kitchen/recipes",
    ])
    def test_a_path_that_dresses_up_as_an_open_one_is_refused_or_never_reaches_a_closed_one(self, partner, path):
        r = partner.get(path)
        body = r.text
        # Refused, not found, redirected, or the app's own HTML shell (a path the gate does not
        # judge, such as a different case, falls to the page the browser loads): never JSON data.
        shell = r.status_code == 200 and r.headers.get("content-type", "").startswith("text/html")
        assert shell or r.status_code in (403, 404, 405, 307, 308), (path, r.status_code)
        assert "roles" not in body and '"achievements"' not in body       # Career's shapes


    def test_a_dot_segment_the_client_resolves_first_is_just_the_open_route(self, partner):
        """httpx resolves `/./` before sending, so the server sees /api/kitchen/recipes
        (which is open to her). The policy itself refuses `.` and `..` (TestThePolicyItself)."""
        assert partner.get("/api/kitchen/./recipes").status_code == 200


class TestTheHostIsTheServers:
    """DNS rebinding (review Nov 15, server-deploy F1): a page on a name that
    re-resolves to the tailnet address arrives from the owner's own 100.x peer.
    The gate refuses any name that is not this server's with 421, first."""

    def _from_tailnet(self, gate, host):
        # The Host header itself, not base_url: the Mac's older TestClient cannot parse an
        # IPv6 literal in a base_url, and the header is what the gate reads either way.
        return TestClient(gate, client=(TAILNET_IP, 5000),
                          headers={"X-Requested-With": "XMLHttpRequest", "Host": host})

    def test_a_rebound_name_on_the_tailnet_is_refused_before_identity(self, gate, monkeypatch):
        monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://super.example.com/auth/google/callback")
        r = self._from_tailnet(gate, "evil.example:8090").get("/api/me")
        assert r.status_code == 421 and r.json()["rule"] == "host"
        assert self._from_tailnet(gate, "evil.example:8090").get("/healthz").status_code == 421

    @pytest.mark.parametrize("host", [
        "100.101.102.103:8090", "192.168.1.20:8090", "[fd7a:115c:a1e0::1]:8090", "127.0.0.1:8080",
        "localhost:8090", "tower.tail1234.ts.net", "super.example.com", "Super.Example.com.",
        "extra.example.net:8090",
    ])
    def test_its_own_names_are_let_through(self, gate, monkeypatch, host):
        monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://super.example.com/auth/google/callback")
        monkeypatch.setenv("ALLOWED_HOSTS", "testserver, extra.example.net")
        assert self._from_tailnet(gate, host).get("/api/me").json()["person"] == "owner"

    @pytest.mark.parametrize("host", ["evil.ts.net.evil.example", "super.example.com.evil.example", "ts.net"])
    def test_a_lookalike_is_not_its_own(self, monkeypatch, host):
        from core import access
        monkeypatch.setenv("OAUTH_REDIRECT_URI", "https://super.example.com/auth/google/callback")
        assert not access.host_allowed(host)
        assert not access.host_allowed("")


class TestTheLoopIsNotHeld:
    """review Nov 15 (core F12, server-deploy F9): verifying a token may fetch
    Cloudflare's keys, and it ran on the one event loop, so every request waited."""

    def test_a_token_is_verified_off_the_event_loop(self, gate, monkeypatch):
        import asyncio

        from core import access

        seen = []
        real = access.verify_jwt

        def verify(token, cfg):
            try:
                asyncio.get_running_loop()
                seen.append("on the loop")
            except RuntimeError:
                seen.append("in a thread")
            return real(token, cfg)

        monkeypatch.setattr(access, "verify_jwt", verify)
        assert tunnel(gate, "owner").get("/api/me").json()["person"] == "owner"
        assert seen == ["in a thread"]

    def test_mcp_runs_off_the_loop_as_its_person(self, gate, monkeypatch):
        import asyncio

        from core import access
        from server import mcp

        seen = []

        def handle(body, headers, reach, *a, **k):
            try:
                asyncio.get_running_loop()
                seen.append(("on the loop", access.viewer()))
            except RuntimeError:
                seen.append(("in a thread", access.viewer()))
            return 202, None

        monkeypatch.setattr(mcp, "handle", handle)
        assert tunnel(gate, "owner").post("/api/mcp", content=b"{}").status_code == 202
        assert seen == [("in a thread", "owner")]


class TestHerErrorsNameNoInternals:
    """review Nov 15 (server-deploy, lower): /api/search and /api/day put the
    exception's text (SQL, file paths) in `errors` for the partner too."""

    def test_she_gets_the_type_and_he_the_message(self, gate, monkeypatch):
        import main

        monkeypatch.setattr(main.city, "_saved_conn",
                            lambda: (_ for _ in ()).throw(RuntimeError("no such table: saved_events at /data/x.db")))
        hers = tunnel(gate, "partner").post("/api/search", json={"q": "anything"}).json()
        assert hers["errors"]["city"] == "RuntimeError"
        his = tunnel(gate, "owner").post("/api/search", json={"q": "anything"}).json()
        assert "no such table" in his["errors"]["city"]


class TestThePolicyItself:
    @pytest.mark.parametrize("method,path,expected", [
        ("GET", "/api/kitchen/recipes", True),
        ("get", "/api/kitchen/recipes", True),               # a method's case is not a way round it
        ("HEAD", "/api/city/saved", True),
        ("OPTIONS", "/api/kitchen/recipes", False),          # only the six methods this app's routes use
        ("TRACE", "/api/kitchen/recipes", False),
        ("CONNECT", "/api/kitchen/recipes", False),
        ("PROPFIND", "/api/kitchen/recipes", False),
        ("GET", "", False),
        ("GET", "api/kitchen/recipes", False),
        ("GET", "/api/kitchenette", False),                  # a prefix is a path segment, not a string
        ("GET", "/api/trip", True),
        ("POST", "/api/trip", False),
        ("GET", "/api/dining/restaurants/measure-all/", False),
        ("GET", "/api/dining/restaurants/export", False),
        ("GET", "/api/dining/restaurants/12/", True),
        ("GET", "/api/dining/restaurants/12/nights", True),
        ("DELETE", "/api/dining/restaurants/12", False),
        ("GET", "/api/me/", False),
        ("POST", "/api/me", False),
        ("GET", "/api/kitchen/./recipes", False),            # dot segments are refused, not resolved
        ("GET", "/api/kitchen/../career/stats", False),
        ("GET", "/api/kitchen/recipes/..", False),
        ("GET", "/api/kitchen//recipes", False),
        ("GET", "/api/kitchen/recipes\\x", False),
        ("GET", "/api/kitchen/recipes\x00", False),
        ("GET", "/api/kitchen/recipes?x", False),            # a path never carries a query string
        ("GET", "/api/kitchen/recipes\n", False),
        ("GET", "/api/\u212Aitchen/recipes", False),         # not the ASCII letter
    ])
    def test_cases(self, method, path, expected):
        from core import access

        assert access.partner_allows(method, path) is expected

    def test_a_deny_beats_an_allow(self):
        from core import access

        assert access.partner_allows("GET", "/api/city/saved")
        assert not access.partner_allows("GET", "/api/city/backups")
        assert not access.partner_allows("GET", "/api/city/backups/x")
        assert not access.partner_allows("GET", "/api/trip/calendar")

    def test_the_owner_may_call_anything_the_gate_let_in_and_a_widget_nothing_here(self):
        from core import access

        assert access.allows("owner", "DELETE", "/api/career/anything")
        assert not access.allows("", "GET", "/api/me")


class TestHerOwnProfile:
    """What she hides, arranges or colors is saved to her profile and never moves
    his, and she cannot read his (core/prefs.py). Both directions, over HTTP."""

    @pytest.fixture(autouse=True)
    def clean_profiles(self, tmp_path, monkeypatch):
        # prefs.db next to the schedules database: a fresh one per test.
        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "schedules.db"))

    def test_her_accents_are_hers_and_his_are_his(self, owner, partner):
        assert owner.put("/api/prefs/accents", json={"accents": {"kitchen": "blue"}}).json() == {"accents": {"kitchen": "blue"}}
        assert partner.get("/api/prefs/accents").json() == {"accents": {}}            # she sees none of his
        assert partner.put("/api/prefs/accents", json={"accents": {"kitchen": "amber", "city": "teal"}}).status_code == 200
        assert owner.get("/api/prefs/accents").json() == {"accents": {"kitchen": "blue"}}   # hers did not move his
        assert partner.get("/api/prefs/accents").json() == {"accents": {"kitchen": "amber", "city": "teal"}}

    def test_her_share_colors_are_hers_and_his_are_his(self, owner, partner):
        """Who paid's three colors (2026-11-11): each person's own, over HTTP, both directions."""
        assert owner.put("/api/prefs/accents", json={"accents": {"share-me": "violet", "kitchen": "blue"}}).json() == {
            "accents": {"kitchen": "blue", "share-me": "violet"}}
        assert partner.get("/api/prefs/accents").json() == {"accents": {}}            # none of his: her default is the default
        assert partner.put("/api/prefs/accents", json={"accents": {"share-partner": "amber", "share-both": "gray"}}).status_code == 200
        assert owner.get("/api/prefs/accents").json() == {"accents": {"kitchen": "blue", "share-me": "violet"}}
        assert partner.get("/api/prefs/accents").json() == {"accents": {"share-partner": "amber", "share-both": "gray"}}

    def test_her_saved_searches_are_hers_and_his_are_his(self, owner, partner):
        his = [{"id": "a", "name": "Ramen", "value": {"cuisine": "Ramen"}}]
        hers = [{"id": "b", "name": "Brunch", "value": {"cuisine": "Brunch"}}]
        owner.put("/api/prefs/searches/dining", json={"searches": his})
        assert partner.get("/api/prefs/searches").json() == {"searches": {}}
        partner.put("/api/prefs/searches/dining", json={"searches": hers})
        assert owner.get("/api/prefs/searches").json() == {"searches": {"dining": his}}
        assert partner.get("/api/prefs/searches").json() == {"searches": {"dining": hers}}
        partner.put("/api/prefs/searches/dining", json={"searches": []})              # clearing hers clears only hers
        assert owner.get("/api/prefs/searches").json() == {"searches": {"dining": his}}

    def test_her_follows_are_hers_and_his_are_his(self, owner, partner):
        """NYC Today's follows (2026-11-14): she follows by hand and sees only hers;
        his Lidarr import is never offered her and is refused."""
        his = owner.post("/api/city/follows", json={"kind": "artist", "name": "Caribou"}).json()["follow"]
        hers = partner.post("/api/city/follows", json={"kind": "venue", "name": "Elsewhere"})
        assert hers.status_code == 200, hers.text
        hers = hers.json()["follow"]
        mine = partner.get("/api/city/follows").json()
        assert [f["name"] for f in mine["follows"]] == ["Elsewhere"] and "lidarr" not in mine
        assert [f["name"] for f in owner.get("/api/city/follows").json()["follows"]] == ["Caribou"]
        assert partner.delete("/api/city/follows/{}".format(his["id"])).json()["removed"] == 0
        assert refused(partner.post("/api/city/follows/lidarr", json={}))
        owner.delete("/api/city/follows/{}".format(his["id"]))
        partner.delete("/api/city/follows/{}".format(hers["id"]))

    def test_her_sent_layouts_are_hers_and_his_are_his(self, owner, partner):
        owner.put("/api/prefs/layouts/home", json={"order": ["kitchen", "dining"], "hidden": []})
        assert partner.get("/api/prefs/layouts").json() == {"layouts": {}}
        partner.put("/api/prefs/layouts/home", json={"order": ["trip", "city"], "hidden": ["city"]})
        assert owner.get("/api/prefs/layouts").json()["layouts"]["home"]["order"] == ["kitchen", "dining"]
        assert partner.get("/api/prefs/layouts").json()["layouts"]["home"]["order"] == ["trip", "city"]

    def test_the_tailnet_is_his_profile_and_a_spoofed_header_is_not_hers(self, gate, partner):
        partner.put("/api/prefs/accents", json={"accents": {"kitchen": "amber"}})
        tailnet = TestClient(gate, client=(TAILNET_IP, 5000), headers=WRITE_HEADER)
        assert tailnet.get("/api/prefs/accents").json() == {"accents": {}}
        tailnet.put("/api/prefs/accents", json={"accents": {"kitchen": "blue"}})
        spoof = TestClient(gate, client=(OUTSIDE_IP, 5000), headers={
            **WRITE_HEADER, "Cf-Access-Jwt-Assertion": "partner", "X-Person": "owner", "X-Profile": "me"})
        assert spoof.get("/api/prefs/accents").json() == {"accents": {"kitchen": "amber"}}     # still hers

    def test_in_shadow_mode_she_still_keeps_her_own(self, gate, monkeypatch):
        import main
        from core import access

        monkeypatch.setattr(main, "_shadow", access.ShadowGate(config=access.AccessConfig.from_env()))
        tunnel(gate, "partner").put("/api/prefs/accents", json={"accents": {"kitchen": "amber"}})
        assert tunnel(gate, "owner").get("/api/prefs/accents").json() == {"accents": {}}
        assert tunnel(gate, "partner").get("/api/prefs/accents").json() == {"accents": {"kitchen": "amber"}}

    def test_his_existing_values_survive_the_migration_untouched(self, tmp_path, monkeypatch, owner, partner):
        import sqlite3

        monkeypatch.setenv("SCHEDULES_DB_PATH", str(tmp_path / "old" / "schedules.db"))
        (tmp_path / "old").mkdir()
        conn = sqlite3.connect(str(tmp_path / "old" / "prefs.db"))
        conn.execute("CREATE TABLE prefs (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO prefs VALUES ('accents', '{\"money\": \"indigo\"}')")
        conn.commit()
        conn.close()
        assert owner.get("/api/prefs/accents").json() == {"accents": {"money": "indigo"}}
        assert partner.get("/api/prefs/accents").json() == {"accents": {}}


class TestShadowMode:
    """Shadow mode (the gate observing, refusing nothing) must never be a way past her limits.

    With her address configured the server will not boot in shadow mode (TestStartup), and a
    gate that is somehow built that way enforces anyway: a token that fails to verify (a JWKS
    fetch, a rotated AUD) is refused and never becomes the owner (security review F2)."""

    @pytest.fixture
    def shadow(self, gate, monkeypatch):
        import main
        from core import access

        monkeypatch.setattr(main, "_shadow", access.ShadowGate(config=access.AccessConfig.from_env()))
        return gate

    def test_a_verified_partner_is_still_held_to_her_rules(self, shadow):
        client = tunnel(shadow, "partner")
        assert client.get("/api/me").json()["person"] == "partner"
        assert refused(client.get("/api/career/stats"))
        assert client.get("/api/kitchen/recipes").status_code == 200

    def test_a_request_with_no_token_off_the_network_is_refused_not_the_owner(self, shadow):
        client = TestClient(shadow, client=(OUTSIDE_IP, 5000), headers=WRITE_HEADER)
        assert client.get("/api/me").status_code == 403
        assert client.get("/api/career/stats").status_code == 403

    def test_an_unverified_token_is_refused_and_never_the_owner(self, shadow):
        client = tunnel(shadow, "forged")
        assert client.get("/api/me").status_code == 403
        assert client.get("/api/career/stats").status_code == 403
        assert client.get("/api/money/private-shops").status_code == 403

    def test_a_stranger_is_refused(self, shadow):
        assert tunnel(shadow, "stranger").get("/api/me").status_code == 403

    def test_the_tailnet_is_still_the_owner(self, shadow):
        client = TestClient(shadow, client=(TAILNET_IP, 5000), headers=WRITE_HEADER)
        assert client.get("/api/me").json()["person"] == "owner"

    def test_the_partner_is_judged_on_the_unobserved_paths_too(self, shadow):
        assert refused(tunnel(shadow, "partner").get("/api/access-shadow"))


class TestShadowModeWithNoPartner:
    """Shadow mode as it always was, with nobody else to confuse with the owner."""

    @pytest.fixture
    def shadow(self, gate, monkeypatch):
        import main
        from core import access

        monkeypatch.delenv("CF_ACCESS_PARTNER_EMAILS")
        monkeypatch.setattr(main, "_shadow", access.ShadowGate(config=access.AccessConfig.from_env()))
        return gate

    def test_a_request_with_no_token_is_admitted_as_before_and_is_the_owner(self, shadow):
        client = TestClient(shadow, client=(OUTSIDE_IP, 5000), headers=WRITE_HEADER)
        assert client.get("/api/me").json()["person"] == "owner"
        assert client.get("/api/career/stats").status_code == 200

    def test_an_unverified_token_is_admitted_as_before(self, shadow):
        assert tunnel(shadow, "forged").get("/api/me").json()["person"] == "owner"


class TestStartup:
    @pytest.fixture(autouse=True)
    def _her_notion_id(self, monkeypatch):
        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "11111111-1111-1111-1111-111111111111=me,22222222-2222-2222-2222-222222222222=partner")

    def test_a_partner_address_without_her_notion_id_stops_the_boot(self, monkeypatch):
        from core.access import AccessConfig, AccessError

        monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "11111111-1111-1111-1111-111111111111=me")
        config = AccessConfig.from_env({"CF_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "CF_ACCESS_ALLOWED_EMAILS": "a@x.test", "CF_ACCESS_PARTNER_EMAILS": "c@x.test"})
        with pytest.raises(AccessError, match="ATTRIBUTION_NOTION_USERS"):
            config.validate(shadow=False)

    def test_an_address_on_both_lists_stops_the_boot(self):
        from core.access import AccessConfig, AccessError

        config = AccessConfig.from_env({"CF_ACCESS_ALLOWED_EMAILS": "A@x.test, b@x.test",
                                        "CF_ACCESS_PARTNER_EMAILS": "c@x.test, a@X.test"})
        assert config.ambiguous == ("a@x.test",)
        with pytest.raises(AccessError, match="a@x.test"):
            config.validate()

    def test_a_partner_address_with_shadow_mode_on_stops_the_boot(self):
        from core.access import AccessConfig, AccessError

        config = AccessConfig.from_env({"CF_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "CF_ACCESS_ALLOWED_EMAILS": "a@x.test", "CF_ACCESS_PARTNER_EMAILS": "c@x.test"})
        with pytest.raises(AccessError, match="ACCESS_SHADOW_MODE"):
            config.validate(shadow=True)
        config.validate(shadow=False)

    def test_shadow_mode_with_no_partner_still_boots(self):
        from core.access import AccessConfig

        AccessConfig.from_env({"CF_ACCESS_ALLOWED_EMAILS": "a@x.test"}).validate(shadow=True)

    def test_the_server_asks_for_that_check_at_startup(self):
        source = open(os.path.join(REPO, "server", "main.py"), encoding="utf-8").read()
        assert "config.validate(shadow=_shadow_mode())" in source

    def test_two_separate_lists_are_fine(self):
        from core.access import AccessConfig

        config = AccessConfig.from_env({"CF_TEAM_DOMAIN": "team", "CF_ACCESS_AUD": "aud", "CF_ACCESS_ALLOWED_EMAILS": "a@x.test", "CF_ACCESS_PARTNER_EMAILS": "c@x.test"})
        config.validate()
        assert config.partner_emails == ("c@x.test",)

    def test_the_partner_setting_is_forwarded_by_compose_and_documented(self):
        compose = open(os.path.join(REPO, "docker-compose.yml"), encoding="utf-8").read()
        example = open(os.path.join(REPO, ".env.example"), encoding="utf-8").read()
        assert re.search(r"^\s+CF_ACCESS_PARTNER_EMAILS:", compose, re.M)
        assert re.search(r"^CF_ACCESS_PARTNER_EMAILS=", example, re.M)

    def test_no_partner_is_configured_by_default(self):
        from core.access import AccessConfig

        assert AccessConfig.from_env({}).partner_emails == ()



class TestFailClosed:
    """A server that lost its .env must not boot open (Nov 13 review, Fix-first 9)."""

    def test_nothing_configured_stops_the_boot_on_a_server(self):
        from core.access import AccessConfig, AccessError

        with pytest.raises(AccessError, match="ACCESS_FAIL_CLOSED"):
            AccessConfig.from_env({"ACCESS_FAIL_CLOSED": "true"}).validate()

    def test_shadow_mode_stops_the_boot_on_a_server(self):
        from core.access import AccessConfig, AccessError

        config = AccessConfig.from_env({"ACCESS_FAIL_CLOSED": "true", "CF_TEAM_DOMAIN": "tem",
                                        "CF_ACCESS_AUD": "aud", "CF_ACCESS_ALLOWED_EMAILS": "a@x.test"})
        with pytest.raises(AccessError, match="ACCESS_SHADOW_MODE"):
            config.validate(shadow=True)
        config.validate(shadow=False)

    def test_allow_open_is_the_deliberate_way_past_it(self):
        from core.access import AccessConfig

        config = AccessConfig.from_env({"ACCESS_FAIL_CLOSED": "true", "ACCESS_ALLOW_OPEN": "1"})
        config.validate(shadow=True)

    def test_a_laptop_with_nothing_set_still_runs_open(self):
        from core.access import AccessConfig

        AccessConfig.from_env({}).validate(shadow=True)

    def test_compose_fails_closed_and_defaults_shadow_off(self):
        compose = open(os.path.join(REPO, "docker-compose.yml"), encoding="utf-8").read()
        assert re.search(r'^\s+ACCESS_FAIL_CLOSED: "true"', compose, re.M)
        assert '${ACCESS_SHADOW_MODE:-false}' in compose

    def test_a_whole_tailnet_is_reported_as_wide(self):
        from core.access import wide_networks

        assert wide_networks(["100.64.0.0/10", "100.64.0.10/32", "100.64.0.11", "fd7a::1/128"]) == ["100.64.0.0/10"]


# ── The sweep ────────────────────────────────────────────────────────────────


class TestEveryRoute:
    """Every route the gate judges is either on the list of what she may call or
    refused to her. A route added tomorrow is refused until it is decided; one
    added under an open prefix fails the first test until it is added here."""

    def test_the_routes_open_to_the_partner_are_exactly_the_reviewed_list(self, app):
        from core import access

        open_now = sorted("{} {}".format(m, p) for m, p in _gated_routes(app)
                          if access.partner_allows(m, _filled(p)))
        assert open_now == sorted(PARTNER_OPEN), (
            "the partner's reach changed. A route newly open to her: decide, then add it to PARTNER_OPEN. "
            "A route gone: remove it. Difference: {}".format(sorted(set(open_now) ^ set(PARTNER_OPEN))))

    def test_everything_else_is_refused_over_http(self, partner, app):
        from core import access

        wrong = []
        for method, path in _gated_routes(app):
            if access.partner_allows(method, _filled(path)) or path in access.EXEMPT_PATHS:
                continue
            r = partner.request(method, _filled(path), json={} if method in ("POST", "PUT", "PATCH") else None)
            if not refused(r):
                wrong.append((method, path, r.status_code))
        assert not wrong, "reachable by the partner: {}".format(wrong)

    def test_the_sweep_has_something_to_sweep(self, app):
        routes = _gated_routes(app)
        assert len(routes) > 250
        assert any(p.startswith("/api/career") for _, p in routes) and any(p.startswith("/api/money") for _, p in routes)

    def test_career_has_no_open_route(self, app):
        from core import access

        open_paths = [p for m, p in _gated_routes(app) if access.partner_allows(m, _filled(p))]
        assert not [p for p in open_paths if p.startswith("/api/career")]

    def test_money_opens_only_what_was_reviewed_and_never_his_privacy_or_connections(self, app):
        """Every Money route that is the owner's own (privacy, Face ID, his subscription audit, the
        Coinbase key, a sync of every bank, the export) is refused to her, whatever the setting."""
        from core import access

        never = ("face-id", "private-shops", "shop-names", "name-rules", "shop-merges", "heads-up", "changes",
                 "labels", "audit", "coinbase", "activity/export")
        # Matched as a path prefix, not the first segment: "activity/export" has a slash and never
        # equaled one, so this check never saw the export. Each entry must also name a real route.
        seen = set()
        for method, path in _gated_routes(app):
            if not path.startswith("/api/money/"):
                continue
            tail = path[len("/api/money/"):]
            hit = [n for n in never if tail == n or tail.startswith(n + "/")]
            seen.update(hit)
            if hit or re.search(r"^transactions/\{[^}]+\}/(private|name|shop-private|unlocked)", tail):
                assert not access.partner_allows(method, _filled(path)), (method, path)
        assert seen == set(never), set(never) - seen


# ── Money, through the real gate (PR 2) ──────────────────────────────────────


class TestMoneyThroughTheGate:
    """The partner reaches Money with a real signed-in request, and what the routes hold for her
    holds there: the viewer the gate sets is the one the route reads, including in the thread a
    plain route runs in."""

    LABEL, SHOP = "anniversary ring", "tiffany"

    @pytest.fixture
    def seeded(self, env, app, monkeypatch):
        import base64

        from apps.money import db as money_db
        from apps.money import sorting

        monkeypatch.setenv("MONEY_TOKEN_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())
        from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

        conn = money_db.connect()
        try:
            card = add_account(conn, add_login(conn, "Chase"), "gate-card", "credit", "credit card", name="Gate card")
            [secret, plain] = insert(conn, plaid_tx(card, 640.0, "2026-10-12", merchant="Tiffany", tx_id="gate-secret"),
                                     plaid_tx(card, 5.0, "2026-10-13", merchant="Blue Bottle", tx_id="gate-plain"))
            sorting.sort_new(conn, [secret, plain], claude=False)
            conn.execute("UPDATE transactions SET private = 1, private_label = ?, private_source = 'you' WHERE id = ?",
                         (self.LABEL, secret))
            conn.commit()
            yield {"secret": secret, "plain": plain}
        finally:
            conn.execute("DELETE FROM transactions WHERE id IN ('gate-secret', 'gate-plain')")
            conn.commit()
            conn.close()

    def test_she_gets_an_ordinary_answer_and_the_owner_his_own_label(self, gate, seeded):
        owner_row = tunnel(gate, "owner").get("/api/money/transactions/" + seeded["secret"]).json()
        partner_row = tunnel(gate, "partner").get("/api/money/transactions/" + seeded["secret"]).json()
        assert owner_row["private_label"] == self.LABEL
        assert partner_row["private_label"] == "A private purchase" and partner_row["name"] == "A private purchase"
        assert partner_row["amount"] == 640.0

    def test_what_she_reads_names_neither_the_label_nor_the_shop(self, gate, seeded):
        client = tunnel(gate, "partner")
        for path in ("/api/money/activity?limit=200", "/api/money/overview", "/api/money/spending?month=2026-10",
                     "/api/money/spending/shops?month=2026-10", "/api/money/who-paid?month=2026-10",
                     "/api/money/month-review?month=2026-10", "/api/money/recurring", "/api/money/rules",
                     "/api/money/tags", "/api/money/signals", "/api/money/review", "/api/money/status"):
            r = client.get(path)
            assert r.status_code == 200, (path, r.status_code)
            text = r.text.lower()
            assert self.LABEL not in text and self.SHOP not in text, path
        found = client.post("/api/money/search", json={"q": "ring"}).json()
        assert not any(i["private"] for i in found["items"])

    def test_his_privacy_settings_and_connections_are_closed_to_her_over_http(self, gate, seeded):
        client = tunnel(gate, "partner")
        for method, path in (("GET", "/api/money/private-shops"), ("GET", "/api/money/shop-names"),
                             ("GET", "/api/money/changes"), ("GET", "/api/money/heads-up"),
                             ("GET", "/api/money/transactions/{}/unlocked".format(seeded["secret"])),
                             ("POST", "/api/money/audit"), ("POST", "/api/money/coinbase")):
            r = client.request(method, path, json={} if method != "GET" else None)
            assert refused(r), (method, path, r.status_code)
            assert self.LABEL not in r.text.lower()
        # His own settings: the route takes only her own cushion and payday from her (2026-11-14).
        for body in ({"face_id": "off"}, {"claude_joint": "on"}, {"partner_name": "Sam"}, {"cushion": 1, "auto_accept": "off"}):
            r = client.patch("/api/money/settings", json=body)
            assert r.status_code == 403, (body, r.status_code)
            assert self.LABEL not in r.text.lower()

    def test_with_face_id_off_she_still_gets_nothing_extra(self, gate, seeded):
        from apps.money import db as money_db

        conn = money_db.connect()
        try:
            money_db.set_setting(conn, "face_id", "off")
            conn.commit()
            r = tunnel(gate, "partner").get("/api/money/transactions/{}/unlocked".format(seeded["secret"]))
            assert refused(r)
            assert tunnel(gate, "owner").get("/api/money/transactions/{}/unlocked".format(seeded["secret"])).json()["name"].lower() == "tiffany"
        finally:
            money_db.set_setting(conn, "face_id", "on")
            conn.commit()
            conn.close()

    def test_her_edit_reaches_an_ordinary_purchase_and_never_a_private_one(self, gate, seeded):
        client = tunnel(gate, "partner")
        assert client.patch("/api/money/transactions/" + seeded["plain"], json={"category": "shopping"}).status_code == 200
        assert client.patch("/api/money/transactions/" + seeded["secret"], json={"category": "shopping"}).status_code == 403

    def test_the_owner_changes_his_settings_and_is_unaffected(self, gate, seeded):
        r = tunnel(gate, "owner").patch("/api/money/settings", json={"cushion": "500"})
        assert r.status_code == 200


# ── Pull to refresh, and schedules (PR 2, the owner's decisions) ─────────────


class TestPullToRefresh:
    """She pulls down in Money, Trip, NYC Today and Recipe Box (2026-11-11) with no refusal and no
    error. What a pull sends is allowed and nothing beyond it; a pull inside a minute of another
    does no new work and answers normally; what she starts runs as the app, not as her."""

    @pytest.fixture(autouse=True)
    def clean_gap(self):
        from core import cooldown

        cooldown.reset()
        yield
        cooldown.reset()

    def test_each_sections_pull_is_open_to_her_and_only_that(self):
        from core import access

        # What each section's pull calls (web/src/sections/*/App.jsx): Money and Trip POST their own
        # sync, NYC Today searches again, Recipe Box reads its recipes and pantry.
        for method, path in (("POST", "/api/money/sync"), ("POST", "/api/trip/sync"), ("POST", "/api/city/events"),
                             ("GET", "/api/kitchen/recipes"), ("GET", "/api/kitchen/pantry")):
            assert access.partner_allows(method, path), (method, path)
        # Beyond a pull: nothing about a sync's timing, a bank's own sync, his connections, the calendar.
        for method, path in (("POST", "/api/money/sync/extra"), ("PUT", "/api/money/sync"), ("GET", "/api/money/sync/1"),
                             ("POST", "/api/money/logins/1/sync"), ("POST", "/api/money/link/exchange/1"),
                             ("POST", "/api/trip/sync/schedule"), ("POST", "/api/trip/calendar"),
                             ("PUT", "/api/schedules/money-sync"),
                             ("POST", "/api/schedules/money-sync/run"), ("POST", "/api/money/coinbase")):
            assert not access.partner_allows(method, path), (method, path)

    def test_money_her_pull_runs_as_the_app_and_a_second_inside_the_minute_just_answers(self, gate, monkeypatch):
        from apps.money import sync as money_sync
        from core import access

        runs = []

        def run_all(job="transactions", *a, **k):
            runs.append(access.viewer())
            return {"ok": True, "logins": 1}

        monkeypatch.setattr(money_sync, "run_all", run_all)
        client = tunnel(gate, "partner")
        first = client.post("/api/money/sync", json={})
        again = client.post("/api/money/sync", json={})
        # Whether it ran, and nothing of his banks (money-backend review, Nov 15, F18).
        assert first.status_code == 200 and first.json() == {"ok": True}
        assert again.status_code == 200 and again.json()["ok"] is True and "skipped" in again.json()
        assert runs == ["owner"], "one sync, run as the app and not as her"

    def test_money_his_pull_is_never_held_and_makes_hers_wait(self, gate, monkeypatch):
        from apps.money import sync as money_sync

        runs = []
        monkeypatch.setattr(money_sync, "run_all", lambda *a, **k: runs.append("run") or {"ok": True})
        tunnel(gate, "owner").post("/api/money/sync", json={})
        tunnel(gate, "owner").post("/api/money/sync", json={})
        assert len(runs) == 2
        assert "skipped" in tunnel(gate, "partner").post("/api/money/sync", json={}).json()
        assert len(runs) == 2

    def test_the_gap_ends(self, gate, monkeypatch):
        from apps.money import sync as money_sync
        from core import cooldown

        runs = []
        monkeypatch.setattr(money_sync, "run_all", lambda *a, **k: runs.append("run") or {"ok": True})
        tunnel(gate, "partner").post("/api/money/sync", json={})
        cooldown._taken["money-sync"] -= cooldown.PULL_GAP_SECONDS + 1
        tunnel(gate, "partner").post("/api/money/sync", json={})
        assert len(runs) == 2

    def test_trip_her_pull_runs_as_the_app_and_a_second_answers_as_nothing_new(self, gate, monkeypatch):
        from apps.trip import sync as trip_sync
        from core import access

        runs = []
        monkeypatch.setattr(trip_sync, "configured", lambda: {"ok": True, "missing": [], "ids": {}})

        def run(client=None):
            runs.append(access.viewer())
            return {"last_success": {"changes": {"itinerary": {"added": 1, "changed": 0, "removed": 0}}}}

        monkeypatch.setattr(trip_sync, "run", run)
        client = tunnel(gate, "partner")
        assert client.post("/api/trip/sync").status_code == 200
        again = client.post("/api/trip/sync")
        assert again.status_code == 200
        body = again.json()
        assert body["skipped"] and runs == ["owner"]
        # The screen reads "nothing changed" and keeps the plan it has (web/src/sections/trip/lib.js nothingChanged).
        assert all(not c["added"] and not c["changed"] and not c["removed"]
                   for c in body["last_success"]["changes"].values())

    def test_trip_a_sync_that_fails_is_still_an_error_for_her_as_for_him(self, gate, monkeypatch):
        from apps.trip import sync as trip_sync
        from apps.trip.notion import NotionError

        monkeypatch.setattr(trip_sync, "configured", lambda: {"ok": True, "missing": [], "ids": {}})

        def boom(client=None):
            raise NotionError("down")

        monkeypatch.setattr(trip_sync, "run", boom)
        assert tunnel(gate, "partner").post("/api/trip/sync").status_code == 502

    def test_nyc_today_her_refresh_asks_the_sources_once_a_minute(self, gate, monkeypatch):
        import city

        asked = []

        async def search(neighborhood, date_str, is_weekend=False, tm_key="", _bypass_cache=False, _cached_only=False):
            asked.append(_bypass_cache)
            return {"success": True, "data": {"events": []}}

        monkeypatch.setattr(city, "search_events_free", search)
        body = {"neighborhood": "", "borough": "", "date": "2026-11-12", "is_weekend": False, "refresh": True}
        client = tunnel(gate, "partner")
        for _ in range(2):
            assert client.post("/api/city/events", json=body).status_code == 200
        assert asked == [True, False], "the second pull is answered from the cache, normally"
        tunnel(gate, "owner").post("/api/city/events", json=body)
        tunnel(gate, "owner").post("/api/city/events", json=body)
        assert asked[2:] == [True, True], "his are never held"

    def test_recipe_box_her_pull_reads_what_it_always_reads(self, gate):
        client = tunnel(gate, "partner")
        assert client.get("/api/kitchen/recipes").status_code == 200
        assert client.get("/api/kitchen/pantry").status_code == 200

    def test_the_shopping_list_is_theirs_to_share(self, gate):
        """The List tab: she adds to it and checks it off, and his phone sees
        what she did, and who did it."""
        her, his = tunnel(gate, "partner"), tunnel(gate, "owner")
        added = her.post("/api/kitchen/shopping/items", json={"text": "limes"})
        assert added.status_code == 201, added.text
        item = added.json()["item"]
        assert item["addedBy"] == "partner"
        checked = her.patch("/api/kitchen/shopping/items/{}".format(item["id"]), json={"checked": True})
        assert checked.status_code == 200
        seen = {i["id"]: i for i in his.get("/api/kitchen/shopping").json()["items"]}[item["id"]]
        assert seen["checked"] is True and seen["checkedBy"] == "partner"
        assert her.post("/api/kitchen/shopping/clear-checked", json={"ids": [item["id"]]}).json()["cleared"] == 1


class TestSchedulesAreHisAlone:
    """Nothing that sets when a job runs, or whether it does, is hers, and nothing she saves can
    reach what the scheduler reads."""

    METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

    def test_every_schedule_route_is_refused_to_her_on_every_method(self, app, partner):
        from core import access

        found = {p for _, p in _gated_routes(app) if re.search(r"schedul|/jobs?(/|$)|/cron", p)}
        assert {"/api/schedules", "/api/schedules/{job_id}", "/api/schedules/{job_id}/run"} <= found, found
        for path in sorted(found) + ["/api/schedules", "/api/schedules/money-sync", "/api/schedules/x/run"]:
            for method in self.METHODS:
                assert not access.partner_allows(method, _filled(path)), (method, path)
                r = partner.request(method, _filled(path), json={} if method in ("POST", "PUT", "PATCH") else None)
                assert refused(r), (method, path, r.status_code)

    def test_what_the_owner_still_does_there_is_unchanged(self, app, gate):
        r = tunnel(gate, "owner").get("/api/schedules")
        assert r.status_code == 200

    def test_nothing_that_enables_or_times_a_job_is_open_to_her(self, app):
        """Every route that writes (a method that changes something) and mentions a sync, a schedule, a job,
        a calendar or an alarm, and is open to her, is a pull's own sync: reviewed by name."""
        from core import access

        allowed_pulls = {"POST /api/money/sync", "POST /api/trip/sync",
                         # Date Night's tools (2026-11-13): a pull of his calendar and of the drop alarms,
                         # each the schedule's own work done now, run as the app; an evening marked busy or
                         # maybe; and an alarm's removal. None turns a job on or off or changes its time.
                         "POST /api/dining/calendar/sync", "POST /api/dining/alarms/sync",
                         "POST /api/dining/calendar/blocks", "DELETE /api/dining/calendar/blocks/{block_id}",
                         # Her own calendar's disconnect (2026-11-14): forgets her token, times nothing.
                         "POST /api/dining/alarms/calendar/disconnect"}
        for method, path in _gated_routes(app):
            if method in ("GET", "HEAD", "OPTIONS") or not access.partner_allows(method, _filled(path)):
                continue
            if re.search(r"sync|schedul|/jobs?(/|$)|cron|alarm|calendar|enable|interval", path):
                assert "{} {}".format(method, path) in allowed_pulls, (method, path)

    def test_what_she_saves_never_reaches_what_the_scheduler_reads(self, gate, monkeypatch):
        import sqlite3

        from core import schedules

        # The app is running, and a job that comes due in here writes its own run down. Those are held
        # back rather than left out of the comparison: the scheduler reads `job_runs` too, after a restart.
        monkeypatch.setattr(schedules.RunHistory, "started", lambda *a, **k: None)
        monkeypatch.setattr(schedules.RunHistory, "finished", lambda *a, **k: None)

        def snapshot():
            target = schedules.db_path()
            conn = sqlite3.connect(target)
            try:
                tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY 1")]
                return {t: conn.execute("SELECT * FROM {} ORDER BY 1".format(t)).fetchall() for t in tables}
            finally:
                conn.close()

        before = snapshot()
        client = tunnel(gate, "partner")
        client.put("/api/prefs/accents", json={"accents": {"kitchen": "amber"}})
        client.put("/api/prefs/searches/kitchen", json={"searches": [{"name": "x", "value": {"q": "y"}}]})
        client.put("/api/prefs/layouts/kitchen-tiles", json={"order": ["a"], "hidden": []})
        client.put("/api/prefs/layouts/schedules", json={"order": ["money-sync"], "hidden": ["money-sync"]})
        assert snapshot() == before, "her profile wrote into the schedules database"
        # And the scheduler's own table is not one her profile's tables share a name with.
        assert "schedule_overrides" in before
        assert "prefs" not in before


# ── Today and Date Night (PR 3) ──────────────────────────────────────────────
#
# The owner's partner reads Today, the day, the brief and Date Night's nights
# with a real signed-in request, and what each route holds for her holds there:
# a surprise night is "Busy" and nothing more; Career is not in any answer; a
# calendar block's title (a day on his calendar) is not hers; Needs-you is the
# trip's and the tables'. The secrets below are planted once and searched for in every answer.

NIGHT = "2031-11-07"
SECRET_PLACE = "Le Bernardin Zeta"
SECRET_NOTE = "corner table, the ring comes with dessert"
BLOCK_DAY = "2031-11-08"
MONTHS = "/api/dining/calendar/months?start=2031-11&count=1"
BLOCK_TITLE = "Dentist with Dr Reyes"
CAREER_CO = "Zyntrax Holdings"
CAREER_ROW = "Zyntrax quarterly compensation review"


def _leaks(response, *secrets):
    text = response.text
    return [s for s in secrets if s.lower() in text.lower()]


@pytest.fixture
def evening(gate):
    """A surprise on NIGHT at SECRET_PLACE with a note, a scan of that restaurant for that evening, and
    a calendar block with a title on the next day. Removed after."""
    owner = tunnel(gate, "owner")
    made = owner.post("/api/dining/restaurants", json={
        "name": SECRET_PLACE, "drop_type": "rolling", "days_out": 30, "drop_hour": 9, "drop_minute": 0})
    assert made.status_code == 201, made.text
    place = made.json()
    night = owner.post("/api/dining/planned-nights", json={
        "date": NIGHT, "restaurant_id": place["id"], "notes": SECRET_NOTE, "surprise": True})
    assert night.status_code == 201, night.text
    night = night.json()
    scan = owner.post("/api/dining/scans", json={"date": NIGHT, "restaurant_id": place["id"], "result": "open"})
    assert scan.status_code == 201, scan.text
    block = owner.post("/api/dining/calendar/blocks", json={"date": BLOCK_DAY, "block_type": "busy", "label": BLOCK_TITLE})
    assert block.status_code == 201, block.text
    try:
        yield {"place": place, "night": night, "scan": scan.json(), "block": block.json()}
    finally:
        owner.delete("/api/dining/planned-nights/{}".format(night["id"]))
        owner.delete("/api/dining/scans/{}".format(scan.json()["id"]))
        owner.delete("/api/dining/calendar/blocks/{}".format(block.json()["id"]))
        owner.delete("/api/dining/restaurants/{}".format(place["id"]))


@pytest.fixture
def career(gate):
    from apps.career import repo as career_repo

    role = career_repo.add_role({"company": CAREER_CO, "title": "Director of Growth", "started_on": "2024-01"})
    try:
        yield role
    finally:
        career_repo.drop_role(role)


class TestHerTodayIsHers:
    """Today's triage, feedback log, mode and shutdown are kept per person
    (server/today_store.py): she reads and deletes hers, never his."""

    DAY = "2031-10-02"

    def test_triage_and_the_log_are_each_persons_own(self, partner, owner):
        his = owner.post("/api/today/triage", json={"day": self.DAY, "card_id": "confirm:1", "action": "less",
                                                    "reason": "wrong-info", "headline": "His card"}).json()["row"]
        hers = partner.post("/api/today/triage", json={"day": self.DAY, "card_id": "confirm:1",
                                                       "action": "dismiss", "headline": "Her card"})
        assert hers.status_code == 200, hers.text
        try:
            assert [r["headline"] for r in partner.get("/api/today/feedback").json()["rows"]] == ["Her card"]
            assert "His card" not in partner.get("/api/today/feedback").text
            assert "Her card" not in owner.get("/api/today/feedback").text
            assert partner.delete("/api/today/feedback/{}".format(his["id"])).status_code == 404
            assert owner.get("/api/today/feedback").json()["rows"][0]["id"] == his["id"]
        finally:
            owner.delete("/api/today/feedback/{}".format(his["id"]))
            partner.post("/api/today/triage/undo", json={"day": self.DAY, "card_id": "confirm:1"})
        assert partner.get("/api/today/feedback").json()["rows"] == []

    def test_her_mode_and_shutdown_do_not_move_his(self, partner, owner):
        assert partner.put("/api/today/shutdown", json={"day": self.DAY, "done": True}).json()["shutdown_at"]
        assert partner.put("/api/today/mode", json={"day": self.DAY, "mode": "evening"}).status_code == 200
        try:
            at = {"brief": "true", "at": self.DAY + "T09:00:00-04:00"}
            assert partner.get("/api/day/" + self.DAY, params=at).json()["mode"]["id"] == "evening"
            assert owner.get("/api/day/" + self.DAY, params=at).json()["mode"]["id"] == "morning"
        finally:
            partner.put("/api/today/mode", json={"day": self.DAY, "mode": None})
            partner.put("/api/today/shutdown", json={"day": self.DAY, "done": False})


class TestASurpriseNightIsBusy:
    ROUTES = [
        "/api/dining/planned-nights", "/api/dining/planned-nights/{night}",
        "/api/dining/first-screen", "/api/dining/calendar/months?start=2031-11&count=1",
        "/api/dining/nights/" + NIGHT, "/api/dining/scans", "/api/dining/scans/summary", "/api/dining/scans?date=" + NIGHT,
        "/api/day/" + NIGHT, "/api/day/" + NIGHT + "?brief=true", "/api/brief?today=" + NIGHT,
        "/api/home?at=" + NIGHT + "T12:00:00", "/api/attention",
        "/api/week-strip?around=" + NIGHT,
        # Today's brief (2026-11-14): the evening of the night itself (its lead and shutdown), the
        # evening before (tomorrow's preview and the shutdown's dinner), and the week before (the
        # looking-ahead cards), then her feedback log.
        "/api/day/" + NIGHT + "?brief=true&at=" + NIGHT + "T18:30:00-05:00",
        "/api/day/2031-11-06?brief=true&at=2031-11-06T21:00:00-05:00",
        "/api/day/2031-11-04?brief=true&at=2031-11-04T08:00:00-05:00",
        "/api/today/feedback",
    ]

    def test_no_route_she_can_reach_names_it(self, partner, owner, evening):
        night = evening["night"]["id"]
        for route in self.ROUTES:
            r = partner.get(route.replace("{night}", str(night)))
            assert r.status_code == 200, (route, r.status_code, r.text[:100])
            assert not _leaks(r, SECRET_NOTE, "ring"), route
            # A night's detail lists every restaurant that could be had that evening, the place
            # among them as for any date; what ties it to this one is the plan and the scans
            # (checked in the next two tests), so the name itself is looked for everywhere else.
            if not route.startswith("/api/dining/nights/"):
                assert not _leaks(r, SECRET_PLACE), route

    def test_a_nights_detail_holds_no_plan_and_no_scan_that_ties_the_place_to_the_evening(self, partner, owner, evening):
        detail = partner.get("/api/dining/nights/" + NIGHT).json()
        assert detail["plan"]["display_name"] == "Busy" and detail["plan"]["locked"] is True
        assert detail["plan"]["restaurant_id"] is None and detail["plan"]["notes"] is None and detail["scans"] == []
        assert owner.get("/api/dining/nights/" + NIGHT).json()["plan"]["display_name"] == SECRET_PLACE

    def test_the_owner_still_reads_his_own_night(self, owner, evening):
        r = owner.get("/api/dining/planned-nights")
        assert SECRET_PLACE in r.text and SECRET_NOTE in r.text
        assert SECRET_PLACE in owner.get("/api/day/" + NIGHT).text

    def test_to_her_it_is_a_bare_date_that_is_locked(self, partner, evening):
        mine = next(n for n in partner.get("/api/dining/planned-nights").json() if n["date"] == NIGHT)
        assert mine["display_name"] == "Busy" and mine["locked"] is True and mine["surprise"] is False
        assert mine["restaurant_id"] is None and mine["custom_name"] is None and mine["notes"] is None
        assert mine["calendar_event_id"] is None and mine["reservation_time"] is None
        assert partner.get("/api/dining/planned-nights/{}".format(evening["night"]["id"])).json()["display_name"] == "Busy"
        day = partner.get("/api/day/" + NIGHT).json()["dining"]["planned"]
        assert day["name"] == "Busy" and day["locked"] is True and day["notes"] == "" and day["surprise"] is False
        cell = next(d for m in partner.get(MONTHS).json() for d in m["days"] if d["date"] == NIGHT)
        assert cell["planned_name"] == "Busy"

    def test_the_hero_and_the_tile_say_busy_not_where(self, partner, evening):
        home = partner.get("/api/home?at=" + NIGHT + "T12:00:00").json()
        assert home["hero"]["title"] == "Busy" and home["hero"]["detail"] == ""

    def test_her_today_brief_says_the_evening_is_taken_and_never_where(self, partner, owner, evening):
        lead = partner.get("/api/day/" + NIGHT + "?brief=true&at=" + NIGHT + "T18:30:00-05:00").json()["today"]["lead"]
        assert lead["title"] == "Evening taken"
        before = partner.get("/api/day/2031-11-06?brief=true&at=2031-11-06T21:00:00-05:00").json()["today"]
        assert before["end"]["lines"] == ["Evening taken"]
        assert before["shutdown"]["dinner"] == {"kind": "taken", "title": "Evening taken"}
        week = partner.get("/api/day/2031-11-04?brief=true&at=2031-11-04T08:00:00-05:00").json()["today"]
        assert not [c for c in week["brief"]["ahead"] if c["section"] == "dining"]
        # His own Today still names it, inside his app.
        his = owner.get("/api/day/2031-11-04?brief=true&at=2031-11-04T08:00:00-05:00").json()["today"]
        assert any(SECRET_PLACE in c["headline"] for c in his["brief"]["ahead"])

    def test_her_today_sentence_says_a_surprise_not_dinner_at_busy(self, partner, evening):
        brief = partner.get("/api/day/" + NIGHT + "?brief=true").json()["brief"]
        assert brief["parts"][0] == "Date night tonight: it's a surprise"
        assert "Busy" not in brief["sentence"]

    def test_a_scan_of_the_evening_is_hidden_from_her_and_not_from_him(self, partner, owner, evening):
        assert partner.get("/api/dining/scans").json() == []
        assert partner.get("/api/dining/scans?date=" + NIGHT).json() == []
        assert partner.get("/api/dining/scans/summary").json() == []
        assert partner.get("/api/dining/nights/" + NIGHT).json()["scans"] == []
        assert len(owner.get("/api/dining/scans?date=" + NIGHT).json()) == 1
        assert len(owner.get("/api/dining/nights/" + NIGHT).json()["scans"]) == 1

    def test_a_calendar_blocks_title_is_not_hers_but_the_day_is_taken(self, partner, owner, evening):
        for route in ("/api/dining/calendar/blocks", "/api/dining/first-screen", MONTHS,
                      "/api/day/" + BLOCK_DAY, "/api/dining/nights/" + BLOCK_DAY):
            r = partner.get(route)
            assert r.status_code == 200 and not _leaks(r, BLOCK_TITLE, "Reyes"), route
        blocks = [b for b in partner.get("/api/dining/calendar/blocks").json() if b["date"] == BLOCK_DAY]
        assert blocks and blocks[0]["block_type"] == "busy" and blocks[0]["label"] is None and blocks[0]["origins"] == []
        cell = next(d for m in partner.get(MONTHS).json() for d in m["days"] if d["date"] == BLOCK_DAY)
        assert cell["block_type"] == "busy" and cell["block_label"] is None and cell["selectable"] is False
        assert BLOCK_TITLE in owner.get("/api/dining/calendar/blocks").text

    def test_the_brief_says_a_busy_evening_to_both_and_what_it_is_to_neither(self, partner, owner, evening):
        """The owner, 2027-01-01: on the screen and in the push. The day is taken was hers already (above)."""
        for who in (partner, owner):
            r = who.get("/api/day/{}?brief=true".format(BLOCK_DAY))
            brief = r.json()["brief"]
            assert "Busy this evening" in brief["parts"] and "Busy this evening" in brief["push"]
            assert BLOCK_TITLE not in str(brief) and "Reyes" not in str(brief)


class TestWhatBecameOfTheSurpriseIsNotHers:
    """Neon review of 2026-11-22, #9: Today's own reads of a night (/api/day, /api/home, the brief's days
    ahead) drew a surprise as "Busy" but kept its status, so she read that he had confirmed it, and drew
    a called-off one as a "Busy" that was cancelled, which Date Night's routes never tell her of at all."""

    AHEAD = "/api/day/2031-11-04?brief=true&at=2031-11-04T08:00:00-05:00"
    HOME = ("/api/home?at=" + NIGHT + "T12:00:00", "/api/home?at=2031-11-05T12:00:00")

    def _status(self, owner, evening, status):
        r = owner.patch("/api/dining/planned-nights/{}".format(evening["night"]["id"]), json={"status": status})
        assert r.status_code == 200, r.text

    def test_a_confirmed_surprise_is_only_busy_to_her(self, partner, owner, evening):
        self._status(owner, evening, "confirmed")
        try:
            assert partner.get("/api/day/" + NIGHT).json()["dining"]["planned"]["status"] == "planned"
            for route in self.HOME + (self.AHEAD, "/api/day/" + NIGHT + "?brief=true"):
                r = partner.get(route)
                assert r.status_code == 200 and "confirmed" not in r.text, route
            assert owner.get("/api/day/" + NIGHT).json()["dining"]["planned"]["status"] == "confirmed"
        finally:
            self._status(owner, evening, "planned")

    def test_a_called_off_surprise_is_a_free_evening_to_her(self, partner, owner, evening):
        self._status(owner, evening, "cancelled")
        try:
            assert partner.get("/api/day/" + NIGHT).json()["dining"]["planned"] is None
            for route in self.HOME + (self.AHEAD, "/api/day/" + NIGHT + "?brief=true"):
                r = partner.get(route)
                assert r.status_code == 200 and "cancelled" not in r.text and "Busy" not in r.text, route
            assert owner.get("/api/day/" + NIGHT).json()["dining"]["planned"]["status"] == "cancelled"
        finally:
            self._status(owner, evening, "planned")


class TestTheIcsIsHis:
    def test_the_planned_nights_download_is_refused_to_her(self, partner, owner, evening):
        # Neon review of 2026-11-22, #18: the file holds his nights, a surprise among them with its
        # STATUS (whether he confirmed it) and CLASS:PRIVATE; her screen never offers it
        # (PlannedNights.jsx, runbook "no .ics download"), and `planned-nights/[^/]+` had let it through.
        for path in ("/api/dining/planned-nights/export.ics", "/api/dining/planned-nights/export.ics/",
                     "/api/dining/planned-nights/export.ics?include_past=true"):
            assert refused(partner.get(path)), path
        assert owner.get("/api/dining/planned-nights/export.ics").status_code == 200
        assert partner.get("/api/dining/planned-nights/{}".format(evening["night"]["id"])).status_code == 200


class TestShePlansAroundIt:
    def test_planning_on_its_evening_is_a_409_that_says_nothing_and_changes_nothing(self, partner, owner, evening):
        r = partner.post("/api/dining/planned-nights", json={"date": NIGHT, "custom_name": "Pizza at home"})
        assert r.status_code == 409 and r.json()["detail"] == "That evening is already taken."
        assert not _leaks(r, SECRET_PLACE, SECRET_NOTE)
        still = next(n for n in owner.get("/api/dining/planned-nights").json() if n["date"] == NIGHT)
        assert still["surprise"] is True and still["restaurant_id"] == evening["place"]["id"] and still["notes"] == SECRET_NOTE

    def test_she_cannot_change_or_remove_it(self, partner, owner, evening):
        night = evening["night"]["id"]
        for r in (partner.patch("/api/dining/planned-nights/{}".format(night), json={"notes": "mine now"}),
                  partner.patch("/api/dining/planned-nights/{}".format(night), json={"status": "cancelled"}),
                  partner.delete("/api/dining/planned-nights/{}".format(night)),
                  partner.delete("/api/dining/planned-nights/by-date/" + NIGHT)):
            assert r.status_code == 403 and not _leaks(r, SECRET_PLACE, SECRET_NOTE), r.text
        assert next(n for n in owner.get("/api/dining/planned-nights").json() if n["date"] == NIGHT)["notes"] == SECRET_NOTE

    def test_a_called_off_surprise_answers_her_as_a_free_date_does(self, partner, owner, evening):
        # Neon review of 2026-11-22, #44: its reads were already a 404 (viewer.called_off), but its
        # changes were the 403 that says a surprise is there, where a free date answers 404.
        night = evening["night"]["id"]
        free = "2031-11-29"
        assert partner.delete("/api/dining/planned-nights/by-date/" + free).status_code == 404
        assert partner.patch("/api/dining/planned-nights/999999", json={"notes": "x"}).status_code == 404
        owner.patch("/api/dining/planned-nights/{}".format(night), json={"status": "cancelled"})
        try:
            for r in (partner.patch("/api/dining/planned-nights/{}".format(night), json={"notes": "mine now"}),
                      partner.delete("/api/dining/planned-nights/{}".format(night)),
                      partner.delete("/api/dining/planned-nights/by-date/" + NIGHT),
                      partner.get("/api/dining/planned-nights/{}".format(night))):
                assert r.status_code == 404 and not _leaks(r, SECRET_PLACE, SECRET_NOTE, "yours"), r.text
            still = owner.get("/api/dining/planned-nights/{}".format(night)).json()
            assert still["notes"] == SECRET_NOTE and still["surprise"] is True
        finally:
            owner.patch("/api/dining/planned-nights/{}".format(night), json={"status": "planned"})

    def test_she_cannot_start_or_make_a_surprise_or_touch_the_hold_on_his_calendar(self, partner, owner, evening):
        r = partner.post("/api/dining/planned-nights", json={"date": "2031-11-20", "custom_name": "x", "surprise": True})
        assert r.status_code == 403
        made = partner.post("/api/dining/planned-nights", json={"date": "2031-11-21", "custom_name": "Tacos"}).json()
        try:
            assert partner.patch("/api/dining/planned-nights/{}".format(made["id"]), json={"surprise": True}).status_code == 403
            assert partner.delete("/api/dining/planned-nights/{}?remove_hold=true".format(made["id"])).status_code == 403
            assert refused(partner.post("/api/dining/planned-nights/{}/hold".format(made["id"]), json={}))
            assert refused(partner.delete("/api/dining/planned-nights/{}/hold".format(made["id"])))
        finally:
            owner.delete("/api/dining/planned-nights/{}".format(made["id"]))

    def test_an_ordinary_night_is_hers_to_plan_change_and_remove(self, partner, owner, evening):
        made = partner.post("/api/dining/planned-nights", json={"date": "2031-11-22", "custom_name": "Tacos", "notes": "Roma"})
        assert made.status_code == 201 and made.json()["display_name"] == "Tacos" and made.json()["locked"] is False
        night = made.json()["id"]
        assert partner.patch("/api/dining/planned-nights/{}".format(night), json={"notes": "Condesa"}).json()["notes"] == "Condesa"
        assert partner.delete("/api/dining/planned-nights/{}".format(night)).status_code == 204

    def test_the_owner_replaces_a_night_on_a_date_as_he_always_could(self, owner, evening):
        r = owner.post("/api/dining/planned-nights", json={"date": NIGHT, "custom_name": "Home", "surprise": False})
        assert r.status_code == 201 and r.json()["custom_name"] == "Home"


BOOKED_DAY = "2031-11-24"
BUSY_WORDS = ("Busy", "surprise", "Google", "calendar", "hold")


@pytest.fixture
def his_calendar(gate, monkeypatch):
    """His Google Calendar, faked: what was written to it, as whom, and nothing that reaches Google."""
    from app.services import google_calendar

    from core import access

    seen = {"patched": [], "made": [], "deleted": [], "fails": None, "meanwhile": None, "events": {}}

    def wait():
        """What someone else does, once, while Google is being waited for."""
        act, seen["meanwhile"] = seen["meanwhile"], None
        if act:
            act()

    def patch(db, event_id, body, calendar=None):
        seen["patched"].append((event_id, body, access.viewer()))
        wait()
        if seen["fails"]:
            raise RuntimeError(seen["fails"])
        seen["events"].setdefault(event_id, {}).update(body)       # as it lands: after what was written meanwhile

    def make(db, body):
        seen["made"].append(body)
        event = "evt-{}".format(len(seen["made"]))
        seen["events"][event] = dict(body)
        return event

    monkeypatch.setattr(google_calendar, "patch_event", patch)
    monkeypatch.setattr(google_calendar, "insert_event", make)

    def delete(db, event_id, calendar=None):
        seen["deleted"].append(event_id)
        wait()

    monkeypatch.setattr(google_calendar, "delete_event", delete)
    return seen


@pytest.fixture
def on_his_calendar(owner, his_calendar):
    """His ordinary night, with a hold on his calendar."""
    night = owner.post("/api/dining/planned-nights", json={"date": BOOKED_DAY, "custom_name": "Don Angie"}).json()
    held = owner.post("/api/dining/planned-nights/{}/hold".format(night["id"]), json={})
    assert held.status_code == 200 and held.json()["calendar_event_id"] == "evt-1", held.text
    yield night
    owner.delete("/api/dining/planned-nights/{}".format(night["id"]))


def _hours(body):
    return body["start"]["dateTime"], body["end"]["dateTime"]


class TestSheRecordsATable:
    """The owner, 2026-12-28: his partner may record a booking already made, and the time she gives it
    moves that night's event on his calendar. Nothing is booked, and no event is made."""

    def _confirm(self, who, night, time="20:15", **more):
        return who.post("/api/dining/planned-nights/{}/confirm".format(night["id"]), json={"reservation_time": time, **more})

    def test_her_time_moves_the_start_and_end_of_that_nights_event_and_nothing_else(self, partner, owner, his_calendar, on_his_calendar):
        r = self._confirm(partner, on_his_calendar)
        assert r.status_code == 200 and (r.json()["reservation_time"], r.json()["status"]) == ("20:15", "confirmed"), r.text
        [(event, body, by)] = his_calendar["patched"]
        assert event == "evt-1" and set(body) == {"start", "end"}
        assert _hours(body) == (BOOKED_DAY + "T20:15:00", BOOKED_DAY + "T22:15:00")
        assert by == "owner", "the app's write, not hers"
        assert len(his_calendar["made"]) == 1 and his_calendar["deleted"] == []
        assert owner.get("/api/dining/planned-nights/{}".format(on_his_calendar["id"])).json()["reservation_time"] == "20:15"

    def test_her_undo_of_the_time_moves_it_back(self, partner, his_calendar, on_his_calendar):
        self._confirm(partner, on_his_calendar)
        r = partner.patch("/api/dining/planned-nights/{}".format(on_his_calendar["id"]),
                          json={"status": "planned", "reservation_time": None})
        assert r.status_code == 200, r.text
        _, body, by = his_calendar["patched"][-1]
        assert set(body) == {"start", "end"} and by == "owner"
        assert _hours(body) == (BOOKED_DAY + "T19:00:00", BOOKED_DAY + "T21:00:00")

    def test_her_undo_of_a_replaced_booking_moves_it_back(self, partner, owner, his_calendar, on_his_calendar):
        booked = self._confirm(owner, on_his_calendar, "19:30").json()
        over = partner.post("/api/dining/planned-nights", json={
            "date": BOOKED_DAY, "custom_name": "Sal's", "status": "confirmed", "reservation_time": "18:15"})
        assert over.status_code == 201, over.text
        event, body, by = his_calendar["patched"][-1]
        assert (event, by) == ("evt-1", "owner") and _hours(body)[0] == BOOKED_DAY + "T18:15:00" and "Sal's" in body["summary"]
        kept = {k: booked[k] for k in ("restaurant_id", "custom_name", "status", "notes", "reservation_time")}
        assert partner.patch("/api/dining/planned-nights/{}".format(on_his_calendar["id"]), json=kept).status_code == 200
        event, body, by = his_calendar["patched"][-1]
        assert (event, by) == ("evt-1", "owner") and body["summary"] == "Dinner — Don Angie"
        assert _hours(body) == (BOOKED_DAY + "T19:30:00", BOOKED_DAY + "T21:30:00")
        assert len(his_calendar["made"]) == 1

    def test_a_table_on_a_free_night_or_one_with_no_event_makes_none(self, partner, his_calendar):
        made = partner.post("/api/dining/planned-nights", json={
            "date": "2031-11-25", "custom_name": "Sal's", "status": "confirmed", "reservation_time": "18:15"})
        assert made.status_code == 201 and made.json()["reservation_time"] == "18:15", made.text
        try:
            assert self._confirm(partner, made.json(), "19:00").status_code == 200
            assert (his_calendar["patched"], his_calendar["made"], his_calendar["deleted"]) == ([], [], [])
        finally:
            partner.delete("/api/dining/planned-nights/{}".format(made.json()["id"]))

    def test_google_down_the_table_is_kept_and_she_reads_nothing_of_his_account(self, partner, owner, his_calendar, on_his_calendar):
        his_calendar["fails"] = "404 for calendars/him@example.invalid/events"
        night = on_his_calendar["id"]
        for r in (self._confirm(partner, on_his_calendar),
                  partner.patch("/api/dining/planned-nights/{}".format(night), json={"reservation_time": "21:00"}),
                  partner.post("/api/dining/planned-nights", json={"date": BOOKED_DAY, "custom_name": "Sal's", "reservation_time": "21:30"})):
            assert r.status_code in (500, 502) and r.json()["detail"].startswith("Saved"), r.text
            assert not _leaks(r, "example.invalid", "404"), r.text
        assert owner.get("/api/dining/planned-nights/{}".format(night)).json()["reservation_time"] == "21:30"
        his = owner.patch("/api/dining/planned-nights/{}".format(night), json={"reservation_time": "20:00"})
        assert "example.invalid" in his.text, "his own error still says why"

    def test_the_owners_confirm_is_what_it_was(self, owner, his_calendar, on_his_calendar):
        assert self._confirm(owner, on_his_calendar, "19:30", duration_minutes=90).status_code == 200
        _, body, _ = his_calendar["patched"][-1]
        assert (body["summary"], body["status"]) == ("Dinner — Don Angie", "confirmed")
        assert _hours(body) == (BOOKED_DAY + "T19:30:00", BOOKED_DAY + "T21:00:00")

    def test_who_recorded_it_is_kept(self, partner, owner, his_calendar, on_his_calendar):
        assert self._confirm(partner, on_his_calendar).status_code == 200
        url = "/api/dining/added-by?kind=night&history=true&id={}".format(on_his_calendar["id"])
        assert '"partner"' in owner.get(url).text
        assert refused(partner.get(url)), "who did what stays the owner's"

    def test_a_surprise_is_refused_by_id_and_by_date_and_nothing_moves(self, partner, owner, evening, his_calendar):
        night = evening["night"]
        assert owner.post("/api/dining/planned-nights/{}/hold".format(night["id"]), json={}).status_code == 200
        r = self._confirm(partner, night, notes="mine")
        assert r.status_code == 403 and r.json() == partner.patch(
            "/api/dining/planned-nights/{}".format(night["id"]), json={"notes": "x"}).json()
        by_date = partner.post("/api/dining/planned-nights", json={
            "date": NIGHT, "custom_name": "Sal's", "status": "confirmed", "reservation_time": "18:15"})
        assert by_date.status_code == 409 and by_date.json()["detail"] == "That evening is already taken."
        for answer in (r, by_date):
            assert not _leaks(answer, SECRET_PLACE, SECRET_NOTE, *BUSY_WORDS), answer.text
        assert his_calendar["patched"] == []
        his = owner.get("/api/dining/planned-nights/{}".format(night["id"])).json()
        assert (his["reservation_time"], his["status"], his["notes"], his["surprise"]) == (None, "planned", SECRET_NOTE, True)

    def test_a_surprise_called_off_answers_her_as_no_night_does(self, partner, owner, evening, his_calendar):
        night = evening["night"]
        assert owner.post("/api/dining/planned-nights/{}/hold".format(night["id"]), json={}).status_code == 200
        owner.patch("/api/dining/planned-nights/{}".format(night["id"]), json={"status": "cancelled"})
        nothing = self._confirm(partner, {"id": 999999})
        called_off = self._confirm(partner, night)
        assert nothing.status_code == called_off.status_code == 404
        assert called_off.json()["detail"].replace(str(night["id"]), "999999") == nothing.json()["detail"]
        assert owner.get("/api/dining/planned-nights/{}".format(night["id"])).json()["status"] == "cancelled"
        # Her table on that evening goes ahead, and Google failing on what he left there is not hers to hear.
        his_calendar["fails"] = "gone"
        hers = partner.post("/api/dining/planned-nights", json={
            "date": NIGHT, "custom_name": "Sal's", "status": "confirmed", "reservation_time": "18:15"})
        assert hers.status_code == 201 and hers.json()["display_name"] == "Sal's", hers.text
        assert not _leaks(hers, SECRET_PLACE, SECRET_NOTE)
        # A night of its own: not the event left there, which stays as it is, nor the row's first date.
        assert hers.json()["calendar_event_id"] is None and hers.json()["created_at"] > night["created_at"]
        assert self._confirm(partner, night, "19:00").status_code == 200
        assert his_calendar["patched"] == [] and his_calendar["deleted"] == []

    def _her_changes(self, partner, night):
        url = "/api/dining/planned-nights/{}".format(night["id"])
        return {"confirm": lambda: self._confirm(partner, night),
                "patch": lambda: partner.patch(url, json={"reservation_time": "20:15"}),
                "post": lambda: partner.post("/api/dining/planned-nights", json={
                    "date": BOOKED_DAY, "custom_name": "Sal's", "reservation_time": "20:15"})}

    @pytest.mark.parametrize("how", ["confirm", "patch", "post"])
    @pytest.mark.parametrize("fails", [None, "gone"])
    def test_a_surprise_made_while_google_answers_is_busy_to_her_and_keeps_what_he_gave_it(
            self, partner, owner, his_calendar, on_his_calendar, how, fails):
        night = on_his_calendar
        url = "/api/dining/planned-nights/{}".format(night["id"])
        his = {"surprise": True, "custom_name": SECRET_PLACE, "notes": SECRET_NOTE, "reservation_time": "21:45"}

        def surprise():
            assert owner.patch(url, json=his).status_code == 200
            his_calendar["fails"] = fails

        his_calendar["meanwhile"] = surprise
        r = self._her_changes(partner, night)[how]()
        assert not _leaks(r, SECRET_PLACE, SECRET_NOTE, "21:45"), r.text
        if fails is None:
            assert r.status_code in (200, 201) and r.json()["locked"] is True, r.text
        now = owner.get(url).json()
        assert {k: now[k] for k in his} == his

    @pytest.mark.parametrize("how", ["confirm", "patch", "post"])
    def test_the_event_says_what_the_night_is_when_a_change_lands_last(self, partner, owner, his_calendar, on_his_calendar, how):
        url = "/api/dining/planned-nights/{}".format(on_his_calendar["id"])
        his_calendar["meanwhile"] = lambda: owner.patch(url, json={
            "surprise": True, "custom_name": SECRET_PLACE, "notes": SECRET_NOTE, "reservation_time": "21:45"})
        self._her_changes(partner, on_his_calendar)[how]()
        event = his_calendar["events"]["evt-1"]
        assert (event["summary"], event["description"], event["visibility"]) == ("Busy", "", "private")
        assert _hours(event) == (BOOKED_DAY + "T21:45:00", BOOKED_DAY + "T23:45:00")
        assert len(his_calendar["patched"]) == 3 and his_calendar["patched"][-1][2] == "owner"

    def test_the_event_is_written_again_once_and_no_more(self, partner, owner, his_calendar, on_his_calendar):
        url, times = "/api/dining/planned-nights/{}".format(on_his_calendar["id"]), iter(["21:00", "21:15", "21:30", "21:45"])

        def again():
            from app.database import SessionLocal
            from app.models import PlannedNight

            with SessionLocal() as db:
                db.get(PlannedNight, on_his_calendar["id"]).reservation_time = next(times)
                db.commit()
            his_calendar["meanwhile"] = again

        his_calendar["meanwhile"] = again
        assert partner.patch(url, json={"reservation_time": "20:15"}).status_code == 200
        his_calendar["meanwhile"] = None
        assert len(his_calendar["patched"]) == 2

    def test_a_hold_with_hours_of_its_own_keeps_them_when_it_is_written_again(self, partner, owner, his_calendar, on_his_calendar):
        url = "/api/dining/planned-nights/{}".format(on_his_calendar["id"])
        hours = {k: his_calendar["events"]["evt-1"][k] for k in ("start", "end")}
        his_calendar["meanwhile"] = lambda: owner.patch(url, json={"surprise": True})
        assert owner.patch(url, json={"custom_name": "Sal's"}).status_code == 200
        event = his_calendar["events"]["evt-1"]
        assert event["summary"] == "Busy" and {k: event[k] for k in hours} == hours
        assert all("start" not in body for _, body, _ in his_calendar["patched"])

    def test_a_new_night_that_became_a_surprise_as_it_was_saved_is_busy_to_her(self, partner, owner, his_calendar):
        from sqlalchemy import event

        from app.database import SessionLocal

        seen = []

        def then(session):
            if seen:
                return
            seen.append(None)
            night = next(n for n in owner.get("/api/dining/planned-nights").json() if n["date"] == "2031-11-26")
            seen[0] = night["id"]
            assert owner.patch("/api/dining/planned-nights/{}".format(night["id"]), json={
                "surprise": True, "custom_name": SECRET_PLACE, "notes": SECRET_NOTE}).status_code == 200

        event.listen(SessionLocal, "after_commit", then)
        try:
            r = partner.post("/api/dining/planned-nights", json={"date": "2031-11-26", "custom_name": "Sal's"})
            assert r.status_code == 201 and r.json()["locked"] is True, r.text
            assert not _leaks(r, SECRET_PLACE, SECRET_NOTE)
        finally:
            event.remove(SessionLocal, "after_commit", then)
            owner.delete("/api/dining/planned-nights/{}".format(seen[0]))

    @pytest.mark.parametrize("change", [{"notes": "By the window"}, {"reservation_time": "21:00"},
                                        {"custom_name": "Rolo's"}, {"status": "planned"}])
    @pytest.mark.parametrize("undoes", ["partner", "owner"])
    def test_an_undo_leaves_a_night_changed_since_as_it_is(self, partner, owner, his_calendar, on_his_calendar, undoes, change):
        mine, theirs = (partner, owner) if undoes == "partner" else (owner, partner)
        url = "/api/dining/planned-nights/{}".format(on_his_calendar["id"])
        assert self._confirm(mine, on_his_calendar).status_code == 200
        before = {"restaurant_id": None, "custom_name": "Don Angie", "status": "planned", "notes": None, "reservation_time": None}
        undo = {**before, "left_as": {**before, "status": "confirmed", "reservation_time": "20:15"}}
        assert theirs.patch(url, json=change).status_code == 200
        event = dict(his_calendar["events"]["evt-1"])
        r = mine.patch(url, json=undo)
        assert r.status_code == 409 and r.json()["detail"] == "That night was changed since, so it was left as it is.", r.text
        now = owner.get(url).json()
        assert {k: now[k] for k in before} == {**undo["left_as"], **change}
        assert his_calendar["events"]["evt-1"] == event

    def test_an_undo_of_what_is_still_there_goes_ahead_and_again_changes_nothing(self, partner, his_calendar, on_his_calendar):
        url = "/api/dining/planned-nights/{}".format(on_his_calendar["id"])
        self._confirm(partner, on_his_calendar)
        before = {"restaurant_id": None, "custom_name": "Don Angie", "status": "planned", "notes": None, "reservation_time": None}
        undo = {**before, "left_as": {**before, "status": "confirmed", "reservation_time": "20:15"}}
        for _ in range(2):                                 # the second: its first answer was lost on the way
            r = partner.patch(url, json=undo)
            assert r.status_code == 200 and {k: r.json()[k] for k in before} == before, r.text
        assert _hours(his_calendar["events"]["evt-1"])[0] == BOOKED_DAY + "T19:00:00"

    def test_an_undo_on_a_surprise_says_only_that_it_is_not_hers(self, partner, evening):
        left = {"restaurant_id": None, "custom_name": "Sal's", "status": "planned", "notes": None, "reservation_time": None}
        r = partner.patch("/api/dining/planned-nights/{}".format(evening["night"]["id"]), json={"status": "planned", "left_as": left})
        assert r.status_code == 403 and r.json()["detail"] == "That night isn't yours to change."

    @pytest.mark.parametrize("how", ["confirm", "patch", "post"])
    def test_a_surprise_made_as_her_change_is_saved_moves_no_event(
            self, partner, owner, his_calendar, on_his_calendar, monkeypatch, how):
        from app.services import surprises

        from core import attribution

        real, night = attribution.note, on_his_calendar

        def note(db, what, kind, entry, **more):
            real(db, what, kind, entry, **more)
            act, his_calendar["meanwhile"] = his_calendar["meanwhile"], None
            if act:
                act()

        def surprise():
            assert owner.patch("/api/dining/planned-nights/{}".format(night["id"]), json={
                "surprise": True, "custom_name": SECRET_PLACE, "notes": SECRET_NOTE}).status_code == 200
            his_calendar["patched"].clear()

        monkeypatch.setattr(surprises, "CHANGED", [])
        monkeypatch.setattr(attribution, "note", note)
        his_calendar["meanwhile"] = surprise
        r = self._her_changes(partner, night)[how]()
        assert r.status_code == 403 and not _leaks(r, SECRET_PLACE, SECRET_NOTE), r.text
        assert his_calendar["patched"] == []

    @pytest.mark.parametrize("how", ["confirm", "patch", "post"])
    @pytest.mark.parametrize("fails", [None, "gone"])
    def test_a_night_he_removed_while_google_answers_is_a_404(self, partner, owner, his_calendar, on_his_calendar, how, fails):
        def remove():
            assert owner.delete("/api/dining/planned-nights/{}".format(on_his_calendar["id"])).status_code == 204
            his_calendar["fails"] = fails

        his_calendar["meanwhile"] = remove
        r = self._her_changes(partner, on_his_calendar)[how]()
        assert r.status_code == 404, r.text

    @pytest.mark.parametrize("by", ["id", "date"])
    def test_a_night_she_removes_is_gone_before_google_is_waited_for(self, partner, owner, his_calendar, on_his_calendar, by):
        url, during = "/api/dining/planned-nights/{}".format(on_his_calendar["id"]), []
        his_calendar["meanwhile"] = lambda: during.append(owner.patch(url, json={"surprise": True}).status_code)
        path = url if by == "id" else "/api/dining/planned-nights/by-date/" + BOOKED_DAY
        assert partner.delete(path).status_code == 204
        assert during == [404] and his_calendar["deleted"] == ["evt-1"]


class TestTheStar:
    def test_she_may_star_a_restaurant_and_nothing_else_on_it(self, partner, owner, evening):
        rid = evening["place"]["id"]
        assert partner.patch("/api/dining/restaurants/{}".format(rid), json={"starred": True}).json()["starred"] is True
        for body in ({"closed": True}, {"name": "Mine"}, {"starred": True, "tip": "x"}, {"booking_url": "https://x.example"}):
            r = partner.patch("/api/dining/restaurants/{}".format(rid), json=body)
            assert r.status_code == 403, body
        after = owner.get("/api/dining/restaurants/{}".format(rid)).json()
        # Her star is hers (2026-11-14, "Split"): his stays as it was.
        assert after["closed"] is False and after["name"] == SECRET_PLACE and after["starred"] is False
        assert partner.get("/api/dining/restaurants/{}".format(rid)).json()["starred"] is True
        partner.patch("/api/dining/restaurants/{}".format(rid), json={"starred": False})

    def test_his_star_is_not_hers(self, partner, owner, evening):
        rid = evening["place"]["id"]
        assert owner.patch("/api/dining/restaurants/{}".format(rid), json={"starred": True}).json()["starred"] is True
        try:
            assert partner.get("/api/dining/restaurants/{}".format(rid)).json()["starred"] is False
        finally:
            owner.patch("/api/dining/restaurants/{}".format(rid), json={"starred": False})


class TestTheVote:
    """The owner, 2026-11-14: partner voting, "Yes". One vote each, seen by both."""

    def test_each_votes_and_sees_the_others(self, partner, owner, evening):
        rid = evening["place"]["id"]
        url = "/api/dining/restaurants/{}/vote".format(rid)
        try:
            assert owner.put(url, json={"vote": "yes"}).status_code == 200
            hers = partner.put(url, json={"vote": "yes"})
            assert hers.status_code == 200, hers.text
            assert (hers.json()["vote"], hers.json()["their_vote"], hers.json()["both_want"]) == ("yes", "yes", True)
            both = partner.get("/api/dining/restaurants", params={"both_want": "true"}).json()
            assert [r["id"] for r in both] == [rid]
            assert partner.put(url, json={"vote": "maybe"}).status_code == 422
        finally:
            owner.put(url, json={"vote": None})
            partner.put(url, json={"vote": None})

    def test_a_vote_on_the_surprise_restaurant_says_nothing_of_the_night(self, partner, owner, evening):
        rid = evening["place"]["id"]
        url = "/api/dining/restaurants/{}/vote".format(rid)
        try:
            owner.put(url, json={"vote": "yes"})
            body = partner.put(url, json={"vote": "yes"}).text
            assert NIGHT not in body and "Busy" not in body
        finally:
            owner.put(url, json={"vote": None})
            partner.put(url, json={"vote": None})


class TestHerAlarmSync:
    """The owner, 2026-11-14: "Let her sync to her own calendar, not mine"."""

    def test_her_sync_writes_nothing_of_his_and_says_so(self, partner, owner, evening, monkeypatch):
        from app.services import google_calendar

        writes = []
        monkeypatch.setattr(google_calendar, "token_available", lambda: True)
        for name in ("insert_event", "patch_event", "delete_event"):
            monkeypatch.setattr(google_calendar, name, lambda *a, **k: writes.append(a) or "e1")
        r = partner.post("/api/dining/alarms/sync")
        assert r.status_code == 200 and r.json()["connect_calendar"] is True and r.json()["ok"] is False
        assert writes == []
        assert partner.get("/api/dining/alarms").json()["can_sync"] is False

    def test_she_cannot_remove_an_alarm_on_his_calendar(self, partner):
        assert refused(partner.delete("/api/dining/alarms/1"))

    def test_the_owner_still_changes_closed(self, owner, evening):
        rid = evening["place"]["id"]
        assert owner.patch("/api/dining/restaurants/{}".format(rid), json={"closed": True}).json()["closed"] is True
        owner.patch("/api/dining/restaurants/{}".format(rid), json={"closed": False})


class TestTodayWithoutCareer:
    def test_her_home_has_no_career_tile_and_his_does(self, partner, owner, career):
        hers, his = partner.get("/api/home").json(), owner.get("/api/home").json()
        assert "career" not in hers["tiles"] and "career" in his["tiles"]
        assert not _leaks(partner.get("/api/home"), CAREER_CO, "/career")

    def test_her_search_has_no_career_and_finds_what_is_hers(self, partner, owner, career, evening):
        hers = partner.post("/api/search", json={"q": "Zyntrax"})
        assert hers.status_code == 200 and "career" not in hers.json()["results"] and not _leaks(hers, CAREER_CO)
        assert hers.json()["total"] == 0
        assert owner.post("/api/search", json={"q": "Zyntrax"}).json()["results"]["career"]
        found = partner.post("/api/search", json={"q": SECRET_PLACE})
        assert [h["title"] for h in found.json()["results"]["dining"]] == [SECRET_PLACE]

    def test_her_search_is_by_words_and_never_asks_the_free_embedder(self, partner, monkeypatch):
        from server import meaning

        sent = []
        monkeypatch.setattr(meaning, "nearest", lambda term, limit=5, **kw: sent.append(term) or {"ok": True, "hits": {}, "note": ""})
        body = partner.post("/api/search", json={"q": "taco place in Roma"}).json()
        assert sent == [] and body["meaning"]["note"] == "Searched by words only."
        # Nor the on-server one, whose index holds his notes and his Career.
        monkeypatch.setenv("LOCAL_EMBED_URL", "http://embedder:8080")
        body = partner.post("/api/search", json={"q": "taco place in Roma"}).json()
        assert sent == [] and body["meaning"]["note"] == "Searched by words only."


class TestHerNeedsYou:
    def test_it_holds_the_trips_deadlines_and_a_tables_release_and_none_of_his_machinery(self, partner, owner, monkeypatch):
        from server import attention

        def one(id_, section):
            return lambda: [attention.item(id_, "now", section, "title " + id_)]

        for name, section in (("money", "money"), ("notion", "sync"), ("jobs", "schedules"),
                              ("captures", "capture"), ("trip", "trip"), ("dining", "dining")):
            monkeypatch.setitem(attention.SOURCES, name, one(name, section))
        attention.forget()
        mine = {i["id"] for i in owner.get("/api/attention").json()["items"]}
        hers = {i["id"] for i in partner.get("/api/attention").json()["items"]}
        attention.forget()
        assert {"money", "notion", "jobs", "captures", "trip", "dining"} <= mine
        # Money is on hers since 2026-11-14, read as her (signals.PARTNER_SOURCES: her own connections and cards).
        assert hers == {"trip", "dining", "money"}

    def test_each_person_has_a_list_of_their_own_and_the_cache_never_hands_one_the_others(self, partner, owner, monkeypatch):
        from core import access
        from server import attention

        # Money answers to whoever the list is for: here, his card is due and nothing of hers is.
        monkeypatch.setitem(attention.SOURCES, "money", lambda: [] if access.is_partner() else [
            attention.item("m", "today", "money", "Card due")])
        attention.forget()
        assert owner.get("/api/attention").json()["counts"]["today"] >= 1
        assert partner.get("/api/attention").json()["counts"]["today"] == 0
        assert owner.get("/api/attention").json()["counts"]["today"] >= 1
        attention.forget()
        assert partner.get("/api/attention").json()["counts"]["today"] == 0
        assert owner.get("/api/attention").json()["counts"]["today"] >= 1
        attention.forget()

    def test_she_cannot_act_on_an_item(self, partner):
        assert refused(partner.post("/api/attention/act", json={"op": "retry", "id": "x"}))
        # Nor undo one of his Money actions from the bell.
        assert refused(partner.post("/api/attention/act", json={"op": "money-undo",
                                                                "undo": {"of": "answer", "stream_id": 1, "before": ""}}))


class TestHerSavedEventsAreHers:
    def test_today_and_the_day_read_each_persons_own(self, gate, monkeypatch, tmp_path, partner, owner):
        import city

        monkeypatch.setattr(city, "SAVED_DB", str(tmp_path / "saved.db"))
        mine = city.access_gate.user_key_for_email(OWNER_EMAIL)
        hers = city.access_gate.user_key_for_email(PARTNER_EMAIL)
        conn = city._saved_conn()
        for key, title in ((mine, "His jazz night"), (hers, "Her pottery class")):
            conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, venue, saved_at) "
                         "VALUES (?, ?, ?, ?, ?, 1)", (key, title, NIGHT, title, "somewhere"))
        conn.commit()
        conn.close()
        his_day, her_day = owner.get("/api/day/" + NIGHT), partner.get("/api/day/" + NIGHT)
        assert "His jazz night" in his_day.text and "Her pottery class" not in his_day.text
        assert "Her pottery class" in her_day.text and "His jazz night" not in her_day.text
        assert [h["title"] for h in partner.post("/api/search", json={"q": "pottery"}).json()["results"]["city"]] == ["Her pottery class"]
        assert partner.post("/api/search", json={"q": "jazz"}).json()["results"]["city"] == []
        assert [h["title"] for h in owner.post("/api/search", json={"q": "jazz"}).json()["results"]["city"]] == ["His jazz night"]
        assert owner.post("/api/search", json={"q": "pottery"}).json()["results"]["city"] == []

    def test_his_weekly_review_and_meaning_index_hold_only_his(self, gate, monkeypatch, tmp_path):
        """The jobs that read saved events with no viewer (the weekly review, the
        meaning index) follow the same rule as the screens: hers are never his."""
        from datetime import date

        import city
        from server import main, meaning

        monkeypatch.setattr(city, "SAVED_DB", str(tmp_path / "saved.db"))
        mine = city.access_gate.user_key_for_email(OWNER_EMAIL)
        hers = city.access_gate.user_key_for_email(PARTNER_EMAIL)
        conn = city._saved_conn()
        for key, title in ((mine, "His jazz night"), (hers, "Her surprise concert")):
            conn.execute("INSERT INTO saved_events (user_key, event_key, event_date, title, venue, saved_at) "
                         "VALUES (?, ?, ?, ?, ?, 1)", (key, title, NIGHT, title, "somewhere"))
        conn.commit()
        conn.close()
        day = date.fromisoformat(NIGHT)
        facts = main._review_facts(day, day, day)
        assert [e["title"] for e in facts["events"]] == ["His jazz night"]
        assert [t["title"] for t in meaning._events()] == ["His jazz night"]


class TestThePullToRefreshWorks:
    """Today's pull reads Home; Date Night's reads the months, the plans, the open night and the alarms.
    Every one is a read she may make, so no pull ends in a refusal."""

    @pytest.mark.parametrize("route", [
        "/api/home", "/api/dining/calendar/months", "/api/dining/planned-nights", "/api/dining/nights/" + NIGHT,
        "/api/dining/alarms", "/api/dining/first-screen", "/api/attention", "/api/timers",
    ])
    def test_it_is_an_answer_and_not_a_refusal(self, partner, route):
        r = partner.get(route)
        assert r.status_code == 200 and not refused(r), (route, r.status_code)


class TestHerRestaurantHasNoEditTime:
    def test_her_restaurant_has_no_edit_time_that_dates_his_checks(self, partner, owner, evening):
        place = evening["place"]["id"]
        assert partner.get("/api/dining/restaurants/{}".format(place)).json()["updated_at"] is None
        assert owner.get("/api/dining/restaurants/{}".format(place)).json()["updated_at"]
        listed = [r for r in partner.get("/api/dining/restaurants").json() if r["id"] == place]
        assert listed and listed[0]["updated_at"] is None


class TestPushIsPerPerson:
    """A phone is his or hers (core/push.py). He gets what he always got; she gets a cook timer, the trip and
    a table's release, on her own phone, and nothing of his: not the brief, not Needs-you, not a message
    with no kind, not the icon's count of his Needs-you items."""

    @staticmethod
    def sub(name):
        return {"endpoint": "https://web.push.apple.com/" + name, "keys": {"p256dh": "p" + name, "auth": "a" + name}}

    @pytest.fixture
    def phones(self, gate, partner, owner, monkeypatch):
        from core import push

        monkeypatch.setattr(push, "keys", lambda: {"private_pem": "x", "public_key": "PUBLIC"})
        sent = []

        def fake(subscription, payload, pem, contact, ttl, *_more):
            sent.append((subscription["endpoint"].rsplit("/", 1)[1], payload))
            return "ok"

        monkeypatch.setattr(push, "_push", fake)
        for name in ("his", "hers"):
            push.unsubscribe(self.sub(name)["endpoint"])
        # Each phone says where it reached the app, so the messages sent are Declarative Web Push
        # ones, which carry the icon's count.
        assert owner.post("/api/push/subscribe", json={"subscription": self.sub("his"), "label": "his phone"},
                          headers={"Origin": "https://his.example.invalid"}).status_code == 200
        assert partner.post("/api/push/subscribe", json={"subscription": self.sub("hers"), "label": "her phone"},
                            headers={"Origin": "https://hers.example.invalid"}).status_code == 200
        yield sent
        for name in ("his", "hers"):
            push.unsubscribe(self.sub(name)["endpoint"])

    def test_each_subscription_is_kept_for_the_person_who_made_it(self, phones):
        from core import push

        kept = {s["endpoint"].rsplit("/", 1)[1]: s["person"] for s in push.subscriptions()}
        assert kept["his"] == "owner" and kept["hers"] == "partner"

    def test_her_alerts_screen_is_her_phones_and_not_his_contact(self, partner, owner, phones):
        hers, his = partner.get("/api/push/status").json(), owner.get("/api/push/status").json()
        assert [p["label"] for p in hers["phones"]] == ["her phone"] and hers["subscriptions"] == 1
        assert "contact" not in hers and OWNER_EMAIL not in str(hers)
        assert {p["label"] for p in his["phones"]} >= {"his phone", "her phone"} and "contact" in his

    @pytest.mark.parametrize("kind,hers", [
        (None, False), ("brief", False), ("needs-bills", False), ("needs-charges", False), ("needs-recurring", False),
        ("needs-pace", False), ("needs-banks", False), ("needs-sync", False),
        ("timer", True), ("trip", True), ("release-t15", True), ("release-t2", True),
    ])
    def test_what_each_phone_is_sent(self, phones, kind, hers):
        from core import push

        phones.clear()
        push.send("Title", "Body", kind=kind)
        reached = {name for name, _ in phones}
        assert ("his" in reached) is True, kind               # his phone gets everything, as before
        assert ("hers" in reached) is hers, kind

    def test_a_test_goes_to_the_phone_of_whoever_asked_and_to_no_one_else(self, partner, owner, phones):
        phones.clear()
        assert partner.post("/api/push/test", json={}).status_code == 200
        assert {n for n, _ in phones} == {"hers"}
        phones.clear()
        assert owner.post("/api/push/test", json={}).status_code == 200
        assert {n for n, _ in phones} == {"his"}
        phones.clear()
        partner.post("/api/push/test", json={"endpoint": self.sub("his")["endpoint"]})
        assert phones == []                                   # she cannot aim one at his phone

    def test_the_icons_count_of_his_needs_you_is_never_put_on_her_phone(self, phones):
        import json

        from core import push

        push.set_badge_source(lambda: 7)
        try:
            phones.clear()
            push.send("Title", "Body", kind="timer", url="/kitchen")
        finally:
            push.set_badge_source(None)
        by_phone = {name: json.loads(payload) for name, payload in phones}
        assert set(by_phone) == {"his", "hers"}
        assert by_phone["his"]["app_badge"] == "7"
        assert "app_badge" not in by_phone["hers"] and "app_badge" not in by_phone["hers"]["notification"]
        assert by_phone["hers"]["notification"]["navigate"].startswith("https://hers.example")

    def test_she_reads_and_changes_only_her_own_phones_preferences(self, partner, owner, phones):
        mine, hers = self.sub("his")["endpoint"], self.sub("hers")["endpoint"]
        assert partner.post("/api/push/prefs", json={"endpoint": mine}).status_code == 404
        assert partner.post("/api/push/prefs", json={"endpoint": mine, "prefs": {"timers": "off"}}).status_code == 404
        assert owner.post("/api/push/prefs", json={"endpoint": mine}).json()["prefs"]["timers"] == "on"
        assert partner.post("/api/push/prefs", json={"endpoint": hers, "prefs": {"timers": "off"}}).json()["prefs"]["timers"] == "off"
        assert owner.post("/api/push/prefs", json={"endpoint": mine}).json()["prefs"]["timers"] == "on"

    def test_she_cannot_remove_his_phone_or_take_its_address_over(self, partner, owner, phones):
        from core import push

        before = push.status()["subscriptions"]
        gone = partner.post("/api/push/unsubscribe", json={"endpoint": self.sub("his")["endpoint"]}).json()
        assert gone["removed"] == 0 and push.status()["subscriptions"] == before
        r = partner.post("/api/push/subscribe", json={"subscription": self.sub("his"), "label": "mine now"})
        assert r.status_code == 400 and push.status()["subscriptions"] == before
        assert {s["endpoint"].rsplit("/", 1)[1]: s["person"] for s in push.subscriptions()}["his"] == "owner"
        assert partner.post("/api/push/unsubscribe", json={"endpoint": self.sub("hers")["endpoint"]}).json()["removed"] == 1

    def test_the_owner_removes_any_as_before(self, owner, phones):
        assert owner.post("/api/push/unsubscribe", json={"endpoint": self.sub("hers")["endpoint"]}).json()["removed"] == 1

    def test_a_store_from_before_people_keeps_every_phone_as_his(self, tmp_path, monkeypatch):
        import sqlite3

        from core import push

        old = tmp_path / "old-push.db"
        conn = sqlite3.connect(str(old))
        conn.executescript("""
            CREATE TABLE subscriptions (endpoint TEXT PRIMARY KEY, body TEXT NOT NULL, label TEXT,
                created_at TEXT NOT NULL, last_ok TEXT, failures INTEGER NOT NULL DEFAULT 0);
            INSERT INTO subscriptions (endpoint, body, label, created_at) VALUES ('https://old.example/1', '{}', 'old', 'x');
        """)
        conn.commit()
        conn.close()
        monkeypatch.setenv("PUSH_DB_PATH", str(old))
        assert [(s["label"], s["person"]) for s in push.subscriptions()] == [("old", "owner")]


class TestNothingSheCanReadHoldsASecret:
    """The sweep: with the surprise, the Career role, and the calendar title all in place,
    every route open to her in Today, Date Night, push and the shell is read, and none of them
    holds a word of any. A route added later under these prefixes is read here too."""

    PREFIXES = ("/api/dining", "/api/home", "/api/day", "/api/brief", "/api/attention", "/api/push",
                "/api/timers", "/api/prefs", "/api/me")
    SECRETS = (SECRET_NOTE, "the ring", CAREER_CO, CAREER_ROW, "Zyntrax", BLOCK_TITLE, "Reyes")

    def test_every_open_read_is_clean(self, app, partner, owner, evening, career):
        from core import access

        fill = {"night_id": evening["night"]["id"], "restaurant_id": evening["place"]["id"],
                "target": NIGHT, "date": NIGHT}

        def filled(path):
            return re.sub(r"\{([^}:]+)(:[^}]*)?\}", lambda m: str(fill.get(m.group(1), 1)), path)

        read, leaks = [], []
        for method, path in _gated_routes(app):
            if method != "GET" or not path.startswith(self.PREFIXES) or path == "/api/events":
                continue
            if not access.partner_allows(method, filled(path)):
                continue
            r = partner.get(filled(path))
            read.append(path)
            leaks += [(path, w) for w in _leaks(r, *self.SECRETS)]
            # The place's name belongs in lists of restaurants and in a night's candidates, and nowhere
            # that ties it to the surprise.
            # "What the scans taught" lists restaurants with too few scans (its gaps) by name; that the
            # surprise's scan is not among what it counts is test_prime_speed_leaves_out_the_surprise.
            if not path.startswith(("/api/dining/restaurants", "/api/dining/nights", "/api/dining/discoveries",
                                    "/api/dining/launchpad", "/api/dining/alarms", "/api/dining/drop-checks",
                                    "/api/dining/first-screen", "/api/dining/prime-speed")):
                leaks += [(path, SECRET_PLACE) for _ in _leaks(r, SECRET_PLACE)]
        assert len(read) > 20, read
        assert not leaks, leaks
        # The same sweep is not vacuous: the owner's own reads of these do carry them.
        assert _leaks(owner.get("/api/dining/planned-nights"), SECRET_NOTE)

    def test_the_first_screen_lists_the_restaurant_only_as_a_restaurant(self, partner, evening):
        body = partner.get("/api/dining/first-screen").json()
        night = next(n for n in body["plans"] if n["date"] == NIGHT)
        assert night["display_name"] == "Busy" and night["restaurant_id"] is None


class TestDateNightToolsAreHers:
    """The owner, 2026-11-13: "Let her use the date night tools". Scans, drop checks, alarms, an
    evening marked busy or maybe, the calendar's pull, what the scans taught: each hers, and each
    still keeps a surprise's evening."""

    FREE_DAY = "2031-11-20"
    HIS_CALENDAR_DAY = "2031-11-21"

    def test_what_the_scans_taught_leaves_out_the_surprise(self, partner, owner, evening):
        place = evening["place"]["id"]
        hers = partner.get("/api/dining/prime-speed", params={"window_days": 3650})
        assert hers.status_code == 200, hers.text
        assert place not in [p["restaurant_id"] for p in hers.json()["proposals"]]
        assert all(g["scans"] == 0 for g in hers.json()["gaps"] if g["restaurant_id"] == place)
        his = owner.get("/api/dining/prime-speed", params={"window_days": 3650}).json()
        assert place in [p["restaurant_id"] for p in his["proposals"]]

    def test_she_cannot_remove_a_scan_of_the_surprise(self, partner, owner, evening):
        scan = evening["scan"]["id"]
        assert partner.delete("/api/dining/scans/{}".format(scan)).status_code == 404
        assert scan in [s["id"] for s in owner.get("/api/dining/scans", params={"date": NIGHT}).json()]

    def test_she_logs_a_scan_and_asks_the_queue(self, partner, owner, evening):
        made = partner.post("/api/dining/scans", json={"date": self.FREE_DAY, "restaurant_id": evening["place"]["id"],
                                                     "result": "partial"})
        assert made.status_code == 201, made.text
        try:
            assert partner.post("/api/dining/scans/queue", json={"dates": [self.FREE_DAY]}).status_code == 200
        finally:
            assert partner.delete("/api/dining/scans/{}".format(made.json()["id"])).status_code == 204

    def test_she_marks_a_free_evening_and_clears_it(self, partner, owner, evening):
        made = partner.post("/api/dining/calendar/blocks",
                            json={"date": self.FREE_DAY, "block_type": "busy", "source": "google_sync"})
        assert made.status_code == 201, made.text
        assert made.json()["source"] == "manual"            # never passed off as his calendar's
        assert partner.delete("/api/dining/calendar/blocks/{}".format(made.json()["id"])).status_code == 204

    def test_the_surprise_evening_is_taken(self, partner, evening):
        r = partner.post("/api/dining/calendar/blocks", json={"date": NIGHT, "block_type": "busy"})
        assert r.status_code == 409 and "Le Bernardin" not in r.text

    def test_her_change_to_his_mark_keeps_his_title(self, partner, owner, evening):
        r = partner.post("/api/dining/calendar/blocks", json={"date": BLOCK_DAY, "block_type": "maybe"})
        assert r.status_code == 201, r.text
        assert BLOCK_TITLE not in r.text
        mine = [b for b in owner.get("/api/dining/calendar/blocks").json() if b["date"] == BLOCK_DAY]
        assert mine and mine[0]["label"] == BLOCK_TITLE and mine[0]["block_type"] == "maybe"

    def test_a_day_from_his_google_calendar_is_not_hers(self, partner, owner, evening):
        made = owner.post("/api/dining/calendar/blocks",
                          json={"date": self.HIS_CALENDAR_DAY, "block_type": "busy", "label": "Dentist", "source": "google_sync"})
        assert made.status_code == 201, made.text
        try:
            assert partner.post("/api/dining/calendar/blocks",
                                json={"date": self.HIS_CALENDAR_DAY, "block_type": "maybe"}).status_code == 409
            assert partner.delete("/api/dining/calendar/blocks/{}".format(made.json()["id"])).status_code == 404
        finally:
            owner.delete("/api/dining/calendar/blocks/{}".format(made.json()["id"]))


class TestTripAIToolsAreHers:
    """The owner, 2026-11-14: "Let her use the AI budget wherever it is applicable". Trip's menu reader, its
    research and a place's live check are hers; each route that names a trip or a page holds a private one
    from her (apps/trip/tests/test_trip_private.py). The calendar switch is still his: it writes HIS Google
    Calendar."""

    def test_the_tools_are_open_to_her(self):
        from core import access

        for method, path in (("POST", "/api/trip/menu"), ("POST", "/api/trip/research/hours"),
                             ("POST", "/api/trip/research/events"), ("POST", "/api/trip/places/abc/live")):
            assert access.partner_allows(method, path), (method, path)

    def test_the_calendar_switch_and_its_neighbors_stay_his(self):
        from core import access

        for method, path in (("POST", "/api/trip/calendar"), ("GET", "/api/trip/calendar"),
                             ("POST", "/api/trip/research/hours/extra"), ("POST", "/api/trip/places/abc/live/x"),
                             ("DELETE", "/api/trip/menu")):
            assert not access.partner_allows(method, path), (method, path)


class TestHerBoardIsHers:
    """The airport board (2026-11-14, apps/dining/app/routers/board.py) through the gate: her board is her
    own targets, the surprise's night is never on it, and she cannot answer a drop of his. A restaurant she
    starred keeps its drops when he plans a surprise there (rewritten 2026-11-15: this asserted the restaurant
    vanished from her board, which was the surprise told). The sweep above reads her board too; this one puts
    the surprise inside the board's horizon."""

    def test_the_surprise_is_not_on_her_board(self, partner, owner):
        from datetime import timedelta

        from app.services.booking_window import today_local

        made = owner.post("/api/dining/restaurants", json={
            "name": "Zeta Board Room", "drop_type": "rolling", "days_out": 5, "drop_hour": 9, "drop_minute": 0,
            "platform": "resy", "booking_url": "https://resy.com/cities/new-york-ny/venues/zeta-board-room"})
        assert made.status_code == 201, made.text
        place = made.json()
        night = (today_local() + timedelta(days=12)).isoformat()
        plan = owner.post("/api/dining/planned-nights", json={
            "date": night, "restaurant_id": place["id"], "notes": "the ring", "surprise": True})
        assert plan.status_code == 201, plan.text
        try:
            assert partner.patch("/api/dining/restaurants/{}".format(place["id"]), json={"starred": True}).status_code == 200
            his = owner.get("/api/dining/board")
            assert his.status_code == 200 and "Zeta Board Room" in his.text
            hers = partner.get("/api/dining/board")
            assert hers.status_code == 200, hers.text
            # The night itself, not the text: a drop for a later night of hers may fall on that date.
            shown = hers.json()
            assert "the ring" not in hers.text
            assert night not in [n["date"] for n in shown["nights"]]
            assert night not in [n["date"] for t in shown["targets"] + shown["skipped"]
                                 for n in t["nights"] + t["booked_nights"]]
            assert "Zeta Board Room" in hers.text, "her star's other drops stay: their going was the tell"
            target = next(t for t in his.json()["targets"] if t["restaurant_name"] == "Zeta Board Room"
                          and night in [n["date"] for n in t["nights"]])
            r = partner.post("/api/dining/board/outcome", json={
                "restaurant_id": target["restaurant_id"], "drop_at": target["drop_at"], "outcome": "missed"})
            assert r.status_code == 404 and "Zeta" not in r.text
            assert partner.get("/api/dining/board/history").status_code == 200
        finally:
            owner.delete("/api/dining/planned-nights/{}".format(plan.json()["id"]))
            owner.delete("/api/dining/restaurants/{}".format(place["id"]))


    def test_his_live_check_on_a_called_off_surprise_does_not_light_her_board(self, partner, owner):
        # Neon review of 2026-11-22, #24: a called-off surprise's evening is free to her, so her star's
        # drop chases it; his scan of that place for that evening (a Scan records no person) lit her
        # target "live", the place he had planned there, which viewer.surprise_dates keeps from her lists.
        from datetime import timedelta

        from app.services.booking_window import today_local

        made = owner.post("/api/dining/restaurants", json={
            "name": "Zeta Live Room", "drop_type": "rolling", "days_out": 5, "drop_hour": 9, "drop_minute": 0,
            "platform": "resy", "booking_url": "https://resy.com/cities/new-york-ny/venues/zeta-live-room"})
        assert made.status_code == 201, made.text
        place = made.json()
        night = (today_local() + timedelta(days=12)).isoformat()
        plan = owner.post("/api/dining/planned-nights", json={
            "date": night, "restaurant_id": place["id"], "surprise": True}).json()
        scan = owner.post("/api/dining/scans", json={"date": night, "restaurant_id": place["id"], "result": "open"})
        assert scan.status_code == 201, scan.text
        try:
            owner.patch("/api/dining/planned-nights/{}".format(plan["id"]), json={"status": "cancelled"})
            assert partner.patch("/api/dining/restaurants/{}".format(place["id"]), json={"starred": True}).status_code == 200
            assert owner.patch("/api/dining/restaurants/{}".format(place["id"]), json={"starred": True}).status_code == 200
            hers = [t for t in partner.get("/api/dining/board").json()["targets"]
                    if t["restaurant_id"] == place["id"] and night in [n["date"] for n in t["nights"]]]
            assert hers, "the evening is free to her, so her star's drop chases it"
            assert all(t["status"] != "live" for t in hers), hers
            his = [t for t in owner.get("/api/dining/board").json()["targets"]
                   if t["restaurant_id"] == place["id"] and night in [n["date"] for n in t["nights"]]]
            assert his and his[0]["status"] == "live"
        finally:
            partner.patch("/api/dining/restaurants/{}".format(place["id"]), json={"starred": False})
            owner.patch("/api/dining/restaurants/{}".format(place["id"]), json={"starred": False})
            owner.delete("/api/dining/scans/{}".format(scan.json()["id"]))
            owner.delete("/api/dining/planned-nights/{}".format(plan["id"]))
            owner.delete("/api/dining/restaurants/{}".format(place["id"]))


class TestASurpriseReleaseIsUnnamedOnHisScreens:
    """His widget and his 07:30 lock-screen push are glanced at by whoever is near his phone, so a table
    release for a surprise night names no restaurant there (server/widgets.py). Neon review of 2026-11-22:
    #25, the widget learned which drops those are by re-planning the alarms at the moment it was asked,
    while Needs-you's answer could be up to 30 seconds old, so a surprise's drop cached just before its
    release was named just after it; #11, the morning push named it outright."""

    @pytest.fixture
    def drop(self, owner):
        from datetime import datetime, time, timedelta

        from app.services.booking_window import today_local

        made = owner.post("/api/dining/restaurants", json={
            "name": "Zeta Quiet Room", "drop_type": "rolling", "days_out": 5, "drop_hour": 9, "drop_minute": 0})
        assert made.status_code == 201, made.text
        place = made.json()
        night = today_local() + timedelta(days=12)
        plan = owner.post("/api/dining/planned-nights", json={
            "date": night.isoformat(), "restaurant_id": place["id"], "surprise": True}).json()
        opens = datetime.combine(night - timedelta(days=5), time(9, 0))
        try:
            yield {"name": place["name"], "before": opens - timedelta(seconds=10), "after": opens + timedelta(seconds=5)}
        finally:
            owner.delete("/api/dining/planned-nights/{}".format(plan["id"]))
            owner.delete("/api/dining/restaurants/{}".format(place["id"]))

    def test_the_widget_does_not_name_a_cached_surprise_drop_just_after_it_opens(self, drop, monkeypatch):
        from server import attention, widgets

        cached = {"items": attention.dining_drops(drop["before"])}       # Needs-you's answer, kept 30s
        assert drop["name"] in str(cached)
        later = widgets._surprise_release_ids
        monkeypatch.setattr(widgets, "_surprise_release_ids", lambda now=None: later(drop["after"]))
        assert drop["name"] not in str(widgets.quiet_releases(cached))

    def test_a_releases_time_is_said_with_its_zone(self, drop):
        """Read on the trip's clock while away, a bare 9:00 was taken for 9:00 there."""
        from datetime import datetime

        from app.services.booking_window import app_tz
        from server import attention

        [one] = [i for i in attention.dining_drops(drop["before"]) if drop["name"] in i["title"]]
        at = datetime.fromisoformat(one["at"])
        assert at.tzinfo is not None and at.utcoffset() == at.replace(tzinfo=app_tz()).utcoffset()

    def test_the_morning_push_does_not_name_a_surprise_drop(self, drop):
        from datetime import date

        from server import attention, brief

        out = brief.answer(today=date.today(), built={}, attention={"items": attention.dining_drops(drop["before"])},
                           nights=[], meals=[], saved=[])
        assert drop["name"] not in out["push"] and "A table releases at 9:00am" in out["push"]
        assert drop["name"] in out["sentence"], "inside his app the brief still names it"


class TestTripBookingsFlightsAndTransit:
    """Bookings from mail, flight status and transit times (2026-11-14): her reads answer for a trip she
    can see, a private trip's are the same 404 as the trip, and the Unfiled tray (a booking that matched
    no trip may be the surprise) and the flight budget are his alone."""

    SHARED = "eeeeeeee-0000-0000-0000-00000000000a"
    PRIVATE = "eeeeeeee-0000-0000-0000-00000000000b"

    @pytest.fixture
    def booked(self, app, env):
        import json as _json
        from apps.trip import db as trip_db

        conn = trip_db.connect()
        try:
            for trip_id, name, private in ((self.SHARED, "Lisbon", 0), (self.PRIVATE, "Surprise Kyoto", 1)):
                conn.execute("INSERT OR REPLACE INTO trips (id, name, start_date, end_date, kind, private) "
                             "VALUES (?, ?, '2031-12-01', '2031-12-08', 'planned', ?)", (trip_id, name, private))
            rows = ((self.SHARED, "attached", "TP201"), (self.PRIVATE, "attached", "JL5"), (None, "unfiled", "UA88"))
            for n, (trip_id, state, ident) in enumerate(rows):
                conn.execute("INSERT OR REPLACE INTO bookings (message_id, kind, natural, fields_json, source, trip_id, "
                             "state) VALUES (?, 'flight', ?, ?, 'jsonld', ?, ?)",
                             ("m{}".format(n), "n{}".format(n),
                              _json.dumps({"flight_number": ident, "departs": "2031-12-01T10:00"}), trip_id, state))
            conn.commit()
        finally:
            conn.close()
        yield
        conn = trip_db.connect()
        try:
            conn.execute("DELETE FROM bookings WHERE natural IN ('n0', 'n1', 'n2')")
            conn.execute("DELETE FROM trips WHERE id IN (?, ?)", (self.SHARED, self.PRIVATE))
            conn.commit()
        finally:
            conn.close()

    def test_she_reads_the_bookings_and_flights_of_a_trip_she_can_see(self, partner, booked):
        r = partner.get("/api/trip/bookings", params={"trip": self.SHARED})
        assert r.status_code == 200, r.text
        body = r.json()
        assert [b["fields"]["flight_number"] for b in body["bookings"]] == ["TP201"]
        # Not how many wait in his tray, and not his AeroAPI budget.
        assert "unfiled" not in body and "budget" not in body["flights"]
        flights = partner.get("/api/trip/flights", params={"trip": self.SHARED})
        assert flights.status_code == 200 and flights.json()["configured"] is False
        assert "not configured" in flights.json()["reason"]

    def test_a_private_trips_are_the_same_404_as_the_trip(self, partner, booked):
        for path in ("/api/trip/bookings", "/api/trip/flights"):
            r = partner.get(path, params={"trip": self.PRIVATE})
            assert r.status_code == 404, (path, r.status_code)
            assert "JL5" not in r.text and "Kyoto" not in r.text
        assert partner.get("/api/trip/transit/legs", params={"trip": self.PRIVATE, "date": "2031-12-01"}).status_code == 404
        assert partner.post("/api/trip/transit/leave", params={"trip": self.PRIVATE},
                            json={"lat": 1, "lon": 1, "stop_id": "x"}).status_code == 404

    def test_the_unfiled_tray_and_the_budget_are_his(self, partner, owner, booked):
        assert refused(partner.get("/api/trip/bookings/unfiled"))
        assert refused(partner.get("/api/trip/flights/settings"))
        assert refused(partner.post("/api/trip/bookings/1/file", json={"trip_id": self.SHARED}))
        tray = owner.get("/api/trip/bookings/unfiled")
        assert tray.status_code == 200
        assert [b["fields"]["flight_number"] for b in tray.json()["bookings"]] == ["UA88"]
        mine = owner.get("/api/trip/bookings", params={"trip": self.PRIVATE}).json()
        assert mine["unfiled"] == 1 and mine["flights"]["budget"]["budget_cents"] == 400

    def _status(self, booking_trip):
        """A polled flight_status row for the shared trip's TP201, as flights.run_once leaves one."""
        from apps.trip import db as trip_db

        conn = trip_db.connect()
        try:
            booking_id = conn.execute("SELECT id FROM bookings WHERE natural = 'n0'").fetchone()["id"]
            conn.execute("UPDATE bookings SET trip_id = ?, state = 'attached' WHERE id = ?", (booking_trip, booking_id))
            conn.execute("INSERT OR REPLACE INTO flight_status (key, trip_id, ident, departs_at, booking_id, data_json, "
                         "polls, polled_at) VALUES (?, ?, 'TP201', '2031-12-01T10:00:00Z', ?, '{\"status\": \"Scheduled\"}', "
                         "1, '2031-11-30T10:00:00Z')", ("b:{}".format(booking_id), booking_trip, booking_id))
            conn.commit()
            return booking_id
        finally:
            conn.close()

    def _her_flights(self, partner):
        r = partner.get("/api/trip/flights", params={"trip": self.SHARED})
        assert r.status_code == 200, r.text
        return [f["ident"] for f in r.json()["flights"]]

    @pytest.mark.parametrize("how", ["tray", "dismiss", "private"])
    def test_a_flight_moved_off_her_trip_leaves_her_screen(self, partner, owner, booked, how):
        """Its status row follows the booking: back to the tray or dismissed it is gone; onto a private
        trip it is that trip's, the same 404 as the trip."""
        booking_id = self._status(self.SHARED)
        try:
            assert self._her_flights(partner) == ["TP201"]
            if how == "dismiss":
                r = owner.post("/api/trip/bookings/{}/dismiss".format(booking_id))
            else:
                r = owner.post("/api/trip/bookings/{}/file".format(booking_id),
                               json={"trip_id": self.PRIVATE if how == "private" else None})
            assert r.status_code == 200, r.text
            assert self._her_flights(partner) == []
            assert partner.get("/api/trip/bookings", params={"trip": self.SHARED}).json()["bookings"] == []
            mine = owner.get("/api/trip/flights", params={"trip": self.PRIVATE}).json()["flights"]
            assert [f["ident"] for f in mine] == (["TP201"] if how == "private" else [])
        finally:
            from apps.trip import db as trip_db

            conn = trip_db.connect()
            conn.execute("DELETE FROM flight_status WHERE booking_id = ?", (booking_id,))
            conn.commit()
            conn.close()

    def test_her_transit_reads_fall_back_to_walking_without_a_key(self, partner, booked, monkeypatch):
        monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
        r = partner.get("/api/trip/transit/legs", params={"trip": self.SHARED, "date": "2031-12-01"})
        assert r.status_code == 200 and r.json()["configured"] is False and r.json()["legs"] == []
        assert "not configured" in r.json()["reason"]

    def test_handoff_refuses_partner_through_real_gate_and_allows_owner(self, partner, owner):
        r = partner.post("/api/handoff", json={"path": "/today", "title": "Today"})
        assert refused(r)
        ok = owner.post("/api/handoff", json={"client_id": "mac-1", "path": "/today", "title": "Today", "device": "Mac"})
        assert ok.status_code == 200 and ok.json()["ok"] is True
