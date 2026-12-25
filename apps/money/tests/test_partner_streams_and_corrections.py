"""One private purchase of his says nothing about where it was, whatever else is hers there; and a purchase
whose shop Plaid corrects to one kept private is hidden like any other from there (review of 2026-12-24)."""

from __future__ import annotations

import json
import os
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.money import agent, db, insights, passkeys, privacy, recurring, safe, sorting, sync
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from apps.money.tests.test_sorting_and_sync import _sync_client
from core import access

TODAY = date(2026, 12, 24)
SHOPS = {"Tunewave": 11.99, "Filmbox": 15.49}


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app)


@pytest.fixture
def as_her():
    token = access.set_viewer(access.PARTNER)
    yield
    access.reset_viewer(token)


@pytest.fixture
def home(conn):
    """Her checking, on a connection she made, with a subscription at each shop; his card."""
    her_login = add_login(conn, "Her Bank")
    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (her_login,))
    add_account(conn, her_login, "hers", current=2000.0, available=2000.0, name="Her checking", owner="partner")
    add_account(conn, add_login(conn, "Amex"), "his", "credit", "credit card", name="Gold")
    ids = {}
    for n, (shop, price) in enumerate(SHOPS.items()):
        ids[shop] = insert(conn, *[plaid_tx("hers", price, day, merchant=shop, primary="ENTERTAINMENT",
                                            detailed="ENTERTAINMENT_TV_AND_MOVIES")
                                   for day in ("2026-09-2{}".format(6 + n), "2026-10-2{}".format(6 + n), "2026-11-2{}".format(6 + n))])
        sorting.sort_new(conn, ids[shop], claude=False)
    recurring.detect(conn, TODAY)
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM recurring WHERE status = 'established'").fetchone()[0] == 2
    return ids


def _gift(conn, shop, account="his", amount=60.0, day="2026-12-20"):
    [tx] = insert(conn, plaid_tx(account, amount, day, merchant=shop, tx_id="gift", primary="ENTERTAINMENT",
                                 detailed="ENTERTAINMENT_TV_AND_MOVIES"))
    sorting.sort_new(conn, [tx], claude=False)
    privacy.make_private(conn, tx)
    conn.commit()
    return tx


def _tool(run, conn, args):
    try:
        out = run(conn, args, TODAY)
        out.pop("proposal", None)
        return out
    except ValueError as exc:
        return str(exc)


def _everything_she_reads(client, conn, home):
    day = {"today": TODAY.isoformat()}
    month = dict(day, month="2026-12")
    urls = [(u, day) for u in ("overview", "safe", "recurring", "recurring/calendar", "forecast", "yearly", "activity",
                               "review", "review/need", "month-review", "tags", "rules", "categories", "with-partner", "work")]
    urls += [(u, month) for u in ("month-review", "spending", "spending/shops", "spending/days", "recurring/calendar")]
    urls += [("recurring/{}".format(r[0]), day) for r in conn.execute("SELECT id FROM recurring").fetchall()]
    for shop, ids in home.items():
        urls.append(("shops/e:ent-{}".format(shop.lower()), month))
        urls += [("transactions/{}".format(ids[0]) + tail, day) for tail in ("", "/repeats", "/rule")]
    urls += [("transactions/gift" + tail, day) for tail in ("", "/repeats", "/rule", "/split", "/tags")]
    out = {}
    for url, params in urls:
        r = client.get("/api/money/" + url, params=params)
        out[url + json.dumps(params)] = (r.status_code, r.json())
    for shop, ids in home.items():
        out["batch " + shop] = client.post("/api/money/transactions/batch/preview", json={"ids": ids, "category": "gifts"}).json()
        out["search " + shop] = client.post("/api/money/search", json={"q": shop}).json()
        out["find " + shop] = client.post("/api/money/shops/find", json={"q": shop}).json()
        args = {"shop": shop.lower(), "category": "gifts"}
        out["ask rule " + shop] = _tool(agent.t_propose_rule, conn, args)
        out["ask move " + shop] = _tool(agent.t_propose_category, conn, args)
    out["ask recurring"] = agent.recurring_for_claude(conn)
    return out


