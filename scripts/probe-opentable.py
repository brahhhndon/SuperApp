"""What OpenTable (through Apify) actually says about one restaurant, one night.

Check now turns the answer into "times", "nothing open" or "not bookable on
OpenTable". When a result looks wrong — Pujol, whose OpenTable page reads
"Not available on OpenTable", came back as "No tables are available for this
date and party size" — this prints the fields the decision could rest on, so
the rule is changed from evidence, not a guess.

Run it inside the container, where APIFY_TOKEN is; the token is never printed:

    docker compose exec -T super-app python - URL DATE PARTY < scripts/probe-opentable.py

One run is one Apify check (about $0.003), the same as pressing Check now.
"""

import json
import os
import sys

import httpx

ACTOR = "clearpath~opentable-availability-api"


def main(argv):
    if len(argv) != 4:
        print("usage: probe-opentable.py URL YYYY-MM-DD PARTY")
        return 2
    token = (os.environ.get("APIFY_TOKEN") or "").strip()
    if not token:
        print("APIFY_TOKEN is not set in this container")
        return 2
    url, day, party = argv[1], argv[2], int(argv[3])
    page = url.replace("opentable.com.mx", "opentable.com")
    response = httpx.post(
        "https://api.apify.com/v2/acts/{}/run-sync-get-dataset-items".format(ACTOR),
        params={"timeout": 75, "maxTotalChargeUsd": 0.02},
        headers={"Authorization": "Bearer " + token},
        json={"startUrls": [{"url": page}], "date": day, "partySize": party},
        timeout=90,
    )
    print("http", response.status_code)
    items = response.json() if response.headers.get("content-type", "").startswith("application/json") else []
    for item in items if isinstance(items, list) else []:
        restaurant = item.get("restaurant") or {}
        print(json.dumps({
            "status": item.get("status"),
            "statusMessage": item.get("statusMessage"),
            "error": item.get("error"),
            "name": item.get("name"),
            "restaurantId": item.get("restaurantId"),
            "slotCount": item.get("slotCount"),
            "minPartySize": item.get("minPartySize"),
            "maxPartySize": item.get("maxPartySize"),
            "bookingWindowDays": item.get("bookingWindowDays"),
            "bookingPolicies": item.get("bookingPolicies"),
            "restaurant_fields": sorted(restaurant) if isinstance(restaurant, dict) else restaurant,
            "all_fields": sorted(item),
        }, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
