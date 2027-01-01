#!/usr/bin/env python3
"""The demo copy's data: fictional, seeded through the real server, recorded.

    .venv/bin/python scripts/demo-seed.py          # writes web/demo/api.json

Phase 1.7's demo seed (docs/phases/phase-1-foundation.md). Screenshots,
Lighthouse and the portfolio's demo copy need the app in real states rather
than "No trip connected" and empty calendars, without a single byte of
the owner's data. So this:

  1. points every section's database at a fresh temporary directory, in an
     environment built from scratch (no `.env`, no inherited variables, no
     Notion token that works);
  2. blocks the network outright, so nothing can reach Notion, Google or a
     scraper even by accident;
  3. creates fictional records through the server's own API (and, for the
     trip, writes fictional rows in the shape a Notion sync stores), so every
     record passes the same validation real ones do;
  4. asks the server for what each screen reads when it opens, and writes the
     answers to web/demo/api.json, which `SUPERAPP_SEED=demo` serves in place
     of the real API (web/demo/plugin.js).

Recording through the real server is the point: the shapes are the server's
own, and re-running this after an API change re-records them. Dates are set
relative to the day it runs; that day is saved as `today` in the file, and
Playwright freezes the browser's clock to it.

NYC Today's search is the one response written here by hand: the server
builds it by scraping event sites live, which the blocked network forbids.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "web", "demo", "api.json")


def clean_environment(tmp: str) -> None:
    """Only what the demo needs. Everything else is removed, not inherited."""
    keep = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
    os.environ.clear()
    os.environ.update(keep)
    os.environ.update({
        "DINING_DB_PATH": os.path.join(tmp, "dining.db"),
        "KITCHEN_DB_PATH": os.path.join(tmp, "kitchen.db"),
        "CAREER_DB_PATH": os.path.join(tmp, "career.db"),
        "CAREER_IMPORT_PATH": os.path.join(tmp, "career-import.json"),
        "TRIP_DB_PATH": os.path.join(tmp, "trip.db"),
        "MONEY_DB_PATH": os.path.join(tmp, "money.db"),
        "MONEY_SYNC_ENABLED": "false",
        # A fixed, fictional key: the demo's bank logins are invented too, and
        # the token it seals opens nothing.
        "MONEY_TOKEN_KEY": "ZGVtby1kZW1vLWRlbW8tZGVtby1kZW1vLWRlbW8tZGU=",
        "SCHEDULES_DB_PATH": os.path.join(tmp, "schedules.db"),
        "PUSH_DB_PATH": os.path.join(tmp, "push.db"),
        "MIRROR_DB_PATH": os.path.join(tmp, "mirror.db"),
        "SAVED_DB": os.path.join(tmp, "saved_events.db"),
        "HEALTH_DB": os.path.join(tmp, "source_health.db"),
        "DIGEST_DIR": os.path.join(tmp, "digests"),
        "BACKUP_DIR": os.path.join(tmp, "backups"),
        "TOKEN_PATH": os.path.join(tmp, "no-google-token.json"),
        "BACKUP_ENABLED": "false",
        "SEED_ON_STARTUP": "false",
        "TRIP_DIGEST_ENABLED": "false",
        "TRIP_PUSH_ALERTS_ENABLED": "false",
        "TRIP_WATCH_ENABLED": "false", "TRIP_FLIGHTS_ENABLED": "false",
        "TRIP_TIMEZONE": "America/Mexico_City",
        # The deployment's zone, whatever this machine's is: on a UTC machine
        # Today's brief was recorded as 23:30, with the evening already over.
        "TZ": "America/New_York",
    })
    time.tzset()


def pretend_trip_is_connected() -> None:
    """The trip shows a plan only when it believes Notion is connected.

    Set after every write, not with the rest: a Notion token in the
    environment also turns on each section's write-through to Notion, and
    while the network block would stop those calls, the seed should not make
    them. These are placeholders, never valid credentials.
    """
    os.environ.update({
        "NOTION_TOKEN": "demo-placeholder",
        "TRIP_NOTION_ITINERARY": "00000000000000000000000000000001",
        "TRIP_NOTION_PLACES": "00000000000000000000000000000002",
    })


def block_network() -> None:
    import httpx

    def refuse(self, request):
        raise RuntimeError("the demo seed may not reach the network: {}".format(request.url))

    async def refuse_async(self, request):
        raise RuntimeError("the demo seed may not reach the network: {}".format(request.url))

    httpx.HTTPTransport.handle_request = refuse
    httpx.AsyncHTTPTransport.handle_async_request = refuse_async
    try:
        import requests.adapters

        def refuse_requests(self, request, *args, **kwargs):
            raise RuntimeError("the demo seed may not reach the network: {}".format(request.url))

        requests.adapters.HTTPAdapter.send = refuse_requests
    except ImportError:
        pass


def ok(response, what):
    if response.status_code >= 400:
        raise SystemExit("{}: {} {}".format(what, response.status_code, response.text[:300]))
    return response.json() if response.content else None


# ── Fictional data ───────────────────────────────────────────────────────────
# Public places, invented plans. Nothing here describes a real person.

RESTAURANTS = [
    dict(name="Via Carota", neighborhood="West Village", borough="Manhattan", cuisine="Italian",
         price_tier="$$$", difficulty="very_hard", platform="resy", drop_type="rolling", days_out=30,
         drop_hour=10, speed_tier=0, booking_url="https://resy.com/cities/ny/via-carota",
         tip="Walk-ins at 5 PM sharp; the bar seats fill first.", starred=True),
    dict(name="Lilia", neighborhood="Williamsburg", borough="Brooklyn", cuisine="Italian",
         price_tier="$$$", difficulty="very_hard", platform="resy", drop_type="rolling", days_out=28,
         drop_hour=10, speed_tier=0, booking_url="https://resy.com/cities/ny/lilia", starred=True),
    dict(name="Don Angie", neighborhood="West Village", borough="Manhattan", cuisine="Italian",
         price_tier="$$$", difficulty="hard", platform="resy", drop_type="rolling", days_out=7,
         drop_hour=9, speed_tier=1, booking_url="https://resy.com/cities/ny/don-angie"),
    dict(name="Atomix", neighborhood="NoMad", borough="Manhattan", cuisine="Korean",
         price_tier="$$$$", michelin="2 stars", difficulty="very_hard", platform="tock",
         drop_type="monthly_1", drop_hour=14, speed_tier=0,
         booking_url="https://www.exploretock.com/atomix", starred=True),
    dict(name="Le Bernardin", neighborhood="Midtown", borough="Manhattan", cuisine="French",
         price_tier="$$$$", michelin="3 stars", difficulty="medium", platform="opentable",
         drop_type="rolling", days_out=30, drop_hour=0, speed_tier=2,
         booking_url="https://www.opentable.com/r/le-bernardin-new-york"),
    dict(name="Tatiana", neighborhood="Upper West Side", borough="Manhattan", cuisine="Afro-Caribbean",
         price_tier="$$$", difficulty="very_hard", platform="resy", drop_type="rolling", days_out=28,
         drop_hour=12, speed_tier=0, booking_url="https://resy.com/cities/ny/tatiana"),
    dict(name="Rolo's", neighborhood="Ridgewood", borough="Queens", cuisine="American",
         price_tier="$$", difficulty="medium", platform="resy", drop_type="rolling", days_out=14,
         drop_hour=9, speed_tier=2, booking_url="https://resy.com/cities/ny/rolos"),
    dict(name="Cote", neighborhood="Flatiron", borough="Manhattan", cuisine="Korean steakhouse",
         price_tier="$$$$", michelin="1 star", difficulty="hard", platform="resy", drop_type="rolling",
         days_out=30, drop_hour=0, speed_tier=1, booking_url="https://resy.com/cities/ny/cote-nyc"),
    dict(name="Kiki's", neighborhood="Lower East Side", borough="Manhattan", cuisine="Greek",
         price_tier="$$", difficulty="easy", platform="none" if False else None, drop_type="none",
         tip="No reservations. Go before 6."),
    dict(name="Thai Diner", neighborhood="Nolita", borough="Manhattan", cuisine="Thai",
         price_tier="$$", difficulty="medium", platform="resy", drop_type="rolling", days_out=14,
         drop_hour=10, speed_tier=2, booking_url="https://resy.com/cities/ny/thai-diner"),
]

RECIPES = [
    dict(title="Miso-honey salmon with soba", cat="Dinner", status="In rotation", cuisine="Asian",
         protein="Salmon", prepTime=10, cookTime=15, passiveTime=0, servings=2, difficulty="Easy",
         rating=5, fav=True, notes="Broil the last two minutes for the glaze.",
         ingredients="2 salmon fillets\n2 tbsp white miso\n1 tbsp honey\n1 tbsp rice vinegar\n6 oz soba\n2 scallions",
         instructions="1. Whisk miso, honey and vinegar.\n2. Coat salmon; bake at 425°F for 12 minutes.\n3. Boil soba, rinse cold.\n4. Broil salmon 2 minutes; serve over soba with scallions.",
         equipment=["Sheet pan"], tools=["Oven"],
         steps=[{"t": 10, "l": "Glaze on, oven to 425°F", "h": "hands-on"},
                {"t": 12, "l": "Salmon bakes", "h": "passive"},
                {"t": 5, "l": "Soba boils and rinses", "h": "hands-on"},
                {"t": 2, "l": "Broil to glaze", "h": "quick"}]),
    dict(title="Slow cooker white bean and rosemary soup", cat="Dinner", status="Want to try",
         cuisine="Italian", protein="Vegetarian", prepTime=15, cookTime=360, passiveTime=345, servings=6,
         difficulty="Easy", rating=0, fav=False, notes="",
         ingredients="2 cans white beans\n1 onion\n2 carrots\n3 cloves garlic\n1 parmesan rind\n4 cups broth\n2 sprigs rosemary",
         instructions="1. Everything into the slow cooker.\n2. Low for 6 hours.\n3. Pull the rind and rosemary; mash some beans for body.",
         equipment=["Slow cooker"], tools=["Slow cooker"],
         steps=[{"t": 15, "l": "Everything in", "h": "hands-on"},
                {"t": 345, "l": "Low 6 hours", "h": "passive"},
                {"t": 5, "l": "Mash some beans, season", "h": "quick"}]),
    dict(title="Sheet-pan chicken shawarma", cat="Dinner", status="In rotation",
         cuisine="Middle Eastern", protein="Chicken", prepTime=15, cookTime=30, passiveTime=0, servings=4,
         difficulty="Easy", rating=4, fav=True, notes="Marinate overnight if there's time.",
         ingredients="2 lb chicken thighs\n1 red onion\n2 tsp cumin\n2 tsp paprika\n1 tsp turmeric\n4 pitas\nGreek yogurt",
         instructions="1. Toss chicken and onion with spices and oil.\n2. Roast at 450°F for 30 minutes.\n3. Slice; serve in pitas with yogurt.",
         equipment=["Sheet pan"], tools=["Oven"],
         steps=[{"t": 15, "l": "Spice and toss", "h": "hands-on"},
                {"t": 30, "l": "Roast", "h": "passive"},
                {"t": 5, "l": "Slice and build", "h": "quick"}]),
    dict(title="Brown butter chocolate chip cookies", cat="Dessert", status="In rotation",
         cuisine="American", protein="n/a", prepTime=20, cookTime=12, passiveTime=60, servings=24,
         difficulty="Medium", rating=5, fav=True, notes="Rest the dough an hour; it matters.",
         ingredients="1 cup butter, browned\n1 cup brown sugar\n1/2 cup sugar\n2 eggs\n2 1/4 cups flour\n1 tsp baking soda\n2 cups chocolate",
         instructions="1. Brown the butter; cool.\n2. Mix sugars, eggs, butter.\n3. Fold in flour, soda, chocolate.\n4. Rest 1 hour; bake at 375°F for 11 minutes.",
         equipment=["Stand mixer"], tools=["Oven", "Sheet pan"],
         steps=[{"t": 10, "l": "Brown the butter", "h": "hands-on"},
                {"t": 10, "l": "Mix the dough", "h": "hands-on"},
                {"t": 60, "l": "Rest", "h": "passive"},
                {"t": 12, "l": "Bake", "h": "passive"}]),
    dict(title="Weeknight dal", cat="Meal prep", status="Want to try", cuisine="Indian",
         protein="Vegetarian", prepTime=10, cookTime=35, passiveTime=20, servings=4, difficulty="Easy",
         rating=0, fav=False, notes="",
         ingredients="1 cup red lentils\n1 onion\n1 tbsp ginger\n2 tsp cumin seeds\n1 can coconut milk\nSpinach",
         instructions="1. Bloom cumin; soften onion and ginger.\n2. Add lentils and water; simmer 20 minutes.\n3. Stir in coconut milk and spinach.",
         equipment=["Dutch oven"], tools=["Stovetop"],
         steps=[{"t": 10, "l": "Aromatics", "h": "hands-on"},
                {"t": 20, "l": "Lentils simmer", "h": "passive"},
                {"t": 5, "l": "Coconut milk, spinach", "h": "quick"}]),
    dict(title="Shrimp tacos with charred corn", cat="Dinner", status="Want to try",
         cuisine="Mexican / Southwestern", protein="Shrimp", prepTime=15, cookTime=10, passiveTime=0,
         servings=3, difficulty="Easy", rating=0, fav=False, notes="",
         ingredients="1 lb shrimp\n2 ears corn\n1 lime\nCorn tortillas\nCotija\nCilantro",
         instructions="1. Char the corn; cut off the cob.\n2. Sear shrimp 2 minutes a side.\n3. Build tacos with corn, cotija, lime.",
         equipment=["Cast iron skillet"], tools=["Stovetop"],
         steps=[{"t": 8, "l": "Char the corn", "h": "hands-on"},
                {"t": 5, "l": "Sear the shrimp", "h": "hands-on"},
                {"t": 5, "l": "Build", "h": "quick"}]),
]


def seed_dining(c, today):
    ids = []
    for r in RESTAURANTS:
        body = {k: v for k, v in r.items() if v is not None}
        ids.append(ok(c.post("/api/dining/restaurants", json=body), "restaurant " + r["name"])["id"])
    nights = [
        (today + timedelta(days=2), ids[2], "confirmed", "19:30"),
        (today + timedelta(days=9), ids[4], "planned", None),
        (today + timedelta(days=16), None, "planned", None),
    ]
    for when, rid, status, at in nights:
        body = {"date": when.isoformat(), "status": status}
        if rid:
            body["restaurant_id"] = rid
        else:
            body["custom_name"] = "Anniversary: somewhere new"
        night = ok(c.post("/api/dining/planned-nights", json=body), "planned night")
        if at:
            ok(c.patch("/api/dining/planned-nights/{}".format(night["id"]),
                       json={"reservation_time": at}), "reservation time")
    for offset, kind, label in ((4, "busy", "Work dinner"), (5, "busy", "Work dinner"),
                                (11, "maybe", "Friends in town?")):
        ok(c.post("/api/dining/calendar/blocks",
                  json={"date": (today + timedelta(days=offset)).isoformat(),
                        "block_type": kind, "label": label}), "block")


def seed_kitchen(c, today):
    ids = []
    for r in RECIPES:
        ids.append(ok(c.post("/api/kitchen/recipes", json=r), "recipe " + r["title"])["id"])
    ok(c.put("/api/kitchen/pantry", json={
        "veg": ["Spinach", "Scallions", "Red onion"],
        "protein": ["Chicken thighs", "Salmon"],
        "pantry": ["White miso", "Honey", "Soba", "Red lentils", "Coconut milk", "Cumin", "Rice vinegar"],
    }), "pantry")
    for offset, rid, title in ((0, ids[0], None), (1, ids[2], None), (3, None, "Leftovers")):
        body = {"date": (today + timedelta(days=offset)).isoformat()}
        if rid:
            body["recipeId"] = rid
        else:
            body["title"] = title
        ok(c.post("/api/kitchen/planned", json=body), "planned meal")


def seed_career(c):
    ok(c.put("/api/career/profile", json={
        "full_name": "Alex Rivera", "email": "alex@example.com", "location": "Brooklyn, NY",
        "linkedin": "linkedin.com/in/example"}), "profile")
    roles = [
        dict(company="Northwind Software", title="Principal Solutions Architect", location="New York, NY",
             started_on="2022-03", notes="Platform team; enterprise accounts.", team_direct=4,
             technologies="ServiceNow, Salesforce, Python", scope="Six enterprise accounts"),
        dict(company="Contoso Analytics", title="Senior Solutions Engineer", location="Remote",
             started_on="2018-06", ended_on="2022-02", technologies="Salesforce, SQL"),
        dict(company="Fabrikam", title="Implementation Consultant", location="Boston, MA",
             started_on="2014-09", ended_on="2018-05"),
    ]
    achievements = [
        ["Cut onboarding for new enterprise customers from 9 weeks to 4 by rebuilding the integration playbook.",
         "Led a 12-person cross-team migration to a single CMDB, retiring three legacy tools.",
         "Won the company's internal demo competition with a live incident-response build."],
        ["Grew the solutions team from 3 to 11 and wrote the hiring loop it still uses.",
         "Built the reference architecture used in 40+ deals."],
        ["Delivered 25 implementations on schedule."],
    ]
    for i, role in enumerate(roles):
        rid = ok(c.post("/api/career/roles", json=dict(role, sort=i)), "role")["id"]
        for j, body in enumerate(achievements[i]):
            ok(c.post("/api/career/roles/{}/achievements".format(rid),
                      json={"body": body, "confidence": "documented", "sort": j}), "achievement")
    for i, (title, venue, when) in enumerate((
            ("Automating the boring parts of ITSM", "Knowledge", "2025-05"),
            ("Demo: incident response in ten minutes", "World Tour New York", "2024-09"))):
        ok(c.post("/api/career/talks", json={"title": title, "venue": venue, "kind": "talk",
                                             "happened_on": when, "sort": i}), "talk")


def seed_city(c, today):
    for offset, title, venue, time_, cat in (
            (0, "Jazz on the Roof", "Public Records", "8:00 PM", "Music"),
            (3, "Night Market", "Brooklyn Navy Yard", "6:00 PM", "Market")):
        ok(c.post("/api/city/saved", json={
            "title": title, "venue": venue, "date": (today + timedelta(days=offset)).isoformat(),
            "time": time_, "category": cat, "source": "Demo", "price": "$15",
            "neighborhood": "Brooklyn"}), "saved event")


def seed_money(today):
    """Invented accounts and four months of purchases, stored through Money's own
    code (apps/money/store.py, sorting.py, recurring.py) so every shape is the
    server's. No bank is reached: Plaid is never configured in the demo."""
    import itertools
    import random

    from apps.money import db as money_db
    from apps.money import recurring, sorting, store, vault

    money_db.boot()
    conn = money_db.connect()
    rnd = random.Random(7)
    ids = itertools.count(1)

    def login(name, kind="bank"):
        item = "demo-item-{}".format(next(ids))
        return conn.execute("INSERT INTO logins (item_id, institution_name, kind, token, synced_at) "
                            "VALUES (?,?,?,?,?)", (item, name, kind, vault.seal("demo", item),
                                                  "{}T13:00:00Z".format(today.isoformat()))).lastrowid

    def account(lid, aid, type_, subtype, name, mask, current, available=None, limit=None):
        store.upsert_accounts(conn, lid, [{"account_id": aid, "name": name, "mask": mask, "type": type_,
                                           "subtype": subtype, "balances": {"current": current,
                                           "available": available, "limit": limit}}])

    bank = login("Fabrikam Credit Union")
    card = login("Contoso Card")
    brokerage = login("Northwind Investing", "investments")
    account(bank, "chk", "depository", "checking", "Everyday checking", "4821", 6200.0, 6120.0)
    account(bank, "sav", "depository", "savings", "Savings", "4822", 6360.0)
    account(card, "card", "credit", "credit card", "Contoso Card", "1004", 1642.08, limit=12000.0)
    account(brokerage, "inv", "investment", "brokerage", "Brokerage", "7710", 23900.18)
    # Whose each is (migration 011): savings is joint and the brokerage is
    # The partner's, so Net worth's rows and its split by owner have something to
    # say. Neither is checking, so Safe to spend and the forecast don't move.
    conn.execute("UPDATE accounts SET owner = 'both' WHERE id = 'sav'")
    conn.execute("UPDATE accounts SET owner = 'partner' WHERE id = 'inv'")

    def tx(acct, amount, day, merchant, primary, detailed, confidence="VERY_HIGH", name=None):
        return {"transaction_id": "demo-tx-{}".format(next(ids)), "account_id": acct, "amount": round(amount, 2),
                "iso_currency_code": "USD", "date": day.isoformat(), "authorized_date": day.isoformat(),
                "name": name or (merchant or "").upper(), "merchant_name": merchant,
                "merchant_entity_id": "demo-" + (merchant or name or "x").lower().replace(" ", "-"),
                "personal_finance_category": {"primary": primary, "detailed": detailed,
                                              "confidence_level": confidence},
                "pending": False}

    rows = []
    start = today - timedelta(days=120)
    shops = [("Greenleaf Market", "FOOD_AND_DRINK", "FOOD_AND_DRINK_GROCERIES", 40, 110, 5),
             ("Corner Bistro", "FOOD_AND_DRINK", "FOOD_AND_DRINK_RESTAURANT", 38, 140, 7),
             ("Bean There", "FOOD_AND_DRINK", "FOOD_AND_DRINK_COFFEE", 4, 9, 3),
             ("Metro Transit", "TRANSPORTATION", "TRANSPORTATION_PUBLIC_TRANSIT", 2.9, 2.9, 4),
             ("Northside Books", "GENERAL_MERCHANDISE", "GENERAL_MERCHANDISE_BOOKSTORES_AND_NEWSSTANDS", 14, 48, 20),
             ("Riverside Cinema", "ENTERTAINMENT", "ENTERTAINMENT_TV_AND_MOVIES", 18, 32, 18)]
    day = start
    while day <= today:
        for merchant, primary, detailed, lo, hi, every in shops:
            if (day - start).days % every == 0:
                rows.append(tx("card", rnd.uniform(lo, hi), day, merchant, primary, detailed))
        day += timedelta(days=1)
    # Subscriptions and bills, monthly; one price change.
    for months_back in range(4, -1, -1):
        on = (today.replace(day=1) - timedelta(days=30 * months_back)).replace(day=7)
        if on <= today:
            rows.append(tx("card", 11.99, on, "Tunewave", "ENTERTAINMENT", "ENTERTAINMENT_MUSIC_AND_AUDIO"))
            rows.append(tx("card", 19.99 if months_back == 0 else 17.99, on.replace(day=12) if on.replace(day=12) <= today else on,
                           "Streamline", "ENTERTAINMENT", "ENTERTAINMENT_TV_AND_MOVIES"))
        rent = on.replace(day=1)
        if rent <= today:
            rows.append(tx("chk", 2400.0, rent, "Harbor Properties", "RENT_AND_UTILITIES", "RENT_AND_UTILITIES_RENT"))
            rows.append(tx("chk", rnd.uniform(82, 110), rent.replace(day=9) if rent.replace(day=9) <= today else rent,
                           "City Power", "RENT_AND_UTILITIES", "RENT_AND_UTILITIES_GAS_AND_ELECTRICITY"))
            # Internet and the phone, so Spending's Bills card has its types
            # (rent, utilities, internet, phone) beside each other.
            rows.append(tx("card", 64.99, rent.replace(day=3) if rent.replace(day=3) <= today else rent,
                           "Lumen Fiber", "RENT_AND_UTILITIES", "RENT_AND_UTILITIES_INTERNET_AND_CABLE"))
            rows.append(tx("card", 45.0 if months_back else 52.0, rent.replace(day=4) if rent.replace(day=4) <= today else rent,
                           "Cascade Wireless", "RENT_AND_UTILITIES", "RENT_AND_UTILITIES_TELEPHONE"))
    # Rent for the parking space, paid by Zelle on the 3rd, as Plaid sends a
    # Zelle payment from a checking account: no merchant and no entity, the
    # payee and a new confirmation number in the bank's line, labeled a
    # transfer out "from apps". Money keys it by payee, so Recurring offers it
    # as a bill ("Repeating Zelle payments").
    for n, months_back in enumerate(range(4, -1, -1)):
        paid = (today.replace(day=1) - timedelta(days=30 * months_back)).replace(day=3)
        if paid <= today:
            rows.append({"transaction_id": "demo-tx-{}".format(next(ids)), "account_id": "chk", "amount": 650.0,
                         "iso_currency_code": "USD", "date": paid.isoformat(), "authorized_date": paid.isoformat(),
                         "name": "Zelle payment to Dana Whitfield Conf# {}".format(
                             ("k3x9q2wb", "p7m4t8zc", "r2d6v1nh", "w9f3j5ka", "b8q1x7me")[n]),
                         "merchant_name": None, "merchant_entity_id": None, "payment_channel": "other",
                         "personal_finance_category": {"primary": "TRANSFER_OUT",
                                                       "detailed": "TRANSFER_OUT_TRANSFER_OUT_FROM_APPS",
                                                       "confidence_level": "HIGH"},
                         "pending": False})
    # A yearly membership, renewed twice, so Recurring's "Once a year" has one.
    for years_back in (1, 2):
        rows.append(tx("card", 65.0, today - timedelta(days=200 + 365 * (years_back - 1)), "Warehouse Club",
                       "GENERAL_MERCHANDISE", "GENERAL_MERCHANDISE_SUPERSTORES"))
    # Paychecks every other Friday.
    pay = today - timedelta(days=(today.weekday() - 4) % 7)
    while pay >= start:
        rows.append(tx("chk", -3450.0, pay, "Acme Payroll", "INCOME", "INCOME_SALARY"))
        pay -= timedelta(days=14)
    # A card payment and a transfer to savings, both sides.
    rows.append(tx("chk", 1200.0, today - timedelta(days=9), None, "LOAN_PAYMENTS",
                   "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", name="CONTOSO CARD PAYMENT"))
    rows.append(tx("card", -1200.0, today - timedelta(days=8), None, "LOAN_PAYMENTS",
                   "LOAN_PAYMENTS_CREDIT_CARD_PAYMENT", name="PAYMENT RECEIVED"))
    rows.append(tx("chk", 500.0, today - timedelta(days=12), None, "TRANSFER_OUT",
                   "TRANSFER_OUT_ACCOUNT_TRANSFER", name="TRANSFER TO SAVINGS"))
    rows.append(tx("sav", -500.0, today - timedelta(days=11), None, "TRANSFER_IN",
                   "TRANSFER_IN_ACCOUNT_TRANSFER", name="TRANSFER FROM CHECKING"))
    # A gift kept private, and a shop the bank is unsure of.
    gift = tx("card", 186.0, today - timedelta(days=1), "Lark & Lane Jewelers", "GENERAL_MERCHANDISE",
              "GENERAL_MERCHANDISE_CLOTHING_AND_ACCESSORIES")
    odd = tx("card", 42.5, today, "Kiosk 21", "GENERAL_SERVICES", "GENERAL_SERVICES_OTHER_GENERAL_SERVICES", "LOW")
    rows += [gift, odd]
    new = store.upsert_transactions(conn, rows)
    sorting.sort_new(conn, new, claude=False)
    conn.execute("UPDATE transactions SET private = 1, private_label = 'Anniversary present', "
                 "private_source = 'you' WHERE id = ?", (gift["transaction_id"],))
    # Claude's guess for the kiosk, as the paid model would leave it.
    conn.execute("UPDATE transactions SET category = 'shopping', category_source = 'claude', "
                 "category_reason = 'Claude''s guess', guess = 1 WHERE id = ?", (odd["transaction_id"],))
    # Older purchases looked over; the last few days are new.
    conn.execute("UPDATE transactions SET looked_at = ? WHERE date < ?",
                 ("{}T13:00:00Z".format(today.isoformat()), (today - timedelta(days=3)).isoformat()))
    store.upsert_statements(conn, [{"account_id": "card", "last_statement_issue_date": (today - timedelta(days=12)).isoformat(),
                                    "last_statement_balance": 1284.16,
                                    "next_payment_due_date": (today + timedelta(days=14)).isoformat(),
                                    "minimum_payment_amount": 40.0, "aprs": []}])
    # Invented holdings in the brokerage, as Plaid's Investments answers them.
    store.upsert_securities(conn, [
        {"security_id": "demo-sec-1", "name": "Total Market Index Fund", "ticker_symbol": "DTMF", "type": "etf"},
        {"security_id": "demo-sec-2", "name": "Northwind Systems", "ticker_symbol": "NWND", "type": "equity"},
        {"security_id": "demo-sec-3", "name": "Contoso Energy", "ticker_symbol": "CTSO", "type": "equity"}])
    store.upsert_holdings(conn, today.isoformat(), [
        {"account_id": "inv", "security_id": "demo-sec-1", "quantity": 52.4, "institution_price": 268.10,
         "institution_value": 14048.44, "cost_basis": 11200.0},
        {"account_id": "inv", "security_id": "demo-sec-2", "quantity": 30, "institution_price": 212.55,
         "institution_value": 6376.50, "cost_basis": 7010.0},
        {"account_id": "inv", "security_id": "demo-sec-3", "quantity": 41, "institution_price": 84.76,
         "institution_value": 3475.16, "cost_basis": 2950.0}])
    # Invented activity for one of them, so a holding's detail has buys and a
    # dividend to show (Investments.jsx).
    store.upsert_activity(conn, [
        {"investment_transaction_id": "demo-inv-1", "account_id": "inv", "security_id": "demo-sec-1",
         "date": (today - timedelta(days=400)).isoformat(), "name": "Bought DTMF", "type": "buy",
         "subtype": "buy", "quantity": 40, "price": 205.0, "amount": 8200.0},
        {"investment_transaction_id": "demo-inv-2", "account_id": "inv", "security_id": "demo-sec-1",
         "date": (today - timedelta(days=120)).isoformat(), "name": "Bought DTMF", "type": "buy",
         "subtype": "buy", "quantity": 12.4, "price": 241.94, "amount": 3000.0},
        {"investment_transaction_id": "demo-inv-3", "account_id": "inv", "security_id": "demo-sec-1",
         "date": (today - timedelta(days=30)).isoformat(), "name": "Dividend of DTMF", "type": "cash",
         "subtype": "dividend", "quantity": None, "price": None, "amount": -38.12}])
    recurring.detect(conn, today)
    store.snapshot_balances(conn, today.isoformat())
    conn.commit()
    conn.close()