def test_which_shop_his_private_purchase_was_at_changes_nothing_she_reads(client, conn, home, as_her):
    _gift(conn, "Tunewave")
    here = _everything_she_reads(client, conn, home)
    there_row = plaid_tx("his", 60.0, "2026-12-20", merchant="Filmbox", tx_id="gift")
    conn.execute("UPDATE transactions SET name = ?, merchant_name = ?, merchant_key = 'e:ent-filmbox', "
                 "merchant_entity_id = 'ent-filmbox' WHERE id = 'gift'", (there_row["name"], there_row["merchant_name"]))
    conn.commit()
    there = _everything_she_reads(client, conn, home)
    assert {k for k in here if here[k] != there[k]} == set()


def test_her_own_subscription_keeps_its_name_everywhere(client, conn, home, as_her):
    def named():
        until = TODAY + timedelta(days=30)
        return {"recurring": {i["name"] for i in client.get("/api/money/recurring").json()["items"]},
                "safe": {x["name"] for x in safe.leaving(conn, TODAY, until)},
                "coming": {x["name"] for x in client.get("/api/money/overview", params={"today": TODAY.isoformat()}).json()["coming"]},
                "forecast": {e["name"] for e in insights.forecast(conn, TODAY, 30)["events"]},
                "ask": {i["name"] for i in agent.recurring_for_claude(conn)}}
    before = named()
    assert all("Tunewave" in names for names in before.values()), before
    _gift(conn, "Tunewave")
    assert named() == before
    stream = conn.execute("SELECT id FROM recurring WHERE merchant_key = 'e:ent-tunewave'").fetchone()[0]
    assert client.patch("/api/money/recurring/{}".format(stream), json={"answer": "yes"}).status_code == 200


def test_ask_money_offers_her_a_rule_there_as_at_any_shop(conn, home, as_her):
    _gift(conn, "Tunewave")
    offer = agent.t_propose_rule(conn, {"shop": "tunewave", "category": "gifts"}, TODAY)
    assert offer["title"] == "Always put Tunewave in Gifts" and offer["count"] == 3
    # At a shop kept private as a whole, still as at one nothing has.
    conn.execute("INSERT INTO private_shops (merchant_key) VALUES ('e:ent-filmbox')")
    for shop in ("filmbox", "nowhere"):
        with pytest.raises(ValueError, match="^No shop Money can offer a rule for matches that$"):
            agent.t_propose_rule(conn, {"shop": shop, "category": "gifts"}, TODAY)


def test_a_stream_with_a_private_charge_in_it_or_at_a_private_shop_is_still_hidden(client, conn, home, as_her):
    _gift(conn, "Tunewave", account="hers", amount=11.99, day="2026-12-22")
    conn.execute("INSERT INTO private_shops (merchant_key) VALUES ('e:ent-filmbox')")
    conn.commit()
    assert client.get("/api/money/recurring").json()["items"] == []
    for (stream,) in conn.execute("SELECT id FROM recurring").fetchall():
        assert client.get("/api/money/recurring/{}".format(stream)).status_code == 404
    assert "Tunewave" not in str(safe.leaving(conn, TODAY, TODAY + timedelta(days=40)))


def test_the_owner_still_has_the_whole_shop_unnamed(client, conn, home):
    _gift(conn, "Tunewave")
    assert "Tunewave" not in {i["name"] for i in client.get("/api/money/recurring").json()["items"]}


# ── What a private purchase's own row says ───────────────────────────────────

def test_a_private_purchase_does_not_say_it_is_work_or_split(client, conn, home, as_her):
    _gift(conn, "Tunewave")
    before = client.get("/api/money/transactions/gift").json()
    conn.execute("INSERT INTO work_trips (id, name, start, \"end\") VALUES (1, 'Offsite', '2026-12-18', '2026-12-22')")
    conn.execute("UPDATE transactions SET work = 1, work_trip_id = 1, shared = 1 WHERE id = 'gift'")
    conn.execute("INSERT INTO splits (transaction_id, line, amount, category) VALUES ('gift', 1, 30, 'gifts'), ('gift', 2, 30, 'coffee')")
    conn.commit()
    assert client.get("/api/money/transactions/gift").json() == before


