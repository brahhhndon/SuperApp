"""Reading one page a person pasted.

The distinction this module rests on: it **fetches, it does not crawl**. One
page, on an explicit request, following no links and keeping no queue — which
is why the reasoning that retired city's Meetup scraper does not reach it.
robots.txt governs automated traversal, and there is no traversal here.

The tests are all offline. A suite that reaches YouTube is a suite that fails
on a train, and the parsing is the part worth pinning anyway.
"""

import pytest

from apps.career import sources
from core import image_url, page


class TestRecognisingYouTube:
    @pytest.mark.parametrize("url", [
        "https://www.youtube.com/watch?v=2qSU0gwD13s",
        "https://youtu.be/2qSU0gwD13s",
        "https://www.youtube.com/live/8tNqaBzr7YY?t=7435s",
        "https://m.youtube.com/watch?v=abc123",
    ])
    def test_every_shape_is_recognized(self, url):
        assert sources.is_youtube(url)

    def test_an_article_is_not(self):
        assert not sources.is_youtube(
            "https://www.frontier-enterprise.com/northwind-why-agentic-ai-exposes-endpoint-security-gaps/")

    @pytest.mark.parametrize("url,expected", [
        ("https://www.youtube.com/watch?v=2qSU0gwD13s", "2qSU0gwD13s"),
        ("https://youtu.be/2qSU0gwD13s", "2qSU0gwD13s"),
        ("https://www.youtube.com/live/8tNqaBzr7YY?t=7435s", "8tNqaBzr7YY"),
        ("https://www.youtube.com/embed/8tNqaBzr7YY", "8tNqaBzr7YY"),
        ("https://www.youtube.com/shorts/xyz789", "xyz789"),
    ])
    def test_the_id_comes_out_of_all_four_shapes(self, url, expected):
        """`/live/<id>` is the one that catches people out — it is how a stream
        is linked after the fact, and a parser written for `watch?v=` misses it
        entirely. One of the three real links is exactly that shape."""
        assert sources.video_id(url) == expected


class TestTheTimestamp:
    def test_a_start_time_is_kept(self):
        """`?t=7435s` is the difference between a citation and a scavenger hunt
        through a two-hour stream."""
        assert sources.start_seconds("https://www.youtube.com/live/8tNqaBzr7YY?t=7435s") == 7435

    def test_it_is_shown_as_a_time(self):
        assert sources._hms(7435) == "2:03:55"
        assert sources._hms(95) == "1:35"
        assert sources._hms(3600) == "1:00:00"

    def test_no_timestamp_is_not_an_error(self):
        assert sources.start_seconds("https://www.youtube.com/watch?v=abc") is None

    def test_a_junk_timestamp_is_ignored(self):
        assert sources.start_seconds("https://www.youtube.com/live/x?t=soon") is None


class TestRefusingNonsense:
    @pytest.mark.parametrize("url", ["", "   ", "not a url", "ftp://example.com/x",
                                     "javascript:alert(1)", "file:///etc/passwd"])
    def test_only_http_urls_are_read(self, url):
        """`file://` in particular: this takes a string from a request body and
        hands it to a fetcher, and the one thing that must never be is a path."""
        with pytest.raises(sources.SourceError):
            sources.read(url)

    @pytest.mark.parametrize("url", ["not a url", "file:///etc/passwd"])
    def test_a_malformed_link_is_its_own_kind_of_error(self, url):
        """So the route can answer 400 rather than 502. They are different
        people's fault — a bad link is the caller's and a dead host is the
        internet's — and answering 502 to both says "something out there
        failed" about a request that never left the building."""
        with pytest.raises(sources.InvalidUrl):
            sources.read(url)

    def test_a_dead_host_is_not_a_malformed_link(self, monkeypatch):
        monkeypatch.setattr(image_url, "addresses", lambda host: [])

        with pytest.raises(sources.SourceError) as caught:
            sources.read("https://real-looking-host.example/x")
        assert not isinstance(caught.value, sources.InvalidUrl)


