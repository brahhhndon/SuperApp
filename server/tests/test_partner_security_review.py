"""Regression tests for the partner-access security review (2026-11-11): each asserts the owner's policy
for something the review found open. F4 (a private purchase's category through per-category figures) is
the Money fork's and is not here."""
import base64
import os
import re

import pytest
from server.tests.test_partner_access import (  # noqa: F401
    env, app, gate, partner, owner, tunnel, refused, TestClient, OUTSIDE_IP, WRITE_HEADER, _gated_routes)

LABEL, SHOP = "anniversary ring", "tiffany"


@pytest.fixture
def seeded(env, app, monkeypatch):
    from apps.money import db as money_db
    from apps.money import sorting
    monkeypatch.setenv("MONEY_TOKEN_KEY", base64.urlsafe_b64encode(b"k" * 32).decode())
    from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
    conn = money_db.connect()
    try:
        card = add_account(conn, add_login(conn, "Chase"), "rv-card", "credit", "credit card", name="Rv card")
        [secret, plain] = insert(conn, plaid_tx(card, 640.0, "2026-10-12", merchant="Tiffany", tx_id="rv-secret"),
                                 plaid_tx(card, 5.0, "2026-10-13", merchant="Blue Bottle", tx_id="rv-plain"))
        sorting.sort_new(conn, [secret, plain], claude=False)
        conn.execute("UPDATE transactions SET private = 1, private_label = ?, private_source = 'you' WHERE id = ?",
                     (LABEL, secret))
        conn.commit()
        yield {"secret": secret, "plain": plain, "card": card, "conn": conn}
    finally:
        conn.execute("DELETE FROM transactions WHERE id IN ('rv-secret', 'rv-plain')")
        conn.commit()
        conn.close()


class TestF1EncodedQuestionMark:
    def test_unlocked_with_encoded_qmark_reaches_the_denied_handler(self, partner, seeded):
        r = partner.get("/api/money/transactions/{}%3F/unlocked".format(seeded["secret"]))
        assert refused(r), (r.status_code, r.text[:200])

    def test_unlocked_with_encoded_hash(self, partner, seeded):
        r = partner.get("/api/money/transactions/{}%23/unlocked".format(seeded["secret"]))
        assert refused(r), (r.status_code, r.text[:200])

    def test_shop_private(self, partner, seeded):
        r = partner.get("/api/money/transactions/{}%3F/shop-private".format(seeded["secret"]))
        assert refused(r)


    def test_the_dining_hold_route_with_an_encoded_question_mark(self, partner):
        assert refused(partner.delete("/api/dining/planned-nights/1%3F/hold"))
        assert refused(partner.delete("/api/dining/planned-nights/1%23/hold"))


class TestF1EveryEncodingTheGateAndTheRouterMightReadDifferently:
    """The gate judges the path the router uses (`scope["path"]`), whatever was encoded."""

    DENIED = ["/api/career/stats", "/api/money/private-shops", "/api/mcp"]

    @pytest.mark.parametrize("path", [
        "/api/career%2Fstats",                      # %2F decodes to a slash before both
        "/api/career%3Fstats",                      # an encoded ? stays in the path
        "/api/career%23stats",
        "/api/kitchen/%2e%2e/career/stats",         # dot segments, encoded
        "/api/kitchen/%2E%2E/career/stats",
        "/api/kitchen/..%2fcareer/stats",
        "/api/money/private-shops%3F",
        "/api/money/private-shops%23x",
        "/api/mcp%3F",
        "/api//career/stats",
        "/api/career/stats%00",
        "/api/career/stats%0a",
    ])
    def test_a_denied_route_is_refused_however_it_is_spelled(self, partner, path):
        r = partner.get(path)
        assert r.status_code in (403, 404), (path, r.status_code, r.text[:120])
        assert "roles" not in r.text and "achievements" not in r.text

    @pytest.mark.parametrize("path", [
        "/api/career%252Fstats",                    # double-encoded: a literal %2F, no route matches
        "/api/career%253Fstats",
        "/api/kitchen/%252e%252e/career/stats",
    ])
    def test_a_double_encoded_path_never_returns_data(self, partner, path):
        r = partner.get(path)
        assert r.status_code != 200 or "roles" not in r.text, (path, r.status_code, r.text[:120])

    def test_the_gate_reads_the_routers_path(self):
        source = open(os.path.join(os.path.dirname(__file__), "..", "main.py"), encoding="utf-8").read()
        gate = source[source.index("async def access_gate"):source.index("async def _serve_as")]
        assert 'request.scope["path"]' in gate and "request.url.path" not in gate
        serve = source[source.index("async def _serve_as"):source.index('@app.get("/api/me")')]
        assert "request.url.path" not in serve