def test_a_purchase_shown_again_does_not_say_it_was_private(client, conn, home):
    tx = _gift(conn, "Tunewave")
    conn.execute("UPDATE transactions SET private_label = 'Anniversary present' WHERE id = ?", (tx,))
    privacy.make_public(conn, tx)
    conn.commit()
    token = access.set_viewer(access.PARTNER)
    try:
        row = client.get("/api/money/transactions/gift").json()
    finally:
        access.reset_viewer(token)
    assert "Anniversary" not in str(row) and "shown_again" not in str(row) and not row["private"]


def test_the_count_to_look_over_is_only_what_she_can(client, conn, home, as_her):
    def new():
        return client.get("/api/money/overview", params={"today": TODAY.isoformat()}).json()["new"]
    before = new()
    _gift(conn, "Tunewave")
    assert new() == before


# ── Tags: his words on a private purchase ────────────────────────────────────

def _tag(client, tx, *names):
    client.put("/api/money/transactions/{}/tags".format(tx), json={"names": list(names)})


def _tags(client, person):
    token = access.set_viewer(person)
    try:
        return {t["name"]: (t["id"], t["count"]) for t in client.get("/api/money/tags").json()["items"]}
    finally:
        access.reset_viewer(token)


@pytest.fixture
def tagged(client, conn, home):
    _gift(conn, "Tunewave")
    _tag(client, "gift", "shared", "hush")
    _tag(client, home["Tunewave"][0], "shared")
    _tag(client, home["Tunewave"][1], "mine")
    return home


def test_she_removes_a_tag_as_if_no_private_purchase_had_it(client, conn, tagged, as_her):
    tag = _tags(client, access.PARTNER)["shared"][0]
    gone = client.delete("/api/money/tags/{}".format(tag))
    assert gone.status_code == 200 and gone.json()["purchases"] == 1
    assert "shared" not in _tags(client, access.PARTNER)
    assert _tags(client, access.OWNER)["shared"][1] == 1                       # still on his
    client.post("/api/money/transactions/batch/undo", json={"undo": gone.json()["undo"]})
    assert _tags(client, access.PARTNER)["shared"][1] == 1 and _tags(client, access.OWNER)["shared"][1] == 2


def test_a_word_only_he_used_is_a_new_one_when_she_renames_to_it(client, conn, tagged, as_her):
    tag = _tags(client, access.PARTNER)["mine"][0]
    answers = [client.patch("/api/money/tags/{}".format(tag), json={"name": name}).json() for name in ("Unused", "Hush")]
    assert answers == [{"id": tag, "name": "Unused", "was": "mine", "merged": False},
                       {"id": tag, "name": "Hush", "was": "Unused", "merged": False}]
    assert _tags(client, access.PARTNER)["Hush"] == (tag, 1)
    assert _tags(client, access.OWNER)["Hush"][1] == 2                         # his keeps the word


def test_her_rename_leaves_his_private_purchase_its_word(client, conn, tagged, as_her):
    tag = _tags(client, access.PARTNER)["shared"][0]
    assert client.patch("/api/money/tags/{}".format(tag), json={"name": "Ours"}).json() == {
        "id": tag, "name": "Ours", "was": "shared", "merged": False}
    assert set(_tags(client, access.PARTNER)) == {"Ours", "mine"}
    assert _tags(client, access.OWNER)["shared"][1] == 1
    # Onto one she can see: one tag, as before.
    merged = client.patch("/api/money/tags/{}".format(tag), json={"name": "mine"}).json()
    assert merged["merged"] is True and _tags(client, access.PARTNER)["mine"][1] == 2


# ── Rule previews without Face ID ────────────────────────────────────────────

