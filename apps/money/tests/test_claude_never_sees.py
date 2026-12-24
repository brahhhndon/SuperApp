"""What Claude is sent, end to end, never carries what Money keeps from it (leak sweep, 2026-12-07).

Every word below that starts `zq` is a marker planted where Claude must not read it: a private
purchase (its shop, the bank's words, its label and note), a shop on the private list, a name typed
over a shop or a purchase, a hidden account, a joint account with "Let Claude see joint accounts"
off, the other person's accounts, account names and masks, a note, a tag and a split line's note.

Ask Money runs through its real job (`agent.ask`), with a stand-in for the model that calls every tool
with every shop word, from every screen a question can be asked from; the subscription audit and
auto-sorting run with stand-ins that keep their prompts. Everything a stand-in was handed is searched
for the markers. For the partner, what her screen gets back (the answer, its links, "What was sent")
is searched too.
"""

from __future__ import annotations

import json
from datetime import date

import pytest

from apps.money import agent, names, privacy, recurring, sorting, store
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx
from core import access

TODAY = date(2026, 11, 20)
MONTHS = ("2026-08-14", "2026-09-14", "2026-10-14")

# Planted where neither person's Claude may read them.
NEVER = {"zqprivshop", "zqprivbank", "zqprivlabel", "zqprivnote", "zqkeptshop", "zqtypedshop", "zqtypedown",
         "zqhiddenshop", "zqacctname", "zqinstitution", "7391", "zqnote", "zqpnote", "zqtag",
         "zqsplitnote", "zqtypedjoint"}
JOINT = {"zqjointshop", "zqjointren"}               # on the joint account, sent only with the setting on
HIS = {"zqhisshop", "zqrenbank", "zqownbank"}      # the bank's words on his own card
HERS = {"zqhershop"}                                # on her own connection


@pytest.fixture
def world(conn):
    bank = add_login(conn, "Zqinstitution")
    card = add_account(conn, bank, "card", "credit", "credit card", current=900, name="Zqacctname",
                       credit_limit=5000, mask="7391")
    hidden = add_account(conn, bank, "hid", "credit", "credit card", current=50, name="Old card", hidden=1)
    joint_login = add_login(conn, "Shared Union")
    joint = add_account(conn, joint_login, "joint", "depository", "checking", current=5000, joint=1, owner="both")
    her_login = add_login(conn, "Her Bank")
    conn.execute("UPDATE logins SET owner = 'partner' WHERE id = ?", (her_login,))
    hers = add_account(conn, her_login, "hers", "credit", "credit card", current=300, owner="partner")
    conn.execute("INSERT INTO private_shops (merchant_key, label, created_at) VALUES (?, 'kept', '2026-10-01')",
                 (store.merchant_key({"merchant_entity_id": "ent-zqkeptshop", "merchant_name": "Zqkeptshop",
                                      "name": "ZQKEPTSHOP"}),))
    shop = dict(primary="GENERAL_MERCHANDISE", detailed="GENERAL_MERCHANDISE_OTHER_GENERAL_MERCHANDISE")
    txs = [plaid_tx(card, 40.0, d, merchant="Zqrenbank", **shop) for d in MONTHS]
    txs += [plaid_tx(card, 55.0, d, merchant="Zqprivshop", name="ZQPRIVBANK", **shop) for d in MONTHS]
    txs += [plaid_tx(card, 30.0, d, merchant="Zqkeptshop", **shop) for d in MONTHS]
    txs += [plaid_tx(card, 25.0, "2026-10-20", merchant="Zqownbank", **shop),
            plaid_tx(card, 18.0, "2026-10-21", merchant="Zqhisshop", **shop),
            plaid_tx(hidden, 12.0, "2026-10-22", merchant="Zqhiddenshop", **shop),
            plaid_tx(joint, 75.0, "2026-10-23", merchant="Zqjointshop", **shop),
            plaid_tx(joint, 65.0, "2026-10-25", merchant="Zqjointren", **shop),
            plaid_tx(hers, 44.0, "2026-10-24", merchant="Zqhershop", **shop)]
    ids = insert(conn, *txs)
    sorting.sort_new(conn, ids, claude=False)
    rows = {r["id"]: r for r in conn.execute("SELECT id, merchant_name FROM transactions")}
    by = lambda m: [i for i in ids if rows[i]["merchant_name"] == m]   # noqa: E731
    for i in by("Zqprivshop"):
        privacy.make_private(conn, i, "zqprivlabel")
        conn.execute("UPDATE transactions SET note = 'zqprivnote' WHERE id = ?", (i,))
    names.rename(conn, by("Zqrenbank")[0], "Zqtypedshop", "shop")
    names.rename(conn, by("Zqownbank")[0], "Zqtypedown", "this")
    # A shop on the joint account he renamed: its bank's words are what the new name hides from her.
    names.rename(conn, by("Zqjointren")[0], "Zqtypedjoint", "shop")
    his = by("Zqhisshop")[0]
    conn.execute("UPDATE transactions SET note = 'zqnote', partner_note = 'zqpnote' WHERE id = ?", (his,))
    tag = conn.execute("INSERT INTO tags (name, created_at) VALUES ('zqtag', '2026-10-01')").lastrowid
    conn.execute("INSERT INTO transaction_tags (transaction_id, tag_id) VALUES (?, ?)", (his, tag))
    conn.executemany("INSERT INTO splits (transaction_id, line, amount, category, note, shared) "
                     "VALUES (?, ?, ?, NULL, 'zqsplitnote', 0)", [(his, 1, 10.0), (his, 2, 8.0)])
    recurring.detect(conn, TODAY)
    conn.commit()
    keys = {m: rows[by(m)[0]] and conn.execute("SELECT merchant_key FROM transactions WHERE id = ?",
                                                (by(m)[0],)).fetchone()[0]
            for m in ("Zqrenbank", "Zqprivshop", "Zqkeptshop", "Zqownbank", "Zqhisshop", "Zqhiddenshop",
                      "Zqjointshop", "Zqjointren", "Zqhershop")}
    return {"keys": keys, "ids": ids}