class TestOnlyPublicPagesAreFetched:
    """Review (Nov 15): the fetch runs inside the LAN and the Docker network,
    and followed any redirect with no size cap. A pasted link that answered
    302 to 192.168.1.20 or 127.0.0.1 had the server read it from inside."""

    @staticmethod
    def _dns(monkeypatch, table):
        monkeypatch.setattr(image_url, "addresses", lambda host: table[host])

    @staticmethod
    def _serve(monkeypatch, handler):
        import httpx
        seen = []

        def wrapped(request):
            # A request goes to the address that was checked; the site is in its Host header.
            request.url = request.url.copy_with(host=request.headers["host"])
            seen.append(str(request.url))
            return handler(request)
        monkeypatch.setattr(page, "_transport", httpx.MockTransport(wrapped))
        return seen

    @pytest.mark.parametrize("address", [
        "127.0.0.1", "10.0.0.5", "192.168.1.20", "172.18.0.3", "169.254.169.254",
        "100.101.102.103", "0.0.0.0", "::1", "fe80::1", "fd00::1", "::ffff:127.0.0.1"])
    def test_a_host_that_resolves_inside_is_refused_before_any_request(self, monkeypatch, address):
        import httpx
        self._dns(monkeypatch, {"inside.example": [address]})
        seen = self._serve(monkeypatch, lambda r: httpx.Response(200, text="<html></html>"))
        with pytest.raises(sources.InvalidUrl):
            sources.read("https://inside.example/x")
        assert seen == []

    def test_one_private_address_among_public_ones_is_refused(self, monkeypatch):
        import httpx
        self._dns(monkeypatch, {"mixed.example": ["93.184.216.34", "10.0.0.1"]})
        seen = self._serve(monkeypatch, lambda r: httpx.Response(200, text="<html></html>"))
        with pytest.raises(sources.InvalidUrl):
            sources.fetch_page("https://mixed.example/")
        assert seen == []

    def test_a_redirect_into_the_lan_is_refused(self, monkeypatch):
        import httpx
        self._dns(monkeypatch, {"public.example": ["93.184.216.34"], "192.168.1.20": ["192.168.1.20"]})

        def handler(request):
            if request.url.host == "public.example":
                return httpx.Response(302, headers={"location": "http://192.168.1.20/admin"})
            return httpx.Response(200, text="secret")
        seen = self._serve(monkeypatch, handler)
        with pytest.raises(sources.InvalidUrl):
            sources.fetch_page("https://public.example/post")
        assert seen == ["https://public.example/post"]

    def test_a_public_redirect_is_followed(self, monkeypatch):
        import httpx
        self._dns(monkeypatch, {"a.example": ["93.184.216.34"], "b.example": ["93.184.216.35"]})

        def handler(request):
            if request.url.host == "a.example":
                return httpx.Response(301, headers={"location": "https://b.example/real"})
            return httpx.Response(200, text="<p>the piece</p>", headers={"content-type": "text/html"})
        self._serve(monkeypatch, handler)
        assert sources.fetch_page("https://a.example/short") == "<p>the piece</p>"

    def test_endless_redirects_stop(self, monkeypatch):
        import httpx
        self._dns(monkeypatch, {"a.example": ["93.184.216.34"]})
        self._serve(monkeypatch, lambda r: httpx.Response(302, headers={"location": "/again"}))
        with pytest.raises(sources.SourceError, match="redirected"):
            sources.fetch_page("https://a.example/")

    def test_a_huge_page_is_not_read_into_memory(self, monkeypatch):
        import httpx
        self._dns(monkeypatch, {"big.example": ["93.184.216.34"]})

        def chunks():
            for _ in range(5):
                yield b"x" * (1024 * 1024)
        self._serve(monkeypatch, lambda r: httpx.Response(
            200, headers={"content-type": "text/html"}, content=chunks()))
        with pytest.raises(sources.SourceError, match="too large"):
            sources.fetch_page("https://big.example/")

    def test_a_file_that_is_not_a_page_is_refused(self, monkeypatch):
        import httpx
        self._dns(monkeypatch, {"files.example": ["93.184.216.34"]})
        self._serve(monkeypatch, lambda r: httpx.Response(
            200, headers={"content-type": "application/octet-stream"}, content=b"\0" * 10))
        with pytest.raises(sources.SourceError, match="not a page"):
            sources.fetch_page("https://files.example/disk.img")