def seed_trip(today):
    """Rows as the trip's Notion sync stores them: one per page, props flattened."""
    from apps.trip import db as trip_db

    trip_db.boot()
    start = today + timedelta(days=1)
    day = lambda n: (start + timedelta(days=n)).isoformat()
    places = [
        ("contramar", {"Name": "Contramar", "Type": "Restaurants", "Zone": "Roma Norte", "Priority": "🥇 Must",
                       "Hours": "Daily 12:30-18:30", "How to book": "OpenTable, 30 days out.", "Reserve": True,
                       "Score": 11, "Location": {"lat": 19.4192, "lon": -99.1650},
                       "Good for": ["Lunch"], "Michelin 2026": ["Recommended"],
                       "Price per person": "MX\\$500-800 (demo)", "Closed on trip days": "Open every trip day (regular hours)"}),
        ("rosetta", {"Name": "Rosetta", "Type": "Restaurants", "Zone": "Roma Norte", "Priority": "🥇 Must",
                     "Hours": "Mon-Sat 13:00-23:00 · Closed: Sun", "How to book": "OpenTable, 4-6 weeks out.",
                     "Reserve": True, "Score": 10, "Location": {"lat": 19.4180, "lon": -99.1600},
                     "Good for": ["Lunch", "Dinner"], "Michelin 2026": ["★"],
                     "50 Best 2026": "Latin America's 50 Best 2025 #59 (2025 = latest)",
                     "Price per person": "Over MX$800 (demo)", "Dress code": "Smart casual",
                     "Closed on trip days": "Closed {} (regular hours)".format(
                         (start + timedelta(days=(6 - start.weekday()) % 7)).strftime("%a %b %-d"))}),
        ("caramelos", {"Name": "Tacos Los Caramelos", "Type": "Tacos & street food", "Zone": "Condesa",
                       "Hours": "Daily 10:00-23:00", "Score": 8, "Location": {"lat": 19.4120, "lon": -99.1740},
                       "Good for": ["Lunch", "Dinner", "Late night"], "Open late": True,
                       "Typical wait": "~15 min at peak (demo)"}),
        ("almanegra", {"Name": "Almanegra Café", "Type": "Cafés", "Zone": "Roma Norte",
                       "Hours": "Daily 08:00-20:00", "Score": 7, "Location": {"lat": 19.4171, "lon": -99.1622}}),
        ("anthropologia", {"Name": "Museo Nacional de Antropología", "Type": "Museums", "Zone": "Polanco",
                           "Hours": "Tue-Sun 09:00-18:00 · Closed: Mon", "Score": 10,
                           "Location": {"lat": 19.4260, "lon": -99.1863}}),
    ]
    itinerary = [
        ("s1", {"Stop": "Land at MEX, taxi to Roma Norte", "Date": {"start": day(0)}, "Order": 1, "Kind": "Travel",
                "Hours check": "— Not a venue (flight)", "Who": ["Alex", "Sam"], "Bring": "Passports; pesos"}),
        ("s2", {"Stop": "Coffee at Almanegra", "Place": ["almanegra"], "Date": {"start": day(1)}, "Order": 1,
                "Kind": "Eat", "Hours check": "✅ Open — 08:00–20:00 (demo)", "Who": ["Alex", "Sam"],
                "Getting there": "From home: walk ~8 min — estimate", "Duration (min)": 45, "Indoor/outdoor": "Indoor"}),
        ("s3", {"Stop": "Museo de Antropología", "Place": ["anthropologia"], "Date": {"start": day(1)}, "Order": 2,
                "Kind": "Do", "Hours check": "⚠️ Closes 18:00; plan to leave by 17:30 (demo)",
                "Who": ["Alex", "Sam"], "Getting there": "From Almanegra: Uber ~15 min — estimate",
                "Duration (min)": 150, "Indoor/outdoor": "Mixed", "Bring": "Rain layer; water",
                "Backup": "Castillo de Chapultepec, next door (demo)",
                "Calendar clash": "Alex's recurring call 11:00–11:30 (demo)"}),
        ("s4", {"Stop": "Lunch at Contramar", "Place": ["contramar"], "Date": {"start": day(1)}, "Order": 3,
                "Kind": "Eat", "Booking": "Booked", "Confirmation": "OT-DEMO-2210"}),
        ("s5", {"Stop": "Tacos crawl", "Place": ["caramelos"], "Date": {"start": day(2)}, "Order": 1, "Kind": "Eat"}),
        ("s6", {"Stop": "Dinner at Rosetta", "Place": ["rosetta"], "Date": {"start": day(3)}, "Order": 1,
                "Kind": "Eat", "Booking": "To book"}),
    ]
    days = [
        ("d1", {"Day": "Day 1", "Date": {"start": day(0)}, "Headline": "Arrive and walk Roma", "Warning": "",
                "High (°F)": 74, "Low (°F)": 54, "Rain chance (%)": 20, "Forecast": "Mostly sunny (demo)",
                "Sunrise / sunset": "06:33 / 18:09 (calc.)", "Bookings": "None", "Closures": "None announced"}),
        ("d2", {"Day": "Day 2", "Date": {"start": day(1)}, "Headline": "Museum morning, long lunch", "Warning": "",
                "High (°F)": 71, "Low (°F)": 53, "Rain chance (%)": 60, "Forecast": "Afternoon showers (demo)",
                "Sunrise / sunset": "06:33 / 18:08", "Bookings": "Lunch at Contramar 14:00 (OT-DEMO-2210)",
                "Events": "Alebrijes parade on Reforma (demo)"}),
    ]
    conn = trip_db.connect()
    with conn:
        for source, rows in (("places", places), ("itinerary", itinerary), ("days", days)):
            for pid, props in rows:
                conn.execute("INSERT INTO pages (source, id, props) VALUES (?, ?, ?)",
                             (source, pid, json.dumps(props, ensure_ascii=False)))
        conn.execute("INSERT INTO syncs (finished_at, ok, trip_name, itinerary_rows, place_rows, "
                     "missing_properties) VALUES (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), 1, "
                     "'Mexico City', ?, ?, '[]')", (len(itinerary), len(places)))
    conn.close()


