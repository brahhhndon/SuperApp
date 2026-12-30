"""Environment configuration.

Everything has a working default except the Google credentials, which are
optional: with them blank the app is a perfectly functional manual tracker and
the sync job simply never starts.
"""

import re
from functools import lru_cache
from typing import List, Optional

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ── Storage ──────────────────────────────────────────────────────────────
    # `DINING_DB_PATH` takes precedence over `DB_PATH`, which kitchen also reads.
    # Two containers made that harmless; one process made it a collision — the
    # single variable pointed both apps at one file, and both define a
    # `schema_migrations` table with incompatible schemas. `DB_PATH` still works
    # so an existing standalone container needs no environment change.
    db_path: str = Field("./data/tracker.db",
                         validation_alias=AliasChoices("DINING_DB_PATH", "DB_PATH"))
    token_path: str = "./data/token.json"

    # ── Time ─────────────────────────────────────────────────────────────────
    # Every drop time, prime window and "days out" figure in this app is a New
    # York wall-clock value. The server's own timezone is irrelevant.
    app_timezone: str = "America/New_York"

    # ── Google Calendar ──────────────────────────────────────────────────────
    # These belong to the *Web* OAuth client, used by the in-app consent route.
    # scripts/authorize.py reads a Desktop client's JSON file instead.
    google_client_id: str = ""
    google_client_secret: str = ""
    google_calendar_id: str = "primary"
    oauth_redirect_uri: str = ""

    sync_interval_hours: int = 6
    sync_lookahead_days: int = 90
    sync_on_startup: bool = False

    seed_on_startup: bool = True

    # ── Scan memory ──────────────────────────────────────────────────────────
    # How long a logged check stands before the queue offers that night again.
    # Availability moves, but not hourly, and re-checking what you looked at
    # yesterday is the fastest way to stop bothering.
    scan_memory_days: int = 7

    # ── Access control ───────────────────────────────────────────────────────
    # Comma-separated emails allowed through, checked against the
    # Cf-Access-Authenticated-User-Email header Cloudflare Access injects.
    # Blank disables the check entirely.
    #
    # This is only meaningful when the container cannot be reached except
    # through the tunnel — anything that can talk to the port directly can set
    # that header itself. It's a second lock on an already-locked door, not the
    # lock. Keep BIND_ADDR=127.0.0.1.
    cf_access_allowed_emails: str = ""

    # ── Access token verification (core/access.py) ───────────────────────────
    # The shared gate verifies Cloudflare's *signed* token rather than the
    # plaintext email header above, which anything able to reach the container
    # could write itself. Both values come from the Access application in the
    # Cloudflare dashboard: the team domain is the <name> in
    # <name>.cloudflareaccess.com, and the audience is the application's AUD tag.
    cf_team_domain: str = ""
    cf_access_aud: str = ""

    # While true, the shared gate runs alongside the legacy header check and
    # decides nothing — it only records where the two disagree. A wrong AUD is
    # invisible until a request arrives, and getting it wrong locks you out from
    # anywhere that isn't a trusted network, so this stays on until
    # GET /api/access-shadow has reported a clean run over real traffic.
    access_shadow_mode: bool = True

    # CIDRs allowed in without an Access email — your LAN and Tailscale.
    # Without this, turning the email check on locks out every route that
    # isn't the tunnel, because only tunnel traffic carries the header.
    #
    # Checked against the direct peer address, never X-Forwarded-For: that
    # header is set by whatever is upstream and can say anything.
    trusted_networks: str = ""

    # ── Drop alarms ──────────────────────────────────────────────────────────
    # Calendar events at each drop time for starred restaurants on free nights.
    # The horizon is how far ahead in *drop* time to schedule: 21 days keeps the
    # calendar from filling with reminders for releases a month out.
    alarms_enabled: bool = True
    alarm_horizon_days: int = 21
    alarm_reminder_minutes: int = 10

    # ── Backups ──────────────────────────────────────────────────────────────
    # Blank backup_dir means "next to the database", which on the server is the
    # bind mount — so backups outlive the container.
    backup_enabled: bool = True
    backup_dir: str = ""
    backup_hour: int = 3
    backup_keep: int = 14

    # ── Booking links ────────────────────────────────────────────────────────
    # A nightly GET on each starred restaurant's booking_url. `booking_url` is
    # the one field here with a hard deadline attached: a drop opens at
    # 10:00:00 and the link is what you click, so finding out at 10:00:01 that
    # it 404s is finding out at the only moment nothing can be done.
    link_check_enabled: bool = True

    # ── Notion ───────────────────────────────────────────────────────────────
    # The restaurant list's record is the Restaurants database under Date
    # Night on the SuperApp page in Notion (app/services/notion_sync.py). An
    # edit made here goes there as it is made; this hourly job brings back
    # what was typed there. Quiet without NOTION_TOKEN.
    dining_notion_sync_enabled: bool = True

    # ── Discoveries ──────────────────────────────────────────────────────────
    # New/recently-opened restaurants, surfaced from news — never from
    # Resy/OpenTable/Tock, same boundary as everything else in this app (see
    # app/routers/discoveries.py). Never auto-added to restaurants; a human
    # approves each one through the normal add-restaurant form.
    #
    # On by default: after several rounds of accuracy work (curated sources,
    # out-of-area filtering, the validation pass, retroactive cleanup — see
    # app/services/discoveries.py) this has earned running unattended, which
    # is exactly what waiting for "phase 2" was about. Set to false in .env
    # to go back to manual "Check now" only.
    # Pushes 15 and 2 minutes before a drop, independent of Google Calendar.
    # Default on: the alarms already exist and a second path to them costs a
    # query a minute. Needs NOTIFY_URL to do anything, and says so in
    # its own result when it is unset.
    drop_push_enabled: bool = True

    discovery_enabled: bool = True
    discovery_hour: int = 7
    discovery_snooze_days: int = 60

    # A "set to open in 2027" press release isn't actionable yet — excluded
    # if the extracted opening_date is further out than this. Openings
    # already past, or with no date the article gave at all, are never
    # excluded on age; only this look-ahead cutoff filters anything out.
    discovery_max_days_ahead: int = 30

    # One Google News RSS query per priority tier — greenpoint is checked
    # first and is what the queue leads with.
    discovery_query_greenpoint: str = "restaurant opening Greenpoint Brooklyn"
    discovery_query_brooklyn: str = "new restaurant opening Brooklyn NYC"
    discovery_query_manhattan: str = "new restaurant opening Manhattan NYC"

    # Found live: each query above routinely matches 80-100+ articles, and
    # the pipeline was silently discarding everything past the first 15
    # before it ever reached extraction — the likely reason Greenpoint looked
    # thin. Raised well past what a normal run needs.
    discovery_articles_per_tier: int = 40

    # A curated list of publisher feeds, fetched directly rather than
    # through Google News — verified live (scripts/check_article_sources.py)
    # to be reachable and either feed-rich or link-fetchable, and to
    # actually be food/neighborhood-focused (unlike general city news sites,
    # which were also reachable but would flood extraction with almost
    # entirely irrelevant content). Blank disables this source path entirely
    # — the pipeline falls back to Google News alone, same as before this
    # existed.
    # BKMAG is its food-drink *category* feed, not the site-wide one — same
    # rich content:encoded bodies, none of the non-food noise. Time Out NY's
    # feed is site-wide (no working food-only variant, probed live) but
    # NYC-only and body-rich; the extraction step drops its non-restaurant
    # items. Candidates probed and rejected: Grub Street, The Infatuation,
    # Secret NYC, Hell Gate (no working feed at any standard path), Brooklyn
    # Paper and Brownstoner (category feeds exist but return zero items).
    discovery_direct_feed_urls: str = (
        "https://ny.eater.com/rss/index.xml,"
        "https://greenpointers.com/feed/,"
        "https://www.bkmag.com/category/food-drink/feed/,"
        "https://www.timeout.com/newyork/feed.rss,"
        "https://brooklynbridgeparents.com/rss.xml"
    )
    # How far back into each curated feed's own history to look — the whole
    # point of this source path is to catch an opening *before* it's only
    # reachable via headline-only Google News, and a WordPress feed's latest
    # 8 items can be as little as a week of posts on an active blog. Higher
    # than discovery_articles_per_tier's ceiling makes sense here: real body
    # text per item costs far more than a bare headline already did, but
    # 5 curated feeds is a small, bounded list either way.
    discovery_direct_feed_entry_cap: int = 20

    # Above this many characters, a feed's own content field (RSS
    # <content:encoded>, Atom <content>) is trusted as-is — below it, the
    # article's own link gets fetched and read with trafilatura instead.
    # Matches the diagnostic script's already-tested "rich vs thin" cutoff.
    discovery_rich_content_threshold: int = 800
    discovery_body_text_max_chars: int = 1500

    # A second, focused LLM pass over rows a run just created: fill fields
    # the batch extraction left blank when the source text supports them,
    # and drop entries that aren't real NYC restaurant openings after all.
    # One extra provider call per batch that created anything — well within
    # the free tiers' rate budget at this app's run cadence.
    discovery_validation_enabled: bool = True

    # Chasing a real opening date for rows that don't have one. The broad
    # tier searches only surface what's newsworthy now, so a place that
    # opened quietly — or slipped past its announced date — is never
    # corrected by them. This pass searches for such rows by name, one
    # provider call each, on an escalating backoff that never quite gives
    # up (_RESEARCH_BACKOFF_DAYS in services/discoveries.py).
    #
    # Capped per run because each row costs its own search plus its own
    # call. A couple of slots are held for rows never researched before, so
    # a long backlog can't crowd out today's finds.
    discovery_research_enabled: bool = True
    # Raised well above the original 8: the curated-pages pass can create
    # thirty or more rows in a single run, and a backlog that fills faster
    # than it drains never firms anything up.
    discovery_research_max_rows: int = 25
    discovery_research_per_row: int = 5
    discovery_research_reserved_new: int = 2

    # Research also runs on its own timer, not only at the end of a
    # discovery run — it's the slow, patient half of the pipeline and
    # shouldn't be rationed to once a day. A lock in discoveries.py keeps
    # the two entry points from overlapping. 0 disables the separate job, and
    # is the default since Dec 27 2026. The daily run still researches its share.
    discovery_research_interval_hours: int = 0

    # Standing "what opened lately" lists, fetched by URL rather than by
    # feed. These are a different animal from news: evergreen guides and
    # monthly roundups that live at a stable address and get rewritten in
    # place, each naming a dozen or more restaurants at once. The ordinary
    # extraction prompt is told to discard "best of" listicles, which is
    # exactly what these are, so they get their own prompt that treats the
    # list as the point (see _build_page_prompt).
    #
    # Verified live for extractability. Deliberately excluded:
    # theinfatuation.com/new-york/guides/new-nyc-restaurants-openings, whose
    # list is client-rendered — 3.7MB of HTML yields 861 characters, all of
    # it the intro blurb. Nothing a server-side fetch can read.
    discovery_page_urls: str = (
        "https://ny.eater.com/maps/best-new-restaurants-brooklyn-heatmap,"
        "https://www.theinfatuation.com/new-york/guides/best-new-brooklyn-restaurants-hit-list,"
        "https://brooklynbridgeparents.com/new-restaurants-in-brooklyn-july-2026/,"
        "https://thejaneadvisory.com/blog/the-shape-of-brooklyns-summer-openings-block-by-block"
    )

    # The monthly roundups can't be listed above, because their URLs change
    # every month and can't be guessed: Eater's carries an article id
    # (.../news/413101/nyc-new-restaurant-openings-august-2026) that nothing
    # derives, and templating the month blindly just 404s until the
    # publisher happens to post — verified, august-2026 was a 404 on
    # Brooklyn Bridge Parents while july-2026 was live.
    #
    # So they're discovered instead: each entry is "feed url | substring",
    # and the newest entry in that feed whose link contains that substring
    # is read as a curated page for this run. Publishing it is what makes us
    # find it, which is exactly the dependency we want.
    discovery_page_url_patterns: str = (
        "https://ny.eater.com/rss/index.xml|nyc-new-restaurant-openings-,"
        "https://brooklynbridgeparents.com/?s=new+restaurants&feed=rss2|new-restaurants-in-brooklyn-"
    )

    # Far larger than discovery_body_text_max_chars because the whole value
    # of these pages is the length of the list — Eater's monthly roundup runs
    # 37k characters, and every truncated character is a restaurant we don't
    # see. One provider call per page, so this is input budget, not a cap on
    # how much we're willing to read.
    discovery_page_body_max_chars: int = 20000
    discovery_page_max_tokens: int = 6000

    # Skip the provider call when a page's text is byte-identical to the last
    # time we read it. These change weekly at most, and re-extracting an
    # unchanged list every night buys nothing but quota.
    discovery_page_skip_unchanged: bool = True

    # Publishers whose own site search is asked about each researched
    # restaurant by name, on top of the Google News query. WordPress serves
    # any search as RSS, and unlike Google News those results carry real
    # article links and body text — the only route to an actual opening
    # date, and it reaches coverage that has long scrolled out of the
    # publisher's main feed. Verified live against these four; Eater, Time
    # Out and Gothamist aren't WordPress and simply fail the lookup, which
    # is skipped quietly. Gothamist in particular renders its search client
    # side, so there is nothing a server-side fetch can read.
    discovery_research_search_domains: str = (
        "https://greenpointers.com,"
        "https://www.bkmag.com,"
        "https://brooklynbridgeparents.com"
    )

    # How long a newly-found row is left alone before its first research
    # attempt — it was just built from current news, so an immediate
    # targeted search would only re-read the same articles. Also the age at
    # which the UI stops calling a dateless announcement "opening soon"
    # (STALE_ANNOUNCEMENT_DAYS in DiscoveriesScreen.jsx).
    discovery_recheck_after_days: int = 45

    # ── General web search ───────────────────────────────────────────────────
    # Optional, and off until one of these is set — with none configured the
    # pipeline behaves exactly as it did before it existed. Used only where a
    # real, fetchable URL is the missing piece: chasing one restaurant's
    # opening date, and finding this month's edition of a roundup when the
    # publisher's feed hasn't announced it.
    #
    # SearXNG is the one to prefer if you're self-hosting anyway: no key, no
    # quota, and it aggregates several engines. It needs `formats: [html,
    # json]` in its settings.yml — public instances disable JSON, so this
    # wants an instance you run. Point it at the base URL, e.g.
    # http://searxng:8080.
    web_search_searxng_url: str = ""
    # Hosted alternatives, tried in this order after SearXNG. Mind the
    # quotas: Brave's free tier is ~2,000 queries/month, which the scheduled
    # research loop alone could exceed at full tilt — the hourly limit below
    # is the brake, and lowering discovery_research_max_rows or the research
    # interval is the other dial.
    brave_search_api_key: str = ""
    tavily_api_key: str = ""

    # Fixed-window budget, per backend, in the same in-process limiter the
    # LLM providers use. Generous for a self-hosted instance that costs
    # nothing; drop it well below 100 if you're on a metered key.
    web_search_hourly_limit: int = 100

    # Applies only to the self-hosted backend, which has no quota to protect —
    # see _UNMETERED in services/web_search.py. High rather than unlimited so a
    # runaway loop still hits a wall rather than hammering your own box.
    web_search_selfhosted_hourly_limit: int = 2000

    # How many results to carry back from one query. These come with real
    # URLs, so each one may cost an article fetch downstream.
    web_search_results_per_query: int = 6

    # Free-tier LLM providers, used to extract restaurant candidates out of
    # raw article titles/snippets. All optional individually — the pipeline
    # tries each on a shuffled order and only fails if every one does —  but
    # at least one needs to be set for extraction to produce anything.
    #   Groq     — console.groq.com → API Keys
    #   Gemini   — aistudio.google.com/apikey
    #   Cerebras — cloud.cerebras.ai → API Keys
    #   Mistral  — console.mistral.ai → API Keys (free tier needs phone verification)
    #   Cloudflare — dash.cloudflare.com → AI → Workers AI (needs BOTH the token
    #                and the 32-hex account id; the id goes in the URL, so one
    #                without the other 404s in a way that reads like a dead model)
    #   OpenRouter — openrouter.ai/keys (which slugs are free churns; see
    #                scripts/pick-openrouter-model.sh)
    groq_api_key: str = ""
    gemini_api_key: str = ""
    cerebras_api_key: str = ""
    mistral_api_key: str = ""
    cloudflare_account_id: str = ""
    cloudflare_ai_api_token: str = ""
    openrouter_api_key: str = ""
    # The rungs added after the ones above (Dec 6: research had been running
    # without them, "NVIDIA NIM API key is not configured" while the server had
    # one). Same env names as core/llm.py `LLMConfig.from_env`.
    nvidia_api_key: str = ""
    opencode_zen_api_key: str = ""
    ollama_api_key: str = ""
    local_embed_url: str = ""
    # Optional. Not one of the free providers: Claude Haiku reads a batch of
    # news only when all of them failed (services/discoveries.py `_ask`).
    anthropic_api_key: str = ""

    # Set by tests to point at a scratch database.
    testing: bool = False

    @property
    def google_configured(self) -> bool:
        """Whether the in-app OAuth flow can run.

        A token file alone is enough for syncing — see token_available() — but
        starting a fresh consent needs the web client's id and secret.
        """
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def database_url(self) -> str:
        return "sqlite:///{}".format(self.db_path)

    @property
    def allowed_emails(self) -> List[str]:
        return [
            part.strip().lower()
            for part in self.cf_access_allowed_emails.split(",")
            if part.strip()
        ]

    @property
    def trusted_network_list(self) -> List[str]:
        return [part.strip() for part in self.trusted_networks.split(",") if part.strip()]

    @property
    def discovery_direct_feed_url_list(self) -> List[str]:
        return _off_the_platforms(self.discovery_direct_feed_urls.split(","))

    @property
    def discovery_page_url_list(self) -> List[str]:
        return _off_the_platforms(self.discovery_page_urls.split(","))

    @property
    def discovery_page_pattern_list(self) -> List[tuple]:
        """(feed_url, link_substring) pairs for recurring pages whose URL
        changes each month."""
        pairs = []
        for part in self.discovery_page_url_patterns.split(","):
            part = part.strip()
            if not part or "|" not in part:
                continue
            feed, marker = part.split("|", 1)
            if feed.strip() and marker.strip():
                pairs.append((feed.strip(), marker.strip()))
        return pairs

    @property
    def discovery_research_search_domain_list(self) -> List[str]:
        return _off_the_platforms(self.discovery_research_search_domains.split(","))

    @property
    def access_enforced(self) -> bool:
        return bool(self.allowed_emails)