class TestArticleParsing:
    def test_the_publisher_is_stripped_from_the_title(self, monkeypatch):
        """Every publisher appends its own name to every title, and it is
        already the venue — "… | Frontier Enterprise" twice on one row reads as
        a bug."""
        html = "<html><body><article><p>" + ("Some real body text. " * 40) + "</p></article></body></html>"

        class Meta:
            title = "Why agentic AI exposes endpoint security gaps | Frontier Enterprise"
            sitename = "Frontier Enterprise"
            date = "2026-08-20"

        import trafilatura
        monkeypatch.setattr(trafilatura, "extract", lambda *a, **k: "Some real body text.")
        monkeypatch.setattr(trafilatura, "extract_metadata", lambda *a, **k: Meta())
        monkeypatch.setattr(sources, "fetch_page", lambda url: html)

        found = sources.read("https://www.frontier-enterprise.com/x/")
        assert found["title"] == "Why agentic AI exposes endpoint security gaps"
        assert found["venue"] == "Frontier Enterprise"

    def test_a_full_date_is_narrowed_to_what_the_schema_holds(self, monkeypatch):
        """`talks.happened_on` is YYYY or YYYY-MM and a CHECK constraint
        refuses anything else, so a YYYY-MM-DD from trafilatura would be
        rejected at insert with a message about a database."""
        class Meta:
            title = "A piece"
            sitename = "Somewhere"
            date = "2026-08-20"

        import trafilatura
        monkeypatch.setattr(trafilatura, "extract", lambda *a, **k: "Body.")
        monkeypatch.setattr(trafilatura, "extract_metadata", lambda *a, **k: Meta())
        monkeypatch.setattr(sources, "fetch_page", lambda url: "<html></html>")

        assert sources.read("https://example.com/x")["happened_on"] == "2026-08"

    def test_a_page_with_no_extractable_text_says_so(self, monkeypatch):
        """Rather than returning an empty body that reads as a broken
        extractor. Some sites render everything client-side, and pasting the
        text still works."""
        class Meta:
            title = "A piece"
            sitename = "Somewhere"
            date = ""

        import trafilatura
        monkeypatch.setattr(trafilatura, "extract", lambda *a, **k: None)
        monkeypatch.setattr(trafilatura, "extract_metadata", lambda *a, **k: Meta())
        monkeypatch.setattr(sources, "fetch_page", lambda url: "<html></html>")

        found = sources.read("https://example.com/x")
        assert found["text"] == ""
        assert "client-side" in found["note"]