def seed_outside(today):
    """The trip's weather and peso rate, through the real parsing and cache.

    The server reads Open-Meteo and Frankfurter live; here a mock transport
    answers instead (the network block covers real sockets only), with an
    invented forecast: warm, dry mornings and the odd wet afternoon.
    """
    import httpx
    from apps.trip import outside

    days = [(today + timedelta(days=i)).isoformat() for i in range(16)]
    hours = ["{}T{:02d}:00".format(d, h) for d in days for h in range(24)]
    wet = {2, 5}                                   # days with an afternoon shower

    def rain(i_day, hour):
        return 70 if i_day in wet and hour >= 15 else (30 if i_day in wet else 5)

    body = {
        "daily": {"time": days,
                  "temperature_2m_max": [75 + (i % 3) for i in range(16)],
                  "temperature_2m_min": [52 + (i % 2) for i in range(16)],
                  "precipitation_probability_max": [rain(i, 16) for i in range(16)]},
        "hourly": {"time": hours,
                   "temperature_2m": [54 + 2 * max(0, 12 - abs(14 - int(h[11:13]))) for h in hours],
                   "precipitation_probability": [rain(days.index(h[:10]), int(h[11:13])) for h in hours],
                   "precipitation": [1.2 if rain(days.index(h[:10]), int(h[11:13])) >= 70 else 0 for h in hours]},
    }

    def answer(request):
        if "open-meteo" in str(request.url):
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"rate": 0.0521, "date": today.isoformat()})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    outside.forecast(force=True, client=client)
    outside.rate(force=True, client=client)