@pytest.fixture
def locked(conn, home):
    db.set_setting(conn, "face_id", "on")
    _gift(conn, "Tunewave")
    conn.execute("UPDATE transactions SET category = 'shopping', category_source = 'claude' WHERE id = 'gift'")
    conn.execute("INSERT INTO unlocks (token_hash, expires_at) VALUES (?, '2099-01-01T00:00:00Z')", (passkeys._hash("tok"),))
    conn.commit()
    return {passkeys.HEADER: "tok"}


def test_a_shop_rule_preview_from_a_private_purchase_takes_face_id(client, conn, home, locked):
    body = {"transaction_id": "gift", "category": "gifts"}
    shut = client.post("/api/money/rules/preview", json=body)
    assert shut.status_code == 423 and "unewave" not in shut.text
    assert client.post("/api/money/rules/preview", json=body, headers=locked).json()["would_change"] == 4
    ordinary = {"transaction_id": home["Tunewave"][0], "category": "gifts"}
    assert client.post("/api/money/rules/preview", json=ordinary).status_code == 200


def test_words_you_type_do_not_find_a_private_purchase_until_face_id(client, conn, home, locked):
    body = {"pattern": "tunewave", "category": "gifts"}
    shut = client.post("/api/money/name-rules/preview", json=body).json()
    assert (shut["matches"], shut["would_change"], len(shut["items"])) == (3, 3, 3)
    seen = client.post("/api/money/name-rules/preview", json=body, headers=locked).json()
    assert (seen["matches"], seen["would_change"], len(seen["items"])) == (4, 4, 4)
    assert client.post("/api/money/name-rules", json=body).json()["changed"] == 3
    # Sorted with the rest all the same.
    assert conn.execute("SELECT category FROM transactions WHERE id = 'gift'").fetchone()[0] == "gifts"


def test_removing_the_last_passkey_closes_what_it_had_opened(client, conn, locked):
    assert client.get("/api/money/transactions/gift/unlocked", headers=locked).status_code == 200
    for n in ("one", "two"):
        conn.execute("INSERT INTO passkeys (id, name, rp_id, public_key, created_at) VALUES (?, ?, 'x', X'00', '2026-12-01')", (n, n))
    passkeys.remove(conn, "one", "tok")
    assert client.get("/api/money/transactions/gift/unlocked", headers=locked).status_code == 200
    passkeys.remove(conn, "two", "tok")
    conn.commit()
    assert client.get("/api/money/transactions/gift/unlocked", headers=locked).status_code == 423


# ── A shop Plaid corrects to one kept private ────────────────────────────────

def _correct(conn, tx_id, **more):
    login = conn.execute("SELECT * FROM logins WHERE id = (SELECT login_id FROM accounts WHERE id = 'his')").fetchone()
    fixed = plaid_tx("his", more.pop("amount", 240.0), "2026-12-10", merchant="Catbird", tx_id=tx_id, **more)
    client, _ = _sync_client([{"added": [], "modified": [fixed], "removed": [], "accounts": [], "next_cursor": "c",
                               "has_more": False}])
    assert sync.sync_transactions(conn, login, client, claude=False)["ok"]
    return conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()


@pytest.fixture
def kept(conn, home):
    conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES ('e:ent-catbird', 'A present')")
    insert(conn, plaid_tx("his", 240.0, "2026-12-10", merchant="SQ *CB 0423", tx_id="t"))
    sorting.sort_new(conn, ["t"], claude=False)
    assert conn.execute("SELECT private FROM transactions WHERE id = 't'").fetchone()[0] == 0
    return "t"


@pytest.mark.parametrize("source", ["claude", "memory", "rule", "you"])
def test_a_purchase_corrected_to_a_private_shop_is_hidden_whatever_sorted_it(client, conn, kept, source):
    conn.execute("UPDATE transactions SET category = 'shopping', category_source = ? WHERE id = 't'", (source,))
    row = _correct(conn, "t")
    assert (row["private"], row["private_source"], row["private_label"]) == (1, "shop", "A present")
    assert (row["category"], row["category_source"]) == ("shopping", source)          # his choice of category stays
    token = access.set_viewer(access.PARTNER)
    try:
        assert "atbird" not in client.get("/api/money/activity").text
    finally:
        access.reset_viewer(token)