class TestYouTubeIsHonestAboutWhatItCannotGive:
    def test_metadata_comes_back_and_the_body_does_not(self, monkeypatch):
        """The limit worth designing for rather than around: most recorded
        interviews are video, the useful content is the speaking, and oEmbed
        carries none of it. Saying so beats an empty extraction that looks like
        the model failed."""
        monkeypatch.setattr(sources.httpx, "get", lambda *a, **k: type("R", (), {
            "status_code": 200,
            "raise_for_status": lambda self: None,
            "json": lambda self: {"title": "What Defense Can Teach",
                                  "author_name": "miss cyberpenny by Jane Lo"},
        })())

        found = sources.read("https://www.youtube.com/watch?v=2qSU0gwD13s")
        assert found["title"] == "What Defense Can Teach"
        assert found["venue"] == "miss cyberpenny by Jane Lo"
        assert found["kind"] == "interview"
        assert found["text"] == ""
        assert "no transcript" in found["note"]

    def test_a_timestamped_link_says_where_the_segment_is(self, monkeypatch):
        monkeypatch.setattr(sources.httpx, "get", lambda *a, **k: type("R", (), {
            "status_code": 200,
            "raise_for_status": lambda self: None,
            "json": lambda self: {"title": "A long stream", "author_name": "A podcast"},
        })())

        found = sources.read("https://www.youtube.com/live/8tNqaBzr7YY?t=7435s")
        assert found["starts_at"] == "2:03:55"
        assert "2:03:55" in found["note"]

    def test_a_failure_is_a_source_error_not_a_crash(self, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("no network")
        monkeypatch.setattr(sources.httpx, "get", boom)

        with pytest.raises(sources.SourceError, match="did not answer"):
            sources.read("https://www.youtube.com/watch?v=abc")


class TestChromeIsNotContent:
    """The dangerous case, and the one a real link found.

    A PathFactory content hub returned 965 characters that were eight *other*
    items' headlines — "Case Study: McDonald's Customer Story", "Report:
    Gartner Magic Quadrant". It is well-formed text of about the right size, so
    nothing downstream can tell it from an article, and the fact extractor
    would happily turn it into achievements belonging to strangers.
    """

    HUB = ("Read More\n8 results found\nFeatured\n"
           "Opening Remarks by Satyen Desai, Regional Vice President, ASEAN, Northwind\n"
           "Featured\nExecutive Keynote by Alex Rivera, Global Field Architect, Northwind\n"
           "Featured\nClosing Remarks by Junya Saito, Vice President, APAC, Northwind\n"
           "Featured\nCase Study: McDonald's Customer Story\n"
           "Featured\nEbook: Northwind Atlas- AI that acts\n")

    def test_a_content_hub_is_recognized(self):
        assert sources.looks_like_chrome(self.HUB)

    def test_a_real_article_is_not(self):
        article = ("Northwind sees the central security problem of the agentic AI era as one "
                   "of visibility and speed. Enterprises cannot defend what they cannot "
                   "see, and they cannot match machine-speed attacks with delayed, "
                   "fragmented decisions. " * 8)
        assert not sources.looks_like_chrome(article)

    def test_a_stack_of_headings_is_caught_however_long_it_is(self):
        """Length alone is not enough — a big enough hub passes a size check
        while still being a list of other people's titles."""
        long_listing = "\n".join(["Featured", "A short headline here"] * 60)
        assert len(long_listing) > sources.MIN_ARTICLE_CHARS
        assert sources.looks_like_chrome(long_listing)

    def test_chrome_is_withheld_rather_than_passed_on(self, monkeypatch):
        class Meta:
            title = "Executive Keynote by Alex Rivera, Global Field Architect, Northwind"
            sitename = "explore.northwind.com"
            date = "2026-01-15"

        import trafilatura
        monkeypatch.setattr(trafilatura, "extract", lambda *a, **k: TestChromeIsNotContent.HUB)
        monkeypatch.setattr(trafilatura, "extract_metadata", lambda *a, **k: Meta())
        monkeypatch.setattr(sources, "fetch_page", lambda url: "<html></html>")

        found = sources.read("https://explore.northwind.com/c/sg-connections-keynote")
        assert found["text"] == "", "navigation reached the fact extractor"
        assert "navigation" in found["note"]
        # The half that is still worth having.
        assert "Executive Keynote" in found["title"]


class TestReadingWhatTheTitleSays:
    @pytest.mark.parametrize("title,expected", [
        ("Executive Keynote by Alex Rivera, Global Field Architect, Northwind", "keynote"),
        ("Panel: What Defense Can Teach About Cybersecurity", "panel"),
        ("Workshop: Building an Autonomous Endpoint Practice", "workshop"),
        ("The Asia Tech Podcast, Episode 400", "podcast"),
        ("In conversation with Alex Rivera", "interview"),
        ("Why agentic AI exposes endpoint security gaps", "article"),
    ])
    def test_the_kind_comes_from_the_title(self, title, expected):
        """Filing "Executive Keynote by…" as an article because it arrived over
        HTTP would be the tool ignoring what it was told."""
        assert sources.kind_from(title) == expected

    def test_youtube_still_defaults_to_interview(self, monkeypatch):
        monkeypatch.setattr(sources.httpx, "get", lambda *a, **k: type("R", (), {
            "status_code": 200, "raise_for_status": lambda self: None,
            "json": lambda self: {"title": "A chat", "author_name": "A channel"}})())
        assert sources.read("https://www.youtube.com/watch?v=abc")["kind"] == "interview"


class TestVenueFromHostname:
    @pytest.mark.parametrize("host,expected", [
        ("explore.northwind.com", "Northwind"),
        ("www.frontier-enterprise.com", "Frontier Enterprise"),
        ("go.acme.co.uk", "Acme"),
        ("northwind.com", "Northwind"),
    ])
    def test_a_readable_name_comes_out(self, host, expected):
        """trafilatura falls back to the domain, so a content hub comes back as
        "explore.northwind.com" — true, and not a venue anybody would write on a
        résumé."""
        assert sources.venue_from_host(host) == expected

    def test_a_real_publisher_name_is_left_alone(self, monkeypatch):
        class Meta:
            title = "A piece"
            sitename = "Frontier Enterprise"
            date = ""

        import trafilatura
        monkeypatch.setattr(trafilatura, "extract", lambda *a, **k: "Real body. " * 200)
        monkeypatch.setattr(trafilatura, "extract_metadata", lambda *a, **k: Meta())
        monkeypatch.setattr(sources, "fetch_page", lambda url: "<html></html>")

        assert sources.read("https://www.frontier-enterprise.com/x")["venue"] == "Frontier Enterprise"