# The discovery and research passes run on a schedule, and nothing scheduled
# may reach a booking platform's site, its editorial blog included
# (blog.resy.com, decided 2026-11-15): a host of theirs set in .env is dropped,
# and news_search and link_check refuse one at fetch time, redirect hops
# included, since search hits and feed links never pass through .env.
_BOOKING_PLATFORM_HOSTS = ("resy.com", "opentable.com", "exploretock.com", "tock.com", "sevenrooms.com")


def on_a_booking_platform(url: str) -> bool:
    """Whether a URL (or a bare domain) is on Resy, OpenTable, Tock or
    SevenRooms. Also asks core.availability, the list Check now uses, so a
    platform added there is refused here without a second edit."""
    from urllib.parse import urlparse

    from core import availability

    url = (url or "").strip()
    host = (urlparse(url if "//" in url else "//" + url).hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in _BOOKING_PLATFORM_HOSTS):
        return True
    if re.search(r"(^|\.)opentable\.[a-z.]+$", host):
        return True
    return availability.platform_of("https://" + host) is not None if host else False


def _off_the_platforms(parts) -> List[str]:
    return [p.strip() for p in parts if p.strip() and not on_a_booking_platform(p.strip())]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings: Settings = get_settings()


def reload_settings() -> Settings:
    """Re-read the environment. Only used by tests."""
    global settings
    get_settings.cache_clear()
    settings = get_settings()
    return settings


def optional(value: Optional[str]) -> Optional[str]:
    """Normalize blank env strings to None."""
    if value is None:
        return None
    value = value.strip()
    return value or None
