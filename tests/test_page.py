"""core/page.py: the one way a page somebody else chose is read."""

import gzip
import time
import zlib

import httpx
import pytest

from core import image_url, page

PUBLIC = "93.184.216.34"


class Sent(httpx.SyncByteStream):
    """A body in the pieces it was sent in, and a note of how many were taken."""

    def __init__(self, *chunks):
        self.chunks, self.taken = chunks, 0

    def __iter__(self):
        for chunk in self.chunks:
            self.taken += 1
            yield chunk


@pytest.fixture
def dns(monkeypatch):
    table = {}
    monkeypatch.setattr(page, "_transport", None)         # put back after each test; `read` sets it
    monkeypatch.setattr(image_url, "addresses", lambda host: table.get(host, [PUBLIC]))
    return table


def read(answer, url="https://a.example/x", **options):
    """`answer` is a handler, or a list of replies in turn. Returns (page, requests)."""
    asked = []
    replies = iter(answer) if isinstance(answer, list) else None

    def handler(request):
        asked.append(request)
        return next(replies) if replies else answer(request)

    options = {"max_bytes": 1000, "timeout": 5, **options}
    page._transport = httpx.MockTransport(handler)
    return page.read(url, **options), asked


def moved(to, status=302, **headers):
    return httpx.Response(status, headers={"location": to, **headers})


class TestWhereItGoes:
    @pytest.mark.parametrize("url", ["", "not a url", "file:///etc/passwd", "ftp://a.example/", "http://", "http://[::1",
                                     "https://a.example:notaport/", "https://a.example:99999999/", "http://\x00/"])
    def test_what_is_not_a_web_link(self, dns, url):
        with pytest.raises(page.PageError):
            read(lambda r: pytest.fail("asked"), url=url)

    @pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.5", "192.168.1.20", "172.18.0.3", "169.254.169.254",
                                         "100.101.102.103", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fe80::1%eth0",
                                         "fd00::1", "ff0e::1", "::ffff:127.0.0.1"])
    def test_a_host_inside_is_refused_before_any_request(self, dns, address):
        dns["a.example"] = [PUBLIC, address]
        with pytest.raises(page.NotPublic, match="inside the network"):
            read(lambda r: pytest.fail("asked"))

    def test_the_request_goes_to_the_address_that_was_checked(self, dns):
        got, (request,) = read(lambda r: httpx.Response(200, text="hi"), url="https://a.example:8443/x?b=1")
        assert str(request.url) == "https://{}:8443/x?b=1".format(PUBLIC)
        assert request.headers["host"] == "a.example:8443"
        assert request.extensions["sni_hostname"] == "a.example"
        assert got.url == "https://a.example:8443/x?b=1" and got.text == "hi"

    def test_a_name_with_an_accent_is_asked_as_dns_writes_it(self, dns):
        dns["xn--caf-dma.example"] = ["93.184.216.99"]
        _, (request,) = read(lambda r: httpx.Response(200), url="https://café.example/menú")
        assert request.url.host == "93.184.216.99" and request.headers["host"] == "xn--caf-dma.example"

    def test_a_password_in_the_link_is_not_sent(self, dns):
        _, (request,) = read(lambda r: httpx.Response(200), url="https://me:secret@a.example/")
        assert "authorization" not in request.headers and "secret" not in str(request.url)

    def test_the_next_address_is_tried_when_one_does_not_answer(self, dns):
        dns["a.example"] = ["2606:4700::1111", PUBLIC]

        def handler(request):
            if ":" in request.url.host:
                raise httpx.ConnectError("no route")
            return httpx.Response(200, text="ok")
        got, asked = read(handler)
        assert got.text == "ok" and len(asked) == 2

    def test_a_site_that_never_answers_says_so(self, dns):
        def handler(request):
            raise httpx.ConnectError("no route")
        with pytest.raises(page.PageError, match="could not be read: ConnectError"):
            read(handler)


class TestRedirects:
    def test_a_redirect_is_followed_and_named(self, dns):
        got, asked = read([moved("https://b.example/real"), httpx.Response(200, text="b")])
        assert got.url == "https://b.example/real" and asked[1].headers["host"] == "b.example"

    @pytest.mark.parametrize("to", ["http://inside.example/admin", "file:///etc/passwd", "//inside.example/"])
    @pytest.mark.parametrize("status", page.REDIRECT_CODES)
    def test_a_redirect_inside_or_to_nothing_is_not_followed(self, dns, to, status):
        dns["inside.example"] = ["192.168.1.20"]
        with pytest.raises(page.NotPublic):
            read([moved(to, status)])

    def test_a_redirect_to_nonsense_is_an_error_not_a_crash(self, dns):
        with pytest.raises(page.PageError):
            read([moved("http://[::1")])

    def test_they_stop(self, dns):
        with pytest.raises(page.PageError, match="too many times"):
            read(lambda r: moved("/again"), redirects=2)

    def test_the_caller_can_stop_one_before_it_is_asked(self, dns):
        class Stop(Exception):
            pass

        def refuse(url):
            raise Stop(url)
        with pytest.raises(Stop, match="https://b.example/"):
            read([moved("https://b.example/")], on_redirect=refuse)

    def test_a_cookie_stays_with_the_site_that_set_it(self, dns):
        """Both sites are asked at one address, so the client would send it to either."""
        _, asked = read([moved("/2", **{"set-cookie": "seen=1; Path=/"}), moved("https://b.example/"),
                         httpx.Response(200)])
        assert asked[1].headers.get("cookie") == "seen=1" and "cookie" not in asked[2].headers