class TestF1TheSweepOverEncodedCharacters:
    """Every route she is refused stays refused when a path parameter carries an encoded `?` or `#`.

    The gate and the router once read such a path differently: the gate saw the path cut at the
    character and judged an open route, the router ran the denied handler. This is every
    registered route, not the three the review happened to find."""

    @pytest.mark.parametrize("encoded", ["%3F", "%23"])
    def test_a_denied_route_is_never_reached_by_an_encoded_character_in_a_parameter(self, partner, app, encoded):
        from core import access

        reached = []
        checked = 0
        for method, pattern in _gated_routes(app):
            if access.partner_allows(method, re.sub(r"\{[^}]+\}", "1", pattern)):
                continue
            for param in re.finditer(r"\{[^}]+\}", pattern):
                url = pattern[:param.start()] + "1" + encoded + pattern[param.end():]
                url = re.sub(r"\{[^}]+\}", "1", url)
                response = partner.request(method, url)
                checked += 1
                if not refused(response):
                    reached.append((method, url, response.status_code))
        assert checked > 50, "the sweep found almost no denied routes with a parameter: it is not sweeping"
        assert not reached, reached[:10]


# ---------------------------------------------------------------- Money settings / safe
class TestF_MoneySettingsVisible:
    def test_settings_get_shows_cushion_payday_faceid(self, partner, owner, seeded):
        from apps.money import db as money_db
        conn = seeded["conn"]
        money_db.set_setting(conn, "cushion", "777")
        money_db.set_setting(conn, "payday", "2031-01-15")
        conn.commit()
        r = partner.get("/api/money/settings")
        body = r.json()
        assert not ({"face_id", "claude_joint", "auto_accept", "set_aside_yearly", "partner_cushion",
                     "partner_payday"} & set(body)), body
        # Her own cushion and payday (2026-11-14), never his.
        assert set(body) <= {"partner_name", "split_shared", "cushion", "payday"}
        assert body["cushion"] == "0" and body["payday"] == "auto", body
        assert {"cushion", "payday", "face_id"} <= set(owner.get("/api/money/settings").json())

    def test_safe_to_spend_carries_neither_his_cushion_nor_a_way_to_subtract_it(self, partner, owner, seeded):
        from apps.money import db as money_db
        conn = seeded["conn"]
        before = money_db.setting(conn, "cushion")
        money_db.set_setting(conn, "cushion", "500")
        conn.commit()
        try:
            his = owner.get("/api/money/safe").json()
            hers = partner.get("/api/money/safe").json()
        finally:
            money_db.set_setting(conn, "cushion", before)
            conn.commit()
        assert his["cushion"] == 500.0                                   # his own figure is unchanged
        assert hers["cushion"] == 0.0 and hers["set_aside"] is None
        # "safe" is checking less bills (less cushion): with no cushion in it, nothing here recovers his.
        assert round(hers["checking_total"] - hers["leaving_total"] - hers["safe"], 2) == 0.0
        # The payday is a date and how it was found, never the paycheck's name or amount.
        assert set(hers["payday"]) <= {"date", "how"}

    def test_todays_tile_dates_the_same_balances_as_her_own_money(self, partner, owner, seeded):
        from datetime import datetime, timedelta, timezone
        from apps.money.tests.conftest import add_account, add_login
        conn = seeded["conn"]
        read = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
        ids = []
        try:
            for bank, account, whose in (("Fabrikam", "Everyday", "me"), ("Contoso", "Bills", "partner")):
                ids.append(add_login(conn, bank))
                add_account(conn, ids[-1], "old-" + whose, "depository", "checking", name=account)
                conn.execute("UPDATE logins SET owner = ?, status = 'reconnect' WHERE id = ?", (whose, ids[-1]))
                conn.execute("UPDATE accounts SET owner = ?, balance_at = ? WHERE login_id = ?", (whose, read, ids[-1]))
            conn.commit()
            for viewer, name in ((owner, "Everyday"), (partner, "Bills")):
                tile = viewer.get("/api/home").json()["tiles"]["money"]
                assert tile["old_checking"] == [{"name": name, "since": read}]
                assert [(a["name"], a["as_of"]) for a in viewer.get("/api/money/safe").json()["checking"]] == [(name, read)]
            conn.execute("UPDATE logins SET status = 'ok'")
            conn.execute("UPDATE accounts SET balance_at = ?", (datetime.now(timezone.utc).isoformat(),))
            conn.commit()
            assert "old_checking" not in partner.get("/api/home").json()["tiles"]["money"]
        finally:
            for i in ids:
                conn.execute("DELETE FROM accounts WHERE login_id = ?", (i,))
                conn.execute("DELETE FROM logins WHERE id = ?", (i,))
            conn.commit()

    def test_status_lists_his_connections(self, partner, seeded):
        r = partner.get("/api/money/status")
        logins = r.json()["logins"]
        assert all((l["owner"] or "me") == "partner" for l in logins), logins[:2]