def test_its_refund_is_hidden_with_it(conn, kept):
    insert(conn, plaid_tx("his", -240.0, "2026-12-12", merchant="SQ *CB 0423", tx_id="back"))
    conn.execute("UPDATE transactions SET category_source = 'you', category = 'shopping' WHERE id = 't'")
    conn.execute("UPDATE transactions SET refund_of = 't', kind = 'refund' WHERE id = 'back'")
    _correct(conn, "t")
    assert conn.execute("SELECT private FROM transactions WHERE id = 'back'").fetchone()[0] == 1


@pytest.mark.parametrize("source", ["you", "plaid"])
def test_one_he_chose_to_show_again_stays_shown(conn, kept, source):
    privacy.make_private(conn, "t")
    privacy.make_public(conn, "t")
    conn.execute("UPDATE transactions SET category = 'shopping', category_source = ? WHERE id = 't'", (source,))
    assert _correct(conn, "t")["private"] == 0


def test_a_correction_never_uses_up_a_heads_up(conn, kept):
    """A heads-up is for a purchase still to come, not one here already."""
    conn.execute("DELETE FROM private_shops")
    conn.execute("INSERT INTO heads_up (amount, label, opens, closes) VALUES (240, 'Ring', '2026-12-01', '2026-12-31')")
    conn.execute("UPDATE transactions SET category_source = 'you', category = 'shopping' WHERE id = 't'")
    assert _correct(conn, "t")["private"] == 0


def test_a_show_again_date_does_not_name_a_shop_kept_private(conn, kept):
    for tx, shop in (("t", "e:ent-catbird"), ("gift", None)):
        if tx == "gift":
            _gift(conn, "Tunewave")
        conn.execute("UPDATE transactions SET private = 1, private_source = 'you', private_until = '2026-12-15', "
                     "merchant_key = COALESCE(?, merchant_key) WHERE id = ?", (shop, tx))
    assert privacy.reveal_due(conn, TODAY) == 1
    state = dict(conn.execute("SELECT id, private FROM transactions WHERE id IN ('t', 'gift')").fetchall())
    assert state == {"t": 1, "gift": 0}
    conn.execute("DELETE FROM private_shops")
    assert privacy.reveal_due(conn, TODAY) == 1                     # shown once the shop is not kept private


def test_a_charge_shown_again_while_pending_stays_shown_when_it_posts(conn, kept):
    insert(conn, plaid_tx("his", 80.0, "2026-12-11", merchant="Catbird", tx_id="pend", pending=True))
    sorting.sort_new(conn, ["pend"], claude=False)
    privacy.make_public(conn, "pend")
    insert(conn, plaid_tx("his", 80.0, "2026-12-12", merchant="Catbird", tx_id="post", pending_id="pend"))
    sorting.sort_new(conn, ["post"], claude=False)
    assert conn.execute("SELECT private FROM transactions WHERE id = 'post'").fetchone()[0] == 0


def test_the_migration_marks_only_what_something_says_was_shown(conn, home):
    """Rows from before the column: one with its label, one a heads-up hid; an ordinary one is left."""
    plain, label, headsup = home["Tunewave"]
    conn.execute("UPDATE transactions SET private_label = 'A present' WHERE id = ?", (label,))
    conn.execute("INSERT INTO heads_up (amount, label, opens, closes, transaction_id) "
                 "VALUES (12, '', '2026-11-01', '2026-11-30', ?)", (headsup,))
    path = os.path.join(os.path.dirname(db.__file__), "migrations", "046_shown_again.sql")
    with open(path, encoding="utf-8") as f:
        conn.execute(f.read().split("(0, 1));", 1)[1])
    marks = dict(conn.execute("SELECT id, shown_again FROM transactions").fetchall())
    assert (marks[plain], marks[label], marks[headsup]) == (0, 1, 1)
