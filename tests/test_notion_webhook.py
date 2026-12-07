"""The Notion webhook: the one public path, so every refusal is tested."""

import hashlib
import hmac
import json
import os
import stat

import pytest

from core import mirror, notion_webhook
from core.access import EXEMPT_PATHS, GATED_PREFIXES

TOKEN = "secret_abc123"
PAGE = "11111111-2222-3333-4444-555555555555"


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))


def sign(raw, token=TOKEN):
    return "sha256=" + hmac.new(token.encode(), raw, hashlib.sha256).hexdigest()


def event(kind="page.properties_updated", entity_type="page", entity_id=PAGE):
    return json.dumps({"id": "e1", "type": kind, "timestamp": "2026-10-22T20:00:00.000Z",
                       "entity": {"id": entity_id, "type": entity_type}, "data": {}}).encode()


def offer(token=TOKEN):
    return notion_webhook.handle(json.dumps({"verification_token": token}).encode(), None)


def verify():
    """The owner opens the setup window on the server, then Notion sends its token."""
    if not notion_webhook.stored_token():
        notion_webhook.expect()
    return offer()


def hints():
    conn = mirror.connect()
    try:
        return [r["page_id"] for r in conn.execute("SELECT page_id FROM hints")]
    finally:
        conn.close()


def test_the_verification_token_is_kept_readable_by_its_owner_only():
    assert verify()["status"] == 200
    assert notion_webhook.stored_token() == TOKEN
    mode = stat.S_IMODE(os.stat(notion_webhook.token_path()).st_mode)
    assert mode == 0o600


def test_a_resent_identical_token_is_fine_and_a_different_one_is_refused():
    verify()
    assert verify()["status"] == 200
    notion_webhook.expect()                              # even with a window open again
    other = offer("secret_mine")
    assert other["status"] == 409
    assert notion_webhook.stored_token() == TOKEN


def test_a_signed_page_event_queues_its_page_and_nothing_else():
    verify()
    raw = event()
    out = notion_webhook.handle(raw, sign(raw))
    assert out == {"status": 200, "body": {"ok": True, "queued": 1}}
    assert hints() == [PAGE]


@pytest.mark.parametrize("signature", [None, "", "sha256=00", "sha256=" + "0" * 64])
def test_a_missing_or_wrong_signature_is_refused(signature):
    verify()
    assert notion_webhook.handle(event(), signature)["status"] == 401
    assert hints() == []


@pytest.mark.parametrize("signature", ["sha256=\xe9", "sha256=" + "\xff" * 64, "\u00e9t\u00e9"])
def test_a_non_ascii_signature_is_a_quiet_401_not_a_500(signature):
    """review Nov 15 F8: compare_digest raised TypeError on a non-ASCII str."""
    verify()
    assert notion_webhook.handle(event(), signature)["status"] == 401


def test_a_non_ascii_verification_token_is_refused_not_raised():
    verify()
    notion_webhook.expect()
    assert offer("secret_\u00e9")["status"] == 409


def test_signed_with_another_key_is_refused():
    verify()
    raw = event()
    assert notion_webhook.handle(raw, sign(raw, "secret_guess"))["status"] == 401


def test_before_verification_no_event_is_accepted():
    raw = event()
    assert notion_webhook.handle(raw, sign(raw))["status"] == 401


def test_the_signature_covers_the_exact_bytes():
    verify()
    raw = event()
    tampered = raw.replace(b"properties_updated", b"content_updated")
    assert notion_webhook.handle(tampered, sign(raw))["status"] == 401


def test_events_about_things_other_than_pages_queue_nothing():
    verify()
    raw = event(kind="data_source.schema_updated", entity_type="data_source")
    assert notion_webhook.handle(raw, sign(raw))["body"]["queued"] == 0


@pytest.mark.parametrize("raw,status", [
    (b"not json", 400),
    (b"[1, 2]", 400),
    (b"x" * (notion_webhook.MAX_BODY + 1), 413),
    (json.dumps({"verification_token": ""}).encode(), 400),
    (json.dumps({"verification_token": 7}).encode(), 400),
])
def test_malformed_bodies_are_refused(raw, status):
    assert notion_webhook.handle(raw, None)["status"] == status


def test_the_gate_exempts_this_one_hook_path_and_judges_the_rest():
    assert "/hooks/" in GATED_PREFIXES
    hooks = [p for p in EXEMPT_PATHS if p.startswith("/hooks/")]
    assert hooks == ["/hooks/notion"]


class TestTheSetupWindow:
    """2026-11-14 review: the first token anyone posted while none was stored became the secret. Now a
    token is kept only inside a window the owner opens on the server, and the window closes on arrival."""

    def test_an_unsolicited_token_is_refused_and_nothing_is_kept(self):
        assert offer("secret_planted")["status"] == 403
        assert notion_webhook.stored_token() is None and notion_webhook.state() == "off"
        assert not os.path.exists(notion_webhook.token_path())

    def test_a_planted_token_cannot_sign_events_later(self):
        offer("secret_planted")
        raw = event()
        assert notion_webhook.handle(raw, sign(raw, "secret_planted"))["status"] == 401
        assert hints() == []

    def test_inside_the_window_the_first_token_is_kept_and_the_window_closes(self):
        notion_webhook.expect()
        assert notion_webhook.state() == "waiting"
        assert offer()["status"] == 200 and notion_webhook.stored_token() == TOKEN
        assert notion_webhook.state() == "set up" and not notion_webhook.expecting()
        assert not os.path.exists(notion_webhook.expect_path())

    def test_the_window_expires(self, monkeypatch):
        from datetime import timedelta
        notion_webhook.expect(minutes=15)
        later = notion_webhook._now() + timedelta(minutes=16)
        monkeypatch.setattr(notion_webhook, "_now", lambda: later)
        assert notion_webhook.expecting() is False
        assert offer()["status"] == 403 and notion_webhook.stored_token() is None

    def test_the_window_file_is_the_owners_alone(self):
        notion_webhook.expect()
        assert stat.S_IMODE(os.stat(notion_webhook.expect_path()).st_mode) == 0o600

    @pytest.mark.parametrize("body", ['{"until": "nope"}', '[]', '{"until": "2099-01-01T00:00:00"}', "not json"])
    def test_a_damaged_window_file_is_a_closed_window(self, body):
        os.makedirs(os.path.dirname(notion_webhook.expect_path()), exist_ok=True)
        with open(notion_webhook.expect_path(), "w") as handle:
            handle.write(body)
        assert notion_webhook.expecting() is False

    def test_the_command_line_opens_it_once_and_never_over_a_kept_token(self, capsys):
        assert notion_webhook.main(["expect"]) == 0 and notion_webhook.expecting()
        assert TOKEN not in capsys.readouterr().out
        offer()
        assert notion_webhook.main(["expect"]) == 1 and not notion_webhook.expecting()
        assert notion_webhook.main(["expect", "999"]) in (1, 2)
        assert notion_webhook.main(["status"]) == 0 and capsys.readouterr().out.strip().endswith("set up")
        assert notion_webhook.main([]) == 2

    def test_no_route_opens_the_window(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parents[1]
        callers = [str(p.relative_to(root)) for p in list((root / "server").rglob("*.py")) + list((root / "core").rglob("*.py"))
                   if "tests" not in p.parts and "notion_webhook.expect(" in p.read_text(encoding="utf-8")]
        assert callers == []