def seed_vitals(c):
    """A fortnight of invented measurements, so /vitals shows real states:
    mostly on target, the phone slower than the computer, one screen over."""
    import random

    rng = random.Random(7)                       # the same numbers every run
    shape = {                                    # (phone center, computer center)
        "LCP": (1500, 900), "INP": (110, 60), "CLS": (0.01, 0.005),
        "FCP": (900, 500), "TTFB": (250, 120), "today-ready": (1100, 600),
    }
    routes = ["/today", "/dining", "/kitchen", "/trip", "/city"]
    items = []
    for _ in range(140):
        for name, (phone, computer) in shape.items():
            device = rng.choice(["phone", "phone", "computer"])
            center = phone if device == "phone" else computer
            route = "/today" if name == "today-ready" else rng.choice(routes)
            slow = 1.9 if route == "/trip" and name == "LCP" and device == "phone" else 1.0
            items.append({"name": name, "value": round(center * slow * rng.uniform(0.6, 1.5), 4),
                          "route": route, "device": device, "installed": device == "phone"})
    for start in range(0, len(items), 50):
        ok(c.post("/api/vitals", json={"items": items[start:start + 50]}), "vitals")
    for route, device, detail in (("/trip", "phone", "Explore lagged while typing"),
                                  ("/dining", "computer", "")):
        ok(c.post("/api/usage", json={"kind": "friction", "route": route, "device": device,
                                      "detail": detail}), "friction")