class TestF_Healthz:
    def test_healthz_gives_her_career_counts(self, partner):
        r = partner.get("/healthz")
        assert "career" not in r.json().get("sections", {})

    def test_section_status_is_refused_to_her(self, partner):
        """/api/status names every section and Career's counts (#30)."""
        r = partner.get("/api/status")
        assert r.status_code == 403, (r.status_code, r.text[:160])
        assert "career" not in r.text

    def test_schedule_run_history_is_refused_to_her(self, partner):
        r = partner.get("/api/schedules/career_backup/runs")
        assert r.status_code == 403, (r.status_code, r.text[:160])


class TestF_JobTiming:
    def test_open_reads_carry_no_job_timing(self, partner):
        bad = []
        for path in ("/api/dining/calendar/sync/status", "/api/dining/discoveries/status", "/api/trip/status",
                     "/api/city/sources", "/api/dining/drop-checks/pending", "/api/dining/scans/summary",
                     "/api/trip/research", "/api/money/status", "/api/push/status", "/api/dining/discoveries/run/progress"):
            r = partner.get(path)
            t = r.text
            if any(k in t for k in ('"next_run"', '"jobs"', '"next_sync"', '"daily_at"')):
                bad.append((path, r.status_code, t[:160]))
        assert not bad


# ---------------------------------------------------------------- Date Night
from server.tests.test_partner_access import evening, NIGHT, SECRET_PLACE  # noqa: E402,F401


class TestF_DiningLeaks:
    def test_restaurant_nights_carries_his_block_title(self, partner, owner, evening):
        from datetime import date, timedelta
        day = (date.today() + timedelta(days=40)).isoformat()
        b = owner.post("/api/dining/calendar/blocks", json={"date": day, "block_type": "busy", "label": "Oncologist Dr Q"})
        assert b.status_code == 201, b.text
        try:
            r = partner.get("/api/dining/restaurants/{}/nights".format(evening["place"]["id"]),
                            params={"include_unavailable": "true", "limit": 40})
            mine = owner.get("/api/dining/restaurants/{}/nights".format(evening["place"]["id"]), params={"include_unavailable": "true", "limit": 40})
            assert "Oncologist" not in r.text
            assert "Oncologist" in mine.text          # his own view is unchanged
            assert '"block_type"' in r.text            # she still sees that the day is taken
        finally:
            owner.delete("/api/dining/calendar/blocks/{}".format(b.json()["id"]))

    def test_live_check_on_surprise_evening_marks_the_place(self, partner, owner, evening):
        s = owner.post("/api/dining/scans", json={"date": NIGHT, "restaurant_id": evening["place"]["id"],
                                                  "result": "open", "detail": "2 tables 7:30", "checked_by": "live"})
        assert s.status_code == 201, s.text
        try:
            body = partner.get("/api/dining/nights/" + NIGHT).json()
            rows = body["alarm"] + body["open_now"] + body["out"]
            mine = [r for r in rows if r["restaurant"]["id"] == evening["place"]["id"]]
            assert not any(r["verdict"].get("live") for r in mine)
        finally:
            owner.delete("/api/dining/scans/{}".format(s.json()["id"]))


