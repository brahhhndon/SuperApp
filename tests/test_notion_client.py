"""core.notion's pacing and retries (phase 2.1, docs/ARCHITECTURE.md).

One queue for every Notion request in the process, and retries that cannot
make two of something.
"""

from __future__ import annotations

import httpx
import pytest

from core import notion


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.slept.append(round(s, 3))
        self.now += s


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(notion.time, "sleep", lambda s: None)


def client(handler, pacer=None):
    return notion.Client("secret_test", http=httpx.Client(transport=httpx.MockTransport(handler)), pacer=pacer)


class TestPacer:
    def test_spaces_requests_at_the_rate_across_callers(self):
        fake = FakeClock()
        pacer = notion.Pacer(rate=2.5, clock=fake.clock, sleep=fake.sleep)
        for _ in range(4):
            pacer.wait()
        assert fake.slept == [0.4, 0.4, 0.4]

    def test_a_429_holds_everyone_back(self):
        fake = FakeClock()
        pacer = notion.Pacer(rate=2.5, clock=fake.clock, sleep=fake.sleep)
        pacer.wait()
        pacer.hold(5)
        pacer.wait()
        assert fake.slept == [5.0]

    def test_real_clients_share_the_process_pacer_and_test_clients_do_not(self, monkeypatch):
        monkeypatch.setenv("NOTION_TOKEN", "secret_test")
        assert notion.Client()._pacer is notion.PACER
        assert client(lambda r: httpx.Response(200, json={}))._pacer is None


class TestRetryAfter:
    def test_header_body_cap_and_default(self):
        assert notion.retry_after(httpx.Response(429, headers={"Retry-After": "3"})) == 3
        assert notion.retry_after(httpx.Response(429, json={"additional_data": {"retry_after": 7}})) == 7
        assert notion.retry_after(httpx.Response(429, headers={"Retry-After": "600"})) == notion.RETRY_AFTER_CAP
        assert notion.retry_after(httpx.Response(429)) == 1.0

    def test_a_paced_client_backs_off_through_the_pacer(self):
        fake = FakeClock()
        pacer = notion.Pacer(rate=1000, clock=fake.clock, sleep=fake.sleep)
        answers = iter([httpx.Response(429, headers={"Retry-After": "4"}), httpx.Response(200, json={"ok": 1})])
        assert client(lambda r: next(answers), pacer=pacer).page("p")["ok"] == 1
        assert 4.0 in fake.slept

    def test_a_529_is_waited_out_too_even_for_a_create(self):
        answers = iter([httpx.Response(529, headers={"Retry-After": "2"}), httpx.Response(200, json={"id": "new"})])
        assert client(lambda r: next(answers))._call("POST", "/pages", "the database ds", json={})["id"] == "new"

    def test_gives_up_once_the_total_wait_would_pass_the_cap(self):
        calls = []

        def handler(request):
            calls.append(1)
            return httpx.Response(429, headers={"Retry-After": "45"})

        with pytest.raises(notion.NotionError) as err:
            client(handler).page("p")
        assert err.value.status == 429
        assert len(calls) == 2           # waited 45 once; another 45 would pass 60


class TestFiveHundreds:
    def test_a_read_is_retried(self):
        answers = iter([httpx.Response(503), httpx.Response(200, json={"results": [], "has_more": False})])
        assert list(client(lambda r: next(answers)).query("ds")) == []

    def test_a_create_is_never_sent_twice(self):
        calls = []

        def handler(request):
            calls.append(request.method)
            return httpx.Response(503)

        with pytest.raises(notion.NotionError) as err:
            client(handler)._call("POST", "/pages", "the database ds", json={})
        assert calls == ["POST"]
        assert "may or may not" in str(err.value)

    def test_an_update_rereads_the_page_then_sends_the_same_values_again(self):
        seen = []
        answers = iter([httpx.Response(503), httpx.Response(200, json={"id": "p"}), httpx.Response(200, json={"id": "p"})])

        def handler(request):
            seen.append(request.method)
            return next(answers)

        client(handler)._call("PATCH", "/pages/p", "the page p", json={"properties": {}})
        assert seen == ["PATCH", "GET", "PATCH"]

    def test_an_update_to_a_trashed_page_is_not_retried(self):
        answers = iter([httpx.Response(503), httpx.Response(200, json={"id": "p", "in_trash": True})])
        with pytest.raises(notion.NotionError):
            client(lambda r: next(answers))._call("PATCH", "/pages/p", "the page p", json={})

    def test_a_page_still_in_the_trash_is_asked_for_again(self):
        """A restored recipe: reading the page back in the trash was taken for "gone" (review Dec 24)."""
        import json

        sent = []
        answers = iter([httpx.Response(503), httpx.Response(200, json={"id": "p", "in_trash": True}),
                        httpx.Response(200, json={"id": "p", "in_trash": False})])

        def handler(request):
            sent.append((request.method, json.loads(request.content or b"null")))
            return next(answers)

        client(handler).update_page("p", in_trash=False)
        assert [m for m, _ in sent] == ["PATCH", "GET", "PATCH"] and sent[0] == sent[2]

    def test_kinds(self):
        assert notion._kind("GET", "/pages/x") == "read"
        assert notion._kind("POST", "/data_sources/x/query") == "read"
        assert notion._kind("POST", "/search") == "read"
        assert notion._kind("PATCH", "/pages/x") == "update"
        assert notion._kind("POST", "/pages") == "write"
        assert notion._kind("PATCH", "/blocks/x/children") == "write"
        assert notion._kind("DELETE", "/blocks/x") == "write"


