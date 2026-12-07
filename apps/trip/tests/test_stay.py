"""Where we're staying, from the trip page's 🏠 callout (2026-10-25:
the address was nowhere in the app)."""

from apps.trip import stay


def rt(text):
    return [{"type": "text", "plain_text": text, "text": {"content": text}}]


def callout(text, emoji="🏠"):
    return {"type": "callout", "callout": {"icon": {"type": "emoji", "emoji": emoji}, "rich_text": rt(text)}}


# The callout as the Mexico City page has it (Oct 25).
REAL = callout("Alex & Sam · Oct 23 → Nov 2\nStaying at Calle Ejemplo 123, Depto 3, Roma Norte, "
               "06700 CDMX · Home swap with a friend (they're at our place Oct 23 → Nov 2; "
               "swap calendar entries)")


def test_reads_the_address_and_the_note():
    assert stay.from_blocks([{"type": "paragraph", "paragraph": {"rich_text": rt("Hi")}}, REAL]) == {
        "address": "Calle Ejemplo 123, Depto 3, Roma Norte, 06700 CDMX",
        "note": "Home swap with a friend (they're at our place Oct 23 → Nov 2; swap calendar entries)",
    }


def test_another_callout_or_none_is_no_stay():
    assert stay.from_blocks([callout("Open the explorer", emoji="📱")]) is None
    assert stay.from_blocks([callout("Home sweet home, no address here")]) is None
    assert stay.from_blocks([]) is None


def test_the_pin_is_the_home_the_map_and_weather_use():
    from apps.trip import outside
    pinned = stay.with_pin({"address": "Calle Ejemplo 123", "note": ""})
    assert (pinned["lat"], pinned["lon"]) == outside.HOME
    assert stay.with_pin(None) is None