class TestF_ShopWithAPrivatePurchase:
    """A shop with one private purchase among ordinary ones opens for her like any other (F5)."""

    def _world(self, seeded):
        from apps.money import sorting
        from apps.money.tests.conftest import insert, plaid_tx
        conn = seeded["conn"]
        [ordinary] = insert(conn, plaid_tx(seeded["card"], 20.0, "2026-10-14", merchant="Tiffany", tx_id="rv-tiff-ord"))
        sorting.sort_new(conn, [ordinary], claude=False)
        conn.commit()
        return conn

    def test_the_shop_sheet_opens_from_its_ordinary_purchases_and_says_nothing_of_the_private_one(self, partner, owner, seeded):
        conn = self._world(seeded)
        try:
            key = partner.get("/api/money/transactions/rv-tiff-ord").json()["merchant_key"]
            plain_key = partner.get("/api/money/transactions/" + seeded["plain"]).json()["merchant_key"]
            sheet = partner.get("/api/money/shops/{}".format(key))
            plain = partner.get("/api/money/shops/{}".format(plain_key))
            assert sheet.status_code == plain.status_code == 200
            body = sheet.json()
            assert body["count"] == 1 and body["total"] == 20.0                     # the ordinary purchase only
            assert [p["amount"] for p in body["purchases"]] == [20.0]
            assert "640" not in sheet.text and LABEL not in sheet.text
            assert body["streams"] == [] and body["auto_tags"] == []
        finally:
            conn.execute("DELETE FROM transactions WHERE id = 'rv-tiff-ord'")
            conn.commit()

    def test_a_rules_coverage_count_does_not_include_the_private_purchase(self, partner, seeded):
        from apps.money import shops
        conn = self._world(seeded)
        try:
            key = partner.get("/api/money/transactions/rv-tiff-ord").json()["merchant_key"]
            conn.execute("INSERT INTO rules (merchant_key, label, category) VALUES (?, 'Tiffany', 'shopping')", (key,))
            # Both purchases at the shop, the private one too, were sorted by that rule.
            conn.execute("UPDATE transactions SET category = 'shopping', category_source = 'rule', category_reason = ? "
                         "WHERE merchant_key = ?", (shops.SHOP_REASONS[0], key))
            conn.commit()
            assert shops.covers_shop(conn, key, "shopping") == 2                      # the rule did cover both
            rule = partner.get("/api/money/shops/{}".format(key)).json()["rule"]
            assert rule["covers"] == 1                                                # she is told of the ordinary one only
        finally:
            conn.execute("DELETE FROM rules WHERE merchant_key = (SELECT merchant_key FROM transactions WHERE id = 'rv-tiff-ord')")
            conn.execute("UPDATE transactions SET category_source = 'plaid', category_reason = '' WHERE id = 'rv-secret'")
            conn.execute("DELETE FROM transactions WHERE id = 'rv-tiff-ord'")
            conn.commit()

    def test_a_shop_kept_private_as_a_whole_still_looks_like_an_unknown_shop(self, partner, seeded):
        conn = self._world(seeded)
        try:
            key = partner.get("/api/money/transactions/rv-tiff-ord").json()["merchant_key"]
            conn.execute("INSERT INTO private_shops (merchant_key) VALUES (?)", (key,))
            conn.commit()
            kept = partner.get("/api/money/shops/{}".format(key))
            unknown = partner.get("/api/money/shops/e:no-such-shop")
            assert kept.status_code == unknown.status_code == 404
            assert kept.json() == unknown.json()
        finally:
            conn.execute("DELETE FROM private_shops WHERE merchant_key = (SELECT merchant_key FROM transactions "
                         "WHERE id = 'rv-tiff-ord')")
            conn.execute("DELETE FROM transactions WHERE id = 'rv-tiff-ord'")
            conn.commit()

    def test_the_owners_sheet_for_that_shop_is_as_it_was(self, owner, seeded):
        conn = self._world(seeded)
        try:
            key = owner.get("/api/money/transactions/rv-tiff-ord").json()["merchant_key"]
            assert owner.get("/api/money/shops/{}".format(key)).status_code == 404   # his own rule, unchanged
        finally:
            conn.execute("DELETE FROM transactions WHERE id = 'rv-tiff-ord'")
            conn.commit()