def found(text, words):
    low = text.lower()
    return sorted(w for w in words if w in low)


WORDS = sorted(NEVER | HIS | HERS) + ["zq", "Zqtyped", "renamed", "private", ""]
WIDE = {"start": "2026-01-01", "end": "2026-12-31"}


def script():
    """Every tool, then every shop word through each tool that takes one."""
    calls = [(name, dict(WIDE) if name in ("spending_by_category", "top_shops") else {})
             for name in agent.TOOLS if name not in ("propose_category", "propose_rule")]
    calls.append(("cash_flow", {"months": 12}))
    for w in WORDS:
        calls.append(("find_purchases", dict(WIDE, shop=w, category="", least=None, most=None, order="newest",
                                             limit=50, only_spending=False)))
        calls.append(("propose_category", dict(WIDE, category="shopping", shop=w, from_category="", reason="x")))
        calls.append(("propose_rule", {"shop": w, "category": "shopping", "reason": "x"}))
    calls.append(("find_purchases", dict(WIDE, shop="", category="", least=None, most=None, order="largest",
                                         limit=50, only_spending=False)))
    calls.append(("top_shops", dict(WIDE, category="", limit=50)))
    return calls


def fake_model(seen):
    def call(system, asked, specs, run_tool, finish, config, **more):
        seen.append(system)
        seen.append(asked)
        seen.append(json.dumps(specs))
        seen.append(json.dumps(more.get("history") or []))
        for name, args in script():
            try:
                seen.append(json.dumps(run_tool(name, args), default=str))
            except ValueError as exc:
                seen.append(str(exc))
        return {"summary": "Done.", "figures": [], "rows": [], "chart": None}
    return call


def ask_everything(keys):
    """Ask once plainly and once from each shop's screen; returns (what Claude got, what the screen got)."""
    seen, shown = [], []
    contexts = [None] + [{"shop_key": k, "category": "shopping", "month": "2026-10"} for k in keys.values()]
    for context in contexts:
        job = agent.ask("Where did my money go?", TODAY, call=fake_model(seen), background=False, context=context)
        assert job["status"] == "done", job["error"]
        # Not the job's random id: its hex held the planted card number once (CI, 2026-12-23).
        shown.append(json.dumps({k: v for k, v in job.items() if k != "id"}, default=str))
    return "\n".join(seen), "\n".join(shown)


@pytest.mark.parametrize("joint", ["off", "on"])
def test_ask_money_for_him(conn, world, joint):
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('claude_joint', ?)", (joint,))
    conn.commit()
    sent, _ = ask_everything(world["keys"])
    never = NEVER | HERS | (set() if joint == "on" else JOINT)
    assert found(sent, never) == []
    # The instrument works: what he may be told about does arrive.
    assert found(sent, HIS | (JOINT if joint == "on" else set())) == sorted(HIS | (JOINT if joint == "on" else set()))


@pytest.mark.parametrize("joint", ["off", "on"])
def test_ask_money_for_her(conn, world, joint):
    """Hers, and the joint account's with the setting on: never his, and never the bank's words for a
    joint shop he renamed."""
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('claude_joint', ?)", (joint,))
    conn.commit()
    token = access.set_viewer(access.PARTNER)
    try:
        sent, shown = ask_everything({k: privacy.key_for_her(conn, v) for k, v in world["keys"].items()})
    finally:
        access.reset_viewer(token)
    never = NEVER | HIS | {"zqjointren"} | (set() if joint == "on" else {"zqjointshop"})
    assert found(sent, never) == []
    assert found(shown, never) == []
    may = HERS | ({"zqjointshop"} if joint == "on" else set())
    assert found(sent, may) == sorted(may)


def test_the_subscription_audit(conn, world):
    prompts = []

    def call(system, prompt, schema, config):
        prompts.append(system + prompt)
        return {"findings": []}
    agent.audit(conn, TODAY, call=call)
    sent = "\n".join(prompts)
    assert found(sent, NEVER | HERS | JOINT) == []
    assert "zqrenbank" in sent.lower()


def test_auto_sorting(conn, world):
    """New purchases of every kind, sorted with Claude: its prompt names only purchases it may see."""
    conn.execute("UPDATE transactions SET category = NULL, category_source = 'none', guess = 0, pfc_confidence = 'LOW'")
    conn.execute("DELETE FROM ai_answers")
    conn.execute("DELETE FROM choices")
    conn.commit()
    prompts = []

    def call(prompt):
        prompts.append(prompt)
        return "test", []
    sorting.sort_new(conn, world["ids"], call=call)
    sent = "\n".join(prompts)
    assert found(sent, NEVER | JOINT) == []
    assert found(sent, {"zqhisshop"}) == ["zqhisshop"]