def city_events(today):
    """NYC Today's search result, by hand: the server scrapes it live. Its
    times as the harvest writes them ("8:00pm", core/clock.py); the saved
    events above keep the old "8:00 PM", as the owner's saved ones do."""
    def event(title, venue, hood, cat, time_, tod, price, io="indoor", offset=0, source="Demo"):
        return {"title": title, "event_key": "demo-" + title.lower().replace(" ", "-"),
                "source": source, "category": cat, "price": price, "venue": venue,
                "address": venue + ", Brooklyn, NY", "zip_code": "11211",
                "neighborhood_keys": [hood], "time_of_day": tod, "indoor_outdoor": io,
                "time": time_, "_event_date": (today + timedelta(days=offset)).isoformat(),
                "description": "A fictional event in the demo copy.", "url": "https://example.com/"}
    events = [
        event("Jazz on the Roof", "Public Records", "gowanus", "Music", "8:00pm", "Evening", "$15"),
        event("Sunday Flea", "McCarren Park", "williamsburg", "Market", "11:00am", "Morning", "Free", "outdoor"),
        event("Stand-up Night", "Union Hall", "park-slope", "Comedy", "9:30pm", "Evening", "$12"),
        event("Natural Wine Tasting", "Leisure Centre", "williamsburg", "Food & Drink", "6:00pm", "Evening", "$30"),
        event("Prospect Park Run Club", "Grand Army Plaza", "prospect-heights", "Outdoors", "7:00am",
              "Morning", "Free", "outdoor"),
        event("Printmaking Workshop", "Brooklyn Art Library", "williamsburg", "Arts", "2:00pm",
              "Afternoon", "$40"),
    ]
    return {"success": True, "data": {"neighborhood": "Brooklyn, NY",
                                      "summary": "Found {} events.".format(len(events)), "events": events}}