class TestHowMuch:
    def test_too_large_is_refused_or_cut(self, dns):
        with pytest.raises(page.TooLarge):
            read(lambda r: httpx.Response(200, content=b"x" * 1001))
        assert len(read(lambda r: httpx.Response(200, content=b"x" * 1000))[0].body) == 1000
        assert len(read(lambda r: httpx.Response(200, content=b"x" * 5000), truncate=True)[0].body) == 1000

    def test_reading_stops_at_the_limit(self, dns):
        body = Sent(*[b"x" * 600] * 50)
        with pytest.raises(page.TooLarge):
            read(lambda r: httpx.Response(200, stream=body))
        assert body.taken == 2

    @pytest.mark.parametrize("name, pack", [
        ("gzip", gzip.compress), ("deflate", zlib.compress), ("deflate", lambda b: zlib.compress(b)[2:-4])])
    def test_a_compressed_page_is_read(self, dns, name, pack):
        packed = pack(b"<p>hello</p>" * 20)
        got, (request,) = read(lambda r: httpx.Response(
            200, headers={"content-encoding": name}, stream=Sent(packed[:7], packed[7:])))
        assert got.text == "<p>hello</p>" * 20
        assert request.headers["accept-encoding"] == "gzip, deflate"

    def test_a_small_reply_that_unpacks_to_a_huge_one_is_stopped_as_it_grows(self, dns):
        import tracemalloc

        packed = gzip.compress(b"\0" * 100_000_000)
        tracemalloc.start()
        try:
            with pytest.raises(page.TooLarge):
                read(lambda r: httpx.Response(200, headers={"content-encoding": "gzip"}, stream=Sent(packed)))
            assert tracemalloc.get_traced_memory()[1] < 5_000_000
        finally:
            tracemalloc.stop()

    @pytest.mark.parametrize("name", ["gzip, gzip", "br", "zstd", "nonsense"])
    def test_compression_it_does_not_read_is_refused(self, dns, name):
        with pytest.raises(page.PageError, match="compressed"):
            read(lambda r: httpx.Response(200, headers={"content-encoding": name}, stream=Sent(b"x")))

    def test_broken_compression_is_a_plain_error(self, dns):
        with pytest.raises(page.PageError, match="broken"):
            read(lambda r: httpx.Response(200, headers={"content-encoding": "gzip"}, stream=Sent(b"not gzip")))

    def test_a_page_that_drips_is_given_up_on(self, dns, monkeypatch):
        clock = iter(range(0, 1000, 10))
        monkeypatch.setattr(page.time, "monotonic", lambda: next(clock))
        body = Sent(*[b"x"] * 50)
        with pytest.raises(page.PageError, match="too long"):
            read(lambda r: httpx.Response(200, stream=body), seconds=40)
        assert body.taken < 10


class TestWhatComesBack:
    def test_only_the_status_when_no_bytes_are_wanted(self, dns):
        body = Sent(b"x")
        got, _ = read(lambda r: httpx.Response(200, headers={"content-encoding": "br"}, stream=body), max_bytes=0)
        assert (got.status, got.body, body.taken) == (200, b"", 0)

    def test_an_error_status_is_an_answer_without_a_body(self, dns):
        got, _ = read(lambda r: httpx.Response(404, text="gone"))
        assert got.status == 404 and got.body == b""
        with pytest.raises(page.PageError, match="answered 404"):
            got.ok()

    def test_only_the_kinds_asked_for(self, dns):
        with pytest.raises(page.PageError, match="application/zip file, not a page"):
            read(lambda r: httpx.Response(200, headers={"content-type": "application/zip"}, content=b"x"),
                 kinds=("text/html",))

    @pytest.mark.parametrize("charset, body, text", [
        ("iso-8859-1", b"caf\xe9", "café"), ("utf-8", "café".encode(), "café"),
        ("no-such-thing", "café".encode(), "café"), ("hex", b"6869", "6869"), ("punycode", b"caf-dma", "caf-dma")])
    def test_the_charset(self, dns, charset, body, text):
        got, _ = read(lambda r: httpx.Response(
            200, headers={"content-type": "text/html; charset=" + charset}, content=body))
        assert got.text == text

    def test_a_slow_charset_is_not_used(self, dns):
        body = b"a" * 100_000 + b"-" + b"b" * 100_000
        got, _ = read(lambda r: httpx.Response(
            200, headers={"content-type": "text/html; charset=punycode"}, content=body), max_bytes=1_000_000)
        began = time.process_time()
        assert len(got.text) == len(body)
        assert time.process_time() - began < 1
