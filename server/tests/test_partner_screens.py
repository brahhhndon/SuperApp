"""Every call a screen makes that the partner's allow-list refuses is one a person kept from her.

Nov 12-13, 2026: her Money Settings would not open (it read three of his routes with everything
else), and her purchase sheet, Goals, Trips and Date Night's tools drew buttons the server refused.
The server's rules were tested route by route; nothing tied a button she can see to a route she may
call. This does: each refused call in web/src (Career aside, a section she never opens) is listed
below with where the screen keeps it from her. A new one fails here until someone either opens the
route to her (core/access.py PARTNER_RULES) or hides the control and says so in REVIEWED.

Calls whose path is built at run time are listed too: the scan cannot read them.
"""
from __future__ import annotations

from core import access
from server.tests.partner_screens_scan import calls

REVIEWED = {
    ('sections/money/Activity.jsx', 'POST', '/api/money/review/auto/undo'):
        "the night's accept Undo is drawn only when GET /review carries `auto`, which it never does for her "
        "(apps/money/routes.py, review Nov 20)",
    ('sections/city/api.js:fetchSourceHealth', 'GET', '/api/city/health/sources'):
        'no screen calls it',
    ('sections/city/api.js:importFromLidarr', 'POST', '/api/city/follows/lidarr'):
        "Import from Lidarr is drawn for him only (the server leaves `lidarr` out of her follows, and isPartner())",
    ('sections/city/api.js:undoLidarrImport', 'POST', '/api/city/follows/lidarr/undo'):
        "the Undo of Import from Lidarr, which is drawn for him only",
    ('sections/dining/api.js:approveDiscovery', 'POST', '/api/dining/discoveries/x1/approve'):
        'inside New restaurant, drawn for him only',
    ('sections/dining/api.js:authStatus', 'GET', '/api/dining/auth/google/status'):
        'no screen calls it',
    ('sections/dining/api.js:availableCalendars', 'GET', '/api/dining/calendar/available'):
        'Calendars, export and import is drawn for him only',
    ('sections/dining/api.js:backups', 'GET', '/api/dining/backups'):
        'no screen calls it',
    ('sections/dining/api.js:confirmPlan', 'POST', '/api/dining/planned-nights/x1/confirm'):
        'the hold and its confirm are drawn for him only',
    ('sections/dining/api.js:createBackup', 'POST', '/api/dining/backups'):
        'no screen calls it',
    ('sections/dining/api.js:createHold', 'POST', '/api/dining/planned-nights/x1/hold'):
        'the hold and its confirm are drawn for him only',
    ('sections/dining/api.js:createRestaurant', 'POST', '/api/dining/restaurants'):
        'New restaurant is drawn for him only',
    ('sections/dining/api.js:deleteAlarm', 'DELETE', '/api/dining/alarms/x1'):
        "an alarm's remove is drawn for him only (it is an event on his calendar)",
    ('sections/dining/api.js:deleteRestaurant', 'DELETE', '/api/dining/restaurants/x1'):
        'the restaurant editor is drawn for him only',
    ('sections/dining/api.js:dismissDiscovery', 'POST', '/api/dining/discoveries/x1/dismiss'):
        "Discoveries' decisions are drawn for him only",
    ('sections/dining/api.js:environment', 'GET', '/api/dining/settings/environment'):
        'no screen calls it',
    ('sections/dining/api.js:exportRestaurants', 'GET', '/api/dining/restaurants/export'):
        'Calendars, export and import is drawn for him only',
    ('sections/dining/api.js:importRestaurants', 'POST', '/api/dining/restaurants/import'):
        'Calendars, export and import is drawn for him only',
    ('sections/dining/api.js:measureAll', 'POST', '/api/dining/restaurants/measure-all'):
        'Measure all is drawn for him only (AdminScreen: the measure filter and !isPartner())',
    ('sections/dining/api.js:measureAllProgress', 'GET', '/api/dining/restaurants/measure-all'):
        'Measure all is drawn for him only',
    ('sections/dining/api.js:measureWindow', 'POST', '/api/dining/restaurants/measure-window'):
        "Measure on Resy is in the restaurant editor (EditForm's MeasureWindow), drawn for him only",
    ('sections/dining/api.js:primeSpeedApply', 'POST', '/api/dining/prime-speed/recompute'):
        'no screen calls it',
    ('sections/dining/api.js:removeHold', 'DELETE', '/api/dining/planned-nights/x1/hold'):
        'the hold and its confirm are drawn for him only',
    ('sections/dining/api.js:researchDiscovery', 'POST', '/api/dining/discoveries/x1/research'):
        "Discoveries' decisions are drawn for him only",
    ('sections/dining/api.js:restoreDiscovery', 'POST', '/api/dining/discoveries/x1/restore'):
        'Undo of a dismiss, drawn for him only',
    ('sections/dining/api.js:runDiscoveries', 'POST', '/api/dining/discoveries/run'):
        'Check now is drawn for him only',
    ('sections/dining/api.js:saveSettings', 'PATCH', '/api/dining/settings'):
        'Calendars, export and import is drawn for him only',
    ('sections/dining/api.js:settings', 'GET', '/api/dining/settings'):
        'Calendars, export and import is drawn for him only',
    ('sections/dining/api.js:snoozeDiscovery', 'POST', '/api/dining/discoveries/x1/snooze'):
        "Discoveries' decisions are drawn for him only",
    ('sections/dining/api.js:windowPreview', 'POST', '/api/dining/restaurants/window-preview'):
        'the restaurant editor is drawn for him only',
    ('sections/dining/costs.js', 'GET', '/api/nights/costs'):
        'useNightCosts never asks when isPartner(): her cards say the price tier\'s guess',
    ('shared/AiLog.jsx', 'GET', '/api/ai-log'):
        '/ai-log is NotAvailable for her (App.jsx) and not in her palette',
    ('shared/DisplayMenu.jsx', 'POST', '/api/usage'):
        'the Speed group (That felt slow) is drawn for him only (DisplayMenu isPartner(); Nov 15, it was drawn for her)',
    ('shared/MailSettings.jsx', 'GET', '/api/mail/items'):
        'Gmail is drawn for him only (DisplayMenu: !isPartner() && <MailSettings />)',
    ('shared/MailSettings.jsx', 'GET', '/api/mail/status'):
        'Gmail is drawn for him only (DisplayMenu: !isPartner() && <MailSettings />)',
    ('shared/MailSettings.jsx', 'POST', '/api/mail/disconnect'):
        'Gmail is drawn for him only (DisplayMenu: !isPartner() && <MailSettings />)',
    ('shared/MailSettings.jsx', 'POST', '/api/mail/items/x1/apply'):
        'Gmail is drawn for him only (DisplayMenu: !isPartner() && <MailSettings />)',
    ('shared/MailSettings.jsx', 'POST', '/api/mail/items/x1/ignore'):
        'Gmail is drawn for him only (DisplayMenu: !isPartner() && <MailSettings />)',
    ('shared/MailSettings.jsx', 'POST', '/api/mail/run'):
        'Gmail is drawn for him only (DisplayMenu: !isPartner() && <MailSettings />)',
    ('shared/Vitals.jsx', 'GET', '/api/vitals'):
        '/vitals is NotAvailable for her (App.jsx); the /__states page draws VitalsView without asking',
    ('shared/Widgets.jsx', 'GET', '/api/widgets'):
        '/widgets is NotAvailable for her (App.jsx) and not in her palette',
    ('shared/api.js', 'DELETE', '/api/schedules/x1'):
        'schedules: Schedules.jsx only, and /schedules is NotAvailable for her (App.jsx)',
    ('shared/api.js', 'GET', '/api/schedules'):
        'schedules: Schedules.jsx only, and /schedules is NotAvailable for her (App.jsx)',
    ('shared/api.js', 'GET', '/api/status'):
        'schedules.sectionStatus: Schedules.jsx only, and /schedules is NotAvailable for her (App.jsx)',
    ('shared/api.js', 'POST', '/api/schedules/x1/run'):
        'schedules: Schedules.jsx only, and /schedules is NotAvailable for her (App.jsx)',
    ('shared/api.js', 'PUT', '/api/schedules/x1'):
        'schedules: Schedules.jsx only, and /schedules is NotAvailable for her (App.jsx)',
    ('shared/api.js', 'GET', '/api/review'):
        'review: Review.jsx only, and /review is NotAvailable for her (App.jsx)',
    ('shared/api.js', 'POST', '/api/review/done'):
        'review: Review.jsx only, and /review is NotAvailable for her (App.jsx)',
    ('shared/api.js', 'PUT', '/api/review/goals'):
        'review: Review.jsx only, and /review is NotAvailable for her (App.jsx)',
    ('shared/store/attention.js', 'POST', '/api/attention/act'):
        "her list's items carry no op (server/attention.py PARTNER_SOURCES: trip and drops link out; "
        "money's card_due drops I paid it for her), so the bell never offers her an act",
    ('sections/money/Activity.jsx', 'POST', '/api/money/activity/export'):
        'the CSV download is drawn for him only',
    ('sections/money/CoinbaseKey.jsx', 'POST', '/api/money/coinbase'):
        'Settings draws the Coinbase form for him only',
    ('sections/money/MergeShop.jsx', 'POST', '/api/money/shop-merges'):
        'Merge with… is drawn for him only (purchase and shop sheets)',
    ('sections/money/MergedShops.jsx', 'GET', '/api/money/shop-merges'):
        'Settings draws Merged shops for him only',
    ('sections/money/MergedShops.jsx', 'POST', '/api/money/shop-merges/undo'):
        'Settings draws Merged shops for him only',
    ('sections/money/MergedShops.jsx', 'POST', '/api/money/shop-merges/unmerge'):
        'Settings draws Merged shops for him only',
    ('sections/money/PickBar.jsx', 'POST', '/api/money/name-rules'):
        'Names containing…, Rename the shop…, Make private… and Work expense are drawn for him only',
    ('sections/money/PickBar.jsx', 'POST', '/api/money/name-rules/preview'):
        'Names containing…, Rename the shop…, Make private… and Work expense are drawn for him only',
    ('sections/money/PickBar.jsx', 'POST', '/api/money/transactions/x1/name/undo'):
        'Names containing…, Rename the shop…, Make private… and Work expense are drawn for him only',
    ('sections/money/PickBar.jsx', 'POST', '/api/money/work/flag'):
        'Names containing…, Rename the shop…, Make private… and Work expense are drawn for him only',
    ('sections/money/PickBar.jsx', 'POST', '/api/money/work/undo'):
        'Names containing…, Rename the shop…, Make private… and Work expense are drawn for him only',
    ('sections/money/Reconnected.jsx', 'GET', '/api/money/logins/x1/matches'):
        "Settings.jsx draws Reconnected under !partner, and her status counts none to ask about",
    ('sections/money/Reconnected.jsx', 'POST', '/api/money/logins/x1/matches/x1'):
        "Settings.jsx draws Reconnected under !partner",
    ('sections/money/Settings.jsx', 'POST', '/api/money/ending/x1/done'):
        "Settings.jsx: I ended it under !partner",
    ('sections/money/RenamedShops.jsx', 'DELETE', '/api/money/shop-names/x1'):
        'Settings draws Renamed shops for him only',
    ('sections/money/RenamedShops.jsx', 'GET', '/api/money/shop-names'):
        'Settings draws Renamed shops for him only',
    ('sections/money/RenamedShops.jsx', 'PATCH', '/api/money/shop-names/x1'):
        'Settings draws Renamed shops for him only',
    ('sections/money/RenamedShops.jsx', 'POST', '/api/money/shop-names'):
        'Settings draws Renamed shops for him only',
    ('sections/money/RulesList.jsx', 'DELETE', '/api/money<path>'):
        "a rule on the bank's words is read-only to her; shop rules are open",
    ('sections/money/RulesList.jsx', 'PATCH', '/api/money<path>'):
        "a rule on the bank's words is read-only to her; shop rules are open",
    ('sections/money/RulesList.jsx', 'POST', '/api/money<isName>'):
        "a rule on the bank's words is read-only to her; shop rules are open",
    ('sections/money/Settings.jsx', 'DELETE', '/api/money/face-id/devices/x1'):
        'her Settings skips heads-ups, private shops and Face ID; his settings cards are drawn for him only',
    ('sections/money/Settings.jsx', 'DELETE', '/api/money/heads-up/x1'):
        'her Settings skips heads-ups, private shops and Face ID; his settings cards are drawn for him only',
    ('sections/money/Settings.jsx', 'GET', '/api/money/face-id'):
        'her Settings skips heads-ups, private shops and Face ID; his settings cards are drawn for him only',
    ('sections/money/Settings.jsx', 'GET', '/api/money/heads-up'):
        'her Settings skips heads-ups, private shops and Face ID; his settings cards are drawn for him only',
    ('sections/money/Settings.jsx', 'GET', '/api/money/private-shops'):
        'her Settings skips heads-ups, private shops and Face ID; his settings cards are drawn for him only',
    ('sections/money/Settings.jsx', 'POST', '/api/money/heads-up'):
        'her Settings skips heads-ups, private shops and Face ID; his settings cards are drawn for him only',
    ('sections/money/TaxYear.jsx', 'GET', '/api/money/taxes'):
        'the tax year is his: TaxYear returns nothing and asks nothing when isPartner()',
    ('sections/money/TaxYear.jsx', 'GET', '/api/money/taxes/8949'):
        'the tax year is his: TaxYear returns nothing and asks nothing when isPartner()',
    ('sections/money/ShopSheet.jsx', 'DELETE', '/api/money/shop-names/x1'):
        "a shop's Name (hers is read-only), Private and merges are drawn for him only",
    ('sections/money/ShopSheet.jsx', 'GET', '/api/money/labels'):
        "a shop's Name (hers is read-only), Private and merges are drawn for him only",
    ('sections/money/ShopSheet.jsx', 'POST', '/api/money/shop-merges/undo'):
        "a shop's Name (hers is read-only), Private and merges are drawn for him only",
    ('sections/money/ShopSheet.jsx', 'POST', '/api/money/shop-merges/unmerge'):
        "a shop's Name (hers is read-only), Private and merges are drawn for him only",
    ('sections/money/ShopSheet.jsx', 'POST', '/api/money/shop-names'):
        "a shop's Name (hers is read-only), Private and merges are drawn for him only",
    ('sections/money/SplitEditor.jsx', 'GET', '/api/money<path>'):
        'built at run time: split/undo, open to her',
    ('sections/money/SplitEditor.jsx', 'POST', '/api/moneyx1/undo'):
        'built at run time: split/undo, open to her',
    ('sections/money/SplitEditor.jsx', 'PUT', '/api/money<path>'):
        'built at run time: split/undo, open to her',
    ('sections/money/StopPrivate.jsx', 'POST', '/api/money/private-shops/stop'):
        'reached from his private-shop lists only',
    ('sections/money/SubscriptionCheck.jsx', 'GET', '/api/money/audit'):
        'draws nothing when its read is refused',
    ('sections/money/SubscriptionCheck.jsx', 'POST', '/api/money/audit'):
        'draws nothing when its read is refused',
    ('sections/money/TagPicker.jsx', 'GET', '/api/money<path>'):
        "built at run time: a purchase's or shop's tags, open to her",
    ('sections/money/TagPicker.jsx', 'PUT', '/api/money<path>'):
        "built at run time: a purchase's or shop's tags, open to her",
    ('sections/money/TransactionSheet.jsx', 'DELETE', '/api/money/transactions/x1/private'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'DELETE', '/api/money<repeatsPath>'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'GET', '/api/money/labels'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'GET', '/api/money/transactions/x1/shop-private'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'GET', '/api/money/transactions/x1/unlocked'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'GET', '/api/money<repeatsPath>'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/name-rules'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/name-rules/preview'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/private-shops'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/private-shops/stop'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/shop-merges/undo'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/transactions/x1/private'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/work/flag'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money/work/undo'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money<namePath>'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/money<repeatsPath>'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/TransactionSheet.jsx', 'POST', '/api/moneyx1/undo'):
        'Name, Private, Merge with…, Names containing…, Work expense and the labels are his; built paths are repeats (open) or name (his row)',
    ('sections/money/WorkExpenses.jsx', 'DELETE', '/api/money/work/rules'):
        'every control is drawn for him only; she reads the numbers',
    ('sections/money/WorkExpenses.jsx', 'GET', '/api/money/work/trips/x1/suggest'):
        'every control is drawn for him only; she reads the numbers',
    ('sections/money/WorkExpenses.jsx', 'POST', '/api/money/work/calendar/suggest'):
        'every control is drawn for him only; she reads the numbers',
    ('sections/money/WorkExpenses.jsx', 'POST', '/api/money/work/flag'):
        'every control is drawn for him only; she reads the numbers',
    ('sections/money/WorkExpenses.jsx', 'POST', '/api/money/work/trips'):
        'every control is drawn for him only; she reads the numbers',
    ('sections/money/WorkExpenses.jsx', 'POST', '/api/money/work/trips/x1/status'):
        'every control is drawn for him only; she reads the numbers',
    ('sections/money/WorkExpenses.jsx', 'POST', '/api/money/work/undo'):
        'every control is drawn for him only; she reads the numbers',
    ('sections/money/YourChanges.jsx', 'GET', '/api/money/changes'):
        'Settings draws Your changes for him only',
    ('sections/money/faceid.js', 'POST', '/api/money/face-id/begin'):
        'Face ID is reached from his privacy controls only',
    ('sections/money/faceid.js', 'POST', '/api/money/face-id/register'):
        'Face ID is reached from his privacy controls only',
    ('sections/money/faceid.js', 'POST', '/api/money/face-id/unlock'):
        'Face ID is reached from his privacy controls only',
    ('sections/trip/App.jsx', 'POST', '/api/trip/calendar'):
        'the Calendar card is drawn for him only',
    ('sections/trip/App.jsx', 'POST', '/api/trip/stops/x1/booked/undo'):
        "Mark booked's Undo is offered to him only (StopEdits, isPartner())",
    ('sections/trip/App.jsx', 'POST', '/api/trip/stops/x1/restore'):
        "Remove's Undo is offered to him only (StopEdits, isPartner())",
    ('sections/trip/Bookings.jsx', 'GET', '/api/trip/bookings/unfiled'):
        'the Unfiled tray is drawn for him only (Bookings `owner`, and UnfiledTray checks isPartner())',
    ('sections/trip/Bookings.jsx', 'POST', '/api/trip/bookings/x1/add'):
        'Add to the itinerary is drawn for him only (BookingRow `owner`)',
    ('sections/trip/Bookings.jsx', 'POST', '/api/trip/bookings/x1/change'):
        'an offered change is sent to him only, and its buttons are drawn for him only (BookingChange `owner`)',
    ('sections/trip/Bookings.jsx', 'POST', '/api/trip/bookings/x1/dismiss'):
        "Leave it out is in the Unfiled tray, drawn for him only",
    ('sections/trip/Bookings.jsx', 'POST', '/api/trip/bookings/x1/file'):
        'File and Not this trip are drawn for him only (the tray, and BookingRow `owner`)',
    ('sections/trip/Trips.jsx', 'DELETE', '/api/trip/trips/pin'):
        'Choose by date again is drawn for him only (ownerOnly)',
    ('sections/trip/Trips.jsx', 'POST', '/api/trip/trips/x1/pin'):
        'Make this the current trip is drawn for him only (ownerOnly)',
    ('sections/trip/Trips.jsx', 'POST', '/api/trip/trips/x1/x1'):
        'built at run time: setup or trash, open to her for a trip she made',
    ('shared/Handoff.jsx', 'POST', '/api/handoff'):
        'owner-only device handoff: Shell, paletteItems, and sendHandoff guard with isPartner()',
}


def _refused():
    return {(f, m, p) for f, m, p in calls()
            if not f.startswith("sections/career") and ("<" in p or not access.partner_allows(m, p))}


def test_the_scan_reads_the_screens():
    found = calls()
    assert len(found) > 250, len(found)
    assert ("sections/money/Settings.jsx", "GET", "/api/money/settings") in found
    assert any(f.endswith(":createHold") for f, _, _ in found)
    # Read through an alias (`import { trip as api }`): missed until the Nov 13 review found it.
    assert ("sections/trip/MenuCard.jsx", "POST", "/api/trip/menu") in found
    # Clients made with clientFor(...): inline, bound to a name, imported, and passed on under another name.
    # Missed until Nov 15, when "That felt slow" called a route refused to her and nothing read it.
    assert ("shared/DisplayMenu.jsx", "POST", "/api/usage") in found
    assert ("shared/MailSettings.jsx", "POST", "/api/mail/items/x1/apply") in found
    assert ("sections/trip/PushCard.jsx", "GET", "/api/push/status") in found
    assert ("shared/push.js", "POST", "/api/push/subscribe") in found
    # apiFetch with a written path, and shared/api.js's own helpers.
    assert ("shared/store/attention.js", "POST", "/api/attention/act") in found
    assert ("shared/api.js", "PUT", "/api/schedules/x1") in found


def test_every_call_refused_to_her_is_kept_from_her_screen():
    new = sorted(_refused() - set(REVIEWED))
    assert not new, (
        "These calls are refused to the partner and nobody has said how her screen avoids them. Hide the "
        "control from her (isPartner()) and add it to REVIEWED with where, or open the route to her: {}".format(new))


def test_nothing_reviewed_is_stale():
    gone = sorted(set(REVIEWED) - _refused())
    assert not gone, "No longer refused or no longer called; take them out of REVIEWED: {}".format(gone)