def set_the_clock(today) -> None:
    """The server's clock, at 18:30 on the demo day: the screenshots' moment.

    Months, drop times and "past" are worked out from the clock, not from a
    `?today=`, so a recording made on another day had an empty calendar and no
    planned nights (Dec 24, recording Nov 6). SQLite's own clock can't be moved
    (tests/support/future_clock.py says why).
    """
    from zoneinfo import ZoneInfo

    sys.path.insert(0, os.path.join(ROOT, "tests", "support"))
    import future_clock

    sys.path.pop(0)

    at = datetime(today.year, today.month, today.day, 18, 30, tzinfo=ZoneInfo("America/New_York"))
    future_clock.OFFSET = at - datetime.now(timezone.utc)
    future_clock._install()


def main():
    # `--today YYYY-MM-DD` records as of that day, so adding a recording does
    # not move every date in the demo (and every screenshot baseline with it).
    args = sys.argv[1:]
    today = date.fromisoformat(args[args.index("--today") + 1]) if "--today" in args else date.today()
    target = args[args.index("--out") + 1] if "--out" in args else OUT   # the test writes elsewhere
    tmp = tempfile.mkdtemp(prefix="superapp-demo-")
    clean_environment(tmp)
    block_network()
    sys.path.insert(0, os.path.join(ROOT, "server"))
    sys.path.insert(0, ROOT)
    set_the_clock(today)                         # before the app is imported

    import main as server
    from fastapi.testclient import TestClient
    from server import review
    from core.access import CSRF_HEADER, CSRF_VALUE

    recorded = {}
    # Writes need the app's header since the CSRF check (core/access.py).
    # localhost, since the server refuses a host name it doesn't answer to.
    with TestClient(server.app, base_url="http://localhost",
                    headers={CSRF_HEADER: CSRF_VALUE}) as c:
        seed_dining(c, today)
        seed_kitchen(c, today)
        seed_career(c)
        seed_city(c, today)
        seed_trip(today)
        seed_money(today)
        seed_outside(today)
        seed_vitals(c)
        pretend_trip_is_connected()

        def record(path, method="GET"):
            r = c.request(method, path)
            if r.status_code >= 400:
                raise SystemExit("recording {} {}: {} {}".format(method, path, r.status_code, r.text[:300]))
            recorded["{} {}".format(method, path)] = r.json()

        for offset in range(-1, 8):
            record("/api/day/{}".format((today + timedelta(days=offset)).isoformat()))
        for path in ("/api/dining/calendar/months", "/api/dining/planned-nights",
                     "/api/dining/calendar/sync/status", "/api/dining/alarms",
                     "/api/dining/drop-checks/pending", "/api/dining/restaurants",
                     "/api/kitchen/recipes", "/api/kitchen/pantry",
                     "/api/city/boroughs", "/api/city/saved",
                     "/api/career/profile", "/api/career/stats", "/api/career/coach",
                     "/api/trip/plan?today={}".format(today.isoformat()),
                     "/api/trip/weather", "/api/trip/fx", "/api/vitals?days=7",
                     "/api/schedules",
                     # Read by the Restaurants tab and by the shell on every
                     # screen; unrecorded, the first showed "Not in the demo
                     # copy" on Date Night (found 2026-11-01 in the Simulator).
                     "/api/dining/settings", "/api/prefs/accents",
                     # More screens that asked and were never answered (the
                     # same sweep): Date Night's Discoveries and Launch pad,
                     # Recipe Box's week (Monday to Sunday, as WeekTab asks),
                     # Career's Tailor, Trip's Explore.
                     "/api/dining/discoveries", "/api/dining/discoveries/status",
                     "/api/dining/launchpad/upcoming?limit=10",
                     "/api/kitchen/planned?start={0}&end={1}".format(
                         (today - timedelta(days=today.weekday())).isoformat(),
                         (today + timedelta(days=6 - today.weekday())).isoformat()),
                     "/api/kitchen/shopping-list?start={0}&end={1}".format(
                         (today - timedelta(days=today.weekday())).isoformat(),
                         (today + timedelta(days=6 - today.weekday())).isoformat()),
                     "/api/career/pdf-available", "/api/career/templates", "/api/career/documents",
                     "/api/trip/places?date={}".format(today.isoformat()),
                     # Money, as of the demo's day (?today=, which the screens
                     # never send; the demo answers by path when it is absent).
                     "/api/money/status", "/api/money/overview?today={}".format(today.isoformat()),
                     "/api/money/activity", "/api/money/review",
                     "/api/money/spending?month={}&today={}".format(today.strftime("%Y-%m"), today.isoformat()),
                     "/api/money/recurring", "/api/money/categories", "/api/money/labels",
                     "/api/money/settings", "/api/money/heads-up", "/api/money/private-shops",
                     # Settings reads these two as well; without them its tab
                     # said "no data" in the demo copy (found 2026-11-06).
                     "/api/money/face-id", "/api/money/rules",
                     "/api/money/cards", "/api/money/holdings", "/api/money/holdings/demo-sec-1",
                     "/api/money/forecast?today={}".format(today.isoformat()),
                     "/api/money/cashflow?month={}&today={}".format(today.strftime("%Y-%m"), today.isoformat()),
                     "/api/money/yearly?today={}".format(today.isoformat()),
                     "/api/money/month-review?today={}".format(today.isoformat()),
                     "/api/money/trips",
                     "/api/money/spending/shops?month={}&today={}".format(today.strftime("%Y-%m"), today.isoformat()),
                     "/api/money/spending/days?month={}&today={}".format(today.strftime("%Y-%m"), today.isoformat()),
                     "/api/money/spending/flow?month={}&today={}".format(today.strftime("%Y-%m"), today.isoformat()),
                     "/api/money/spending/category?category=eating_out&month={}&today={}".format(
                         today.strftime("%Y-%m"), today.isoformat()),
                     # Cards added to Money since: each said "Couldn't load this"
                     # or was missing in the demo copy (found 2026-12-29).
                     "/api/money/left-to-spend", "/api/money/goals", "/api/money/debts",
                     "/api/money/holdings/summary", "/api/money/tags", "/api/money/audit",
                     "/api/money/changes", "/api/money/shop-names", "/api/money/shop-merges",
                     "/api/money/month-review/months", "/api/money/work", "/api/money/work/chart?months=12",
                     "/api/money/recurring/calendar?month={}".format(today.strftime("%Y-%m")),
                     "/api/money/who-paid?month={}".format(today.strftime("%Y-%m")),
                     "/api/money/who-saved?month={}".format(today.strftime("%Y-%m")),
                     "/api/money/with-partner?month={}".format(today.strftime("%Y-%m")),
                     # Home, as of the e2e suite's fixed clock (e2e/fixtures.js demoNow).
                     "/api/home?at={}T18:30:00".format(today.isoformat()),
                     # The weekly check-in, as of the demo day (server/review.py), and its Money card.
                     "/api/review?today={}".format(today.isoformat()),
                     "/api/money/check-in?start={0}&end={1}&today={2}".format(
                         *(review.week_of(today)[k] for k in ("from", "to")), today.isoformat()),
                     # Today with its sentence (server/brief.py), as Today asks.
                     "/api/day/{}?brief=true".format(today.isoformat())):
            record(path)

    recorded["POST /api/city/events"] = city_events(today)
    out = {
        "today": today.isoformat(),
        "recorded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "note": "Fictional demo data. Regenerate with scripts/demo-seed.py; never edit by hand.",
        "responses": recorded,
    }
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(out, handle, indent=1, ensure_ascii=False, sort_keys=True)
        handle.write("\n")
    print("wrote {} ({} responses, today {})".format(target, len(recorded), today))


if __name__ == "__main__":
    main()