# ---------------------------------------------------------------- the mirror (F10, F11)
def _text(name, value):
    return {name: {"type": "rich_text", "rich_text": [{"plain_text": value, "text": {"content": value}}]}}


@pytest.fixture
def mirror_dining_and_city(env):
    """A restaurant row whose properties name a night, and his saved event, each in a labelled source."""
    from core import mirror

    title = {"Name": {"type": "title", "title": [{"plain_text": "Contramar Zeta", "text": {"content": "Contramar Zeta"}}]}}
    rest_props = {**title, **_text("Last live check", "Fri Nov 7 for 2: 7:30pm · checked 14:02"),
                  **_text("Link status", "ok (live check): Resy knows this page"), **_text("Flag note", "ask about the cake")}
    event_props = {"Name": {"type": "title", "title": [{"plain_text": "His saved show", "text": {"content": "His saved show"}}]}}
    conn = mirror.connect()
    try:
        for ds, label, pid, props in (("f" * 32, "dining / Restaurants", "4", rest_props),
                                      ("a" * 32, "city / Saved events", "5", event_props)):
            mirror.upsert(conn, ds, {"id": pid * 32, "last_edited_time": "2031-01-01T00:00:00.000Z", "properties": props}, "sweep")
            mirror._advance(conn, ds, [], label=label)
        conn.commit()
        yield
    finally:
        conn.execute("DELETE FROM rows WHERE data_source IN (?, ?)", ("f" * 32, "a" * 32))
        conn.execute("DELETE FROM sync_cursors WHERE data_source IN (?, ?)", ("f" * 32, "a" * 32))
        conn.commit()
        conn.close()


class TestF10F11TheMirrorFeed:
    def test_a_restaurants_last_live_check_does_not_name_a_night_to_her(self, partner, owner, mirror_dining_and_city):
        hers, his = partner.get("/api/sync").text, owner.get("/api/sync").text
        assert "Contramar Zeta" in hers                       # the restaurant itself is hers to read
        for tooling in ("Last live check", "Fri Nov 7", "Link status", "Flag note", "ask about the cake"):
            assert tooling not in hers, tooling
        assert "Fri Nov 7 for 2" in his and "Link status" in his   # his feed is unchanged

    def test_his_saved_events_are_not_in_her_feed(self, partner, owner, mirror_dining_and_city):
        assert "His saved show" not in partner.get("/api/sync").text
        assert "His saved show" in owner.get("/api/sync").text

    def test_she_is_still_caught_up_after_the_filter(self, partner, mirror_dining_and_city):
        body = partner.get("/api/sync").json()
        assert body["next"] == body["latest"] and body["more"] is False


class TestF12TheCalendarSyncStatus:
    def test_she_gets_what_her_status_bar_draws_and_no_job_timing(self, partner, owner):
        hers = partner.get("/api/dining/calendar/sync/status").json()
        assert set(hers) == {"authorized", "scheduler_running", "last_synced_row_at"}, hers
        his = owner.get("/api/dining/calendar/sync/status").json()
        for key in ("jobs", "next_sync", "message", "last_run", "sync_scheduled"):
            assert key in his                                   # his answer is unchanged


class TestF7ConnectionsAreHerOwn:
    def test_she_sees_her_own_connection_and_none_of_his(self, partner, owner, seeded):
        from apps.money.tests.conftest import add_login
        conn = seeded["conn"]
        his = add_login(conn, "Zeta Federal")
        hers = add_login(conn, "Kappa Credit Union")
        conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (hers,))
        conn.commit()
        try:
            mine = [l["institution_name"] for l in owner.get("/api/money/status").json()["logins"]]
            seen = partner.get("/api/money/status").json()
            assert "Zeta Federal" in mine and "Kappa Credit Union" in mine      # his view lists both
            assert [l["institution_name"] for l in seen["logins"]] == ["Kappa Credit Union"]
            assert seen["last_run"] is None and seen["plaid"]["problem"] is None
        finally:
            conn.execute("DELETE FROM logins WHERE id IN (?, ?)", (his, hers))
            conn.commit()