class TestReplaceChildren:
    def test_a_failed_append_leaves_the_old_body(self):
        """review Nov 15 F13: the old blocks were deleted before the append, so a
        refused append left the page empty."""
        deleted = []

        def handler(request):
            if request.method == "GET":
                return httpx.Response(200, json={"results": [{"id": "old1"}, {"id": "old2"}], "has_more": False})
            if request.method == "PATCH":
                return httpx.Response(400, json={"code": "validation_error", "message": "bad block"})
            deleted.append(request.url.path)
            return httpx.Response(200, json={})

        with pytest.raises(notion.NotionError):
            client(handler).replace_children("page", [{"type": "paragraph"}])
        assert deleted == []

    def test_the_new_body_goes_in_then_the_old_comes_out(self):
        order = []

        def handler(request):
            if request.method == "GET":
                return httpx.Response(200, json={"results": [{"id": "old1"}], "has_more": False})
            order.append(request.method)
            return httpx.Response(200, json={})

        assert client(handler).replace_children("page", [{"type": "paragraph"}]) == 1
        assert order == ["PATCH", "DELETE"]



class TestAQueryThatDidNotComeBackWhole:
    """A sync reads a row that is not in the list as one deleted in Notion."""

    @pytest.mark.parametrize("second", [
        httpx.Response(200, text="<html>maintenance</html>"),
        httpx.Response(200, json={"results": [{"object": "page", "id": "b"}], "has_more": True, "next_cursor": None}),
    ])
    def test_is_an_error_not_a_short_list(self, second):
        first = httpx.Response(200, json={"results": [{"object": "page", "id": "a"}], "has_more": True, "next_cursor": "c"})
        answers = iter([first, second])
        with pytest.raises(notion.NotionError, match="incomplete"):
            list(client(lambda r: next(answers)).query("ds"))


class TestWhatIsSent:
    def bodies(self, run):
        import json

        out = []

        def handler(request):
            out.append((request.method, json.loads(request.content or b"null")))
            return httpx.Response(200, json={"id": "p", "results": [], "has_more": False})

        run(client(handler))
        return out

    def test_a_query_asks_for_the_oldest_first_and_the_archive_only_when_told(self):
        """Notion promises no order; the first of two pages with one App id has to be the original."""
        oldest = [{"timestamp": "created_time", "direction": "ascending"}]
        (_, plain), = self.bodies(lambda c: list(c.query("ds")))
        (_, whole), = self.bodies(lambda c: list(c.query("ds", archived=True)))
        assert plain["sorts"] == whole["sorts"] == oldest
        assert "archive_status" not in plain and whole["archive_status"] == "all"

    def test_a_long_text_goes_in_pieces_and_whole(self):
        pieces = [p["text"]["content"] for p in notion.rich("x" * 4500)]
        assert [len(p) for p in pieces] == [2000, 2000, 500]

    def test_a_long_page_goes_a_hundred_blocks_at_a_time(self):
        blocks = [{"n": i} for i in range(250)]
        sent = self.bodies(lambda c: c.create_page("ds", {}, blocks))
        assert [len(b["children"]) for _, b in sent] == [100, 100, 50]
        assert [x for _, b in sent for x in b["children"]] == blocks

    def test_appending_loses_none(self):
        blocks = [{"n": i} for i in range(201)]
        sent = self.bodies(lambda c: c.append_children("p", blocks))
        assert [x for _, b in sent for x in b["children"]] == blocks
