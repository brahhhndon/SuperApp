"""Face ID for private purchases: a passkey, checked by the real `webauthn`.

`Phone` is a software authenticator. It makes a P-256 key and answers a
challenge the way a phone's platform authenticator does (WebAuthn Level 2:
authenticator data, a "none" attestation in CBOR, an ECDSA signature over the
authenticator data and the hash of the client data), so the server's checks
run against real bytes. Nothing in passkeys.py is stubbed.

What each test guards, in the words of the decision: a private purchase's shop
shows only after Face ID; the check cannot be skipped, replayed, made by
another site or made without Face ID; and once it is set up, turning it off or
adding another device takes Face ID first.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI
from fastapi.testclient import TestClient
from webauthn.helpers import bytes_to_base64url

from apps.money import passkeys, sorting
from apps.money.routes import api_router
from apps.money.tests.conftest import add_account, add_login, insert, plaid_tx

ORIGIN = "https://money.example"
HOST = "money.example"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 27_0 like Mac OS X) AppleWebKit/605.1.15"

UP, UV, AT = 0x01, 0x04, 0x40


class Phone:
    """A platform authenticator with one passkey."""

    def __init__(self, uv: bool = True):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(16)
        self.uv = uv
        self.count = 0

    def _cose(self) -> bytes:
        nums = self.key.public_key().public_numbers()
        return cbor2.dumps({1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")})

    def _flags(self, extra: int = 0) -> bytes:
        return bytes([UP | (UV if self.uv else 0) | extra])

    @staticmethod
    def _client_data(kind: str, options: dict, origin: str) -> bytes:
        return json.dumps({"type": kind, "challenge": options["challenge"], "origin": origin,
                           "crossOrigin": False}).encode()

    def create(self, options: dict, origin: str = ORIGIN) -> dict:
        rp_hash = hashlib.sha256(options["rp"]["id"].encode()).digest()
        auth_data = (rp_hash + self._flags(AT) + self.count.to_bytes(4, "big") + bytes(16)
                     + len(self.cred_id).to_bytes(2, "big") + self.cred_id + self._cose())
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        cid = bytes_to_base64url(self.cred_id)
        return {"id": cid, "rawId": cid, "type": "public-key",
                "response": {"clientDataJSON": bytes_to_base64url(self._client_data("webauthn.create", options, origin)),
                             "attestationObject": bytes_to_base64url(attestation), "transports": ["internal", "hybrid"]}}

    def get(self, options: dict, origin: str = ORIGIN, rp_id: str = None) -> dict:
        self.count += 1
        rp_hash = hashlib.sha256((rp_id or options["rpId"]).encode()).digest()
        auth_data = rp_hash + self._flags() + self.count.to_bytes(4, "big")
        client_data = self._client_data("webauthn.get", options, origin)
        signature = self.key.sign(auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
        cid = bytes_to_base64url(self.cred_id)
        return {"id": cid, "rawId": cid, "type": "public-key",
                "response": {"clientDataJSON": bytes_to_base64url(client_data),
                             "authenticatorData": bytes_to_base64url(auth_data),
                             "signature": bytes_to_base64url(signature), "userHandle": None}}


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api_router, prefix="/api/money")
    return TestClient(app, headers={"Origin": ORIGIN, "User-Agent": IPHONE})


@pytest.fixture
def secret(conn):
    login = add_login(conn, "American Express")
    card = add_account(conn, login, "amex", "credit", "credit card", current=900, name="Amex")
    (tx,) = insert(conn, plaid_tx(card, 240.0, "2026-10-28", merchant="Catbird"))
    sorting.sort_new(conn, [tx], claude=False)
    conn.execute("UPDATE transactions SET private=1, private_label='Christmas present', private_source='you' "
                 "WHERE id=?", (tx,))
    conn.execute("INSERT INTO private_shops (merchant_key, label) VALUES "
                 "((SELECT merchant_key FROM transactions WHERE id=?), 'Christmas present')", (tx,))
    conn.commit()
    return tx


def _begin(client, **body):
    response = client.post("/api/money/face-id/begin", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _set_up(client, phone):
    begun = _begin(client)
    assert begun["mode"] == "setup"
    response = client.post("/api/money/face-id/register", json={"credential": phone.create(begun["options"])})
    assert response.status_code == 200, response.text
    return response.json()["token"]


def _unlock(client, phone, **kw):
    begun = _begin(client)
    assert begun["mode"] == "unlock"
    return client.post("/api/money/face-id/unlock", json={"credential": phone.get(begun["options"], **kw)})


def _shop(client, tx, token=None):
    headers = {passkeys.HEADER: token} if token else {}
    return client.get("/api/money/transactions/{}/unlocked".format(tx), headers=headers)


class TestSettingUp:
    def test_the_first_passkey_turns_it_on_and_unlocks(self, client, secret):
        assert _shop(client, secret).status_code == 423
        begun = _begin(client)
        options = begun["options"]
        assert options["rp"]["id"] == HOST
        assert options["authenticatorSelection"]["userVerification"] == "required"
        assert options["authenticatorSelection"]["authenticatorAttachment"] == "platform"
        token = client.post("/api/money/face-id/register",
                            json={"credential": Phone().create(options)}).json()["token"]
        body = _shop(client, secret, token).json()
        assert body["merchant_name"] == "Catbird"
        devices = client.get("/api/money/face-id").json()
        assert devices["on"] is True and [d["name"] for d in devices["devices"]] == ["iPhone"]
        assert devices["devices"][0]["rp_id"] == HOST

    def test_a_second_passkey_needs_face_id_from_the_first(self, client):
        phone = Phone()
        token = _set_up(client, phone)
        mac = Phone()
        begun = _begin(client, add=True)
        assert begun["mode"] == "setup"
        assert [c["id"] for c in begun["options"]["excludeCredentials"]] == [bytes_to_base64url(phone.cred_id)]
        refused = client.post("/api/money/face-id/register", json={"credential": mac.create(begun["options"])})
        assert refused.status_code == 423
        begun = _begin(client, add=True)
        added = client.post("/api/money/face-id/register", json={"credential": mac.create(begun["options"])},
                            headers={passkeys.HEADER: token})
        assert added.status_code == 200, added.text
        assert len(client.get("/api/money/face-id").json()["devices"]) == 2

    def test_a_device_that_skips_face_id_is_refused_and_told_why(self, client):
        """Bitwarden's extension, for one, may answer without verification."""
        begun = _begin(client)
        response = client.post("/api/money/face-id/register", json={"credential": Phone(uv=False).create(begun["options"])})
        assert response.status_code == 400
        assert response.json()["detail"] == passkeys.NO_VERIFICATION
        assert client.get("/api/money/face-id").json()["devices"] == []


class TestUnlocking:
    def test_face_id_shows_the_shop_and_the_private_list(self, client, secret):
        phone = Phone()
        _set_up(client, phone)
        response = _unlock(client, phone)
        assert response.status_code == 200, response.text
        token = response.json()["token"]
        assert _shop(client, secret, token).json()["merchant_name"] == "Catbird"
        locked = client.get("/api/money/private-shops").json()
        assert locked["locked"] is True and locked["items"] == []
        named = client.get("/api/money/private-shops", headers={passkeys.HEADER: token}).json()
        assert named["locked"] is False and named["items"][0]["shop"] == "Catbird"

    def test_the_laptop_is_offered_the_phone(self, client):
        """Windows Hello can't read iCloud Keychain; the laptop reaches the
        iPhone's passkey by QR code ("hybrid"), offered only when listed."""
        phone = Phone()
        begun = _begin(client)
        credential = phone.create(begun["options"])
        credential["response"]["transports"] = ["internal"]
        client.post("/api/money/face-id/register", json={"credential": credential})
        windows = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/142.0 Safari/537.36"
        begun = client.post("/api/money/face-id/begin", json={}, headers={"User-Agent": windows}).json()
        assert begun["mode"] == "unlock"
        assert begun["options"]["allowCredentials"][0]["transports"] == ["internal", "hybrid"]

    def test_a_windows_hello_passkey_is_named_for_the_laptop(self, client):
        token = _set_up(client, Phone())
        windows = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/142.0 Safari/537.36"
        begun = client.post("/api/money/face-id/begin", json={"add": True}, headers={"User-Agent": windows}).json()
        added = client.post("/api/money/face-id/register", json={"credential": Phone().create(begun["options"])},
                            headers={passkeys.HEADER: token, "User-Agent": windows})
        assert added.status_code == 200, added.text
        names = [d["name"] for d in client.get("/api/money/face-id").json()["devices"]]
        assert names == ["iPhone", "Windows computer"]

    def test_without_face_id_it_is_refused(self, client, secret):
        phone = Phone()
        _set_up(client, phone)
        phone.uv = False
        response = _unlock(client, phone)
        assert response.status_code == 400 and "token" not in response.json()
        assert response.json()["detail"] == passkeys.NO_VERIFICATION

    def test_a_forged_answer_is_refused_in_words_not_the_librarys(self, client):
        phone = Phone()
        _set_up(client, phone)
        thief = Phone()
        thief.cred_id = phone.cred_id
        response = _unlock(client, thief)
        assert response.status_code == 400 and response.json()["detail"] == passkeys.NOT_CHECKED_OUT

    def test_another_site_cannot_borrow_it(self, client):
        phone = Phone()
        _set_up(client, phone)
        assert _unlock(client, phone, origin="https://money.example.evil").status_code == 400
        assert _unlock(client, phone, rp_id="evil.example").status_code == 400

    def test_another_key_cannot_answer_for_it(self, client):
        phone = Phone()
        _set_up(client, phone)
        thief = Phone()
        thief.cred_id = phone.cred_id
        assert _unlock(client, thief).status_code == 400

    def test_an_answer_cannot_be_replayed(self, client):
        phone = Phone()
        _set_up(client, phone)
        begun = _begin(client)
        answer = phone.get(begun["options"])
        assert client.post("/api/money/face-id/unlock", json={"credential": answer}).status_code == 200
        assert client.post("/api/money/face-id/unlock", json={"credential": answer}).status_code == 400

    def test_two_requests_racing_with_one_answer_get_one_unlock(self, conn):
        """Neon review Nov 22 #31: the challenge was read, then deleted without
        checking the delete took it, so a second request reading before the
        first committed spent the same challenge again. A synced passkey keeps
        its sign count at 0, so the count did not catch it."""
        import threading

        from apps.money import db

        phone = Phone()
        now = datetime.now(timezone.utc)
        begun = passkeys.begin(conn, ORIGIN, now=now)
        passkeys.register(conn, ORIGIN, phone.create(begun["options"]), now=now)
        begun = passkeys.begin(conn, ORIGIN, now=now)
        conn.commit()
        phone.count = -1                       # an iCloud Keychain passkey answers with a count of 0
        answer = phone.get(begun["options"])

        assert passkeys.unlock(conn, ORIGIN, answer, now=now)["token"]   # not committed yet
        second = {}

        def race():
            other = db.connect()                # a second request: its own connection, its own thread
            try:
                second["token"] = passkeys.unlock(other, ORIGIN, answer, now=now)["token"]
            except passkeys.Refused as exc:
                second["refused"] = str(exc)
            finally:
                other.rollback()
                other.close()

        thread = threading.Thread(target=race)
        thread.start()
        thread.join(0.5)                       # it waits on the first request's write lock
        conn.commit()
        thread.join(10)
        assert "refused" in second, second

    def test_a_setup_challenge_cannot_be_spent_on_an_unlock(self, client):
        phone = Phone()
        _set_up(client, phone)
        setup = _begin(client, add=True)["options"]
        answer = phone.get({"challenge": setup["challenge"], "rpId": setup["rp"]["id"]})
        assert client.post("/api/money/face-id/unlock", json={"credential": answer}).status_code == 400

    def test_a_refused_answer_still_uses_up_its_challenge(self, client):
        phone = Phone()
        _set_up(client, phone)
        begun = _begin(client)
        phone.uv = False
        assert client.post("/api/money/face-id/unlock", json={"credential": phone.get(begun["options"])}).status_code == 400
        phone.uv = True
        assert client.post("/api/money/face-id/unlock", json={"credential": phone.get(begun["options"])}).status_code == 400

    def test_a_challenge_lasts_five_minutes(self, conn):
        phone = Phone()
        now = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
        begun = passkeys.begin(conn, ORIGIN, now=now)
        passkeys.register(conn, ORIGIN, phone.create(begun["options"]), now=now)
        begun = passkeys.begin(conn, ORIGIN, now=now)
        with pytest.raises(passkeys.Refused):
            passkeys.unlock(conn, ORIGIN, phone.get(begun["options"]), now=now + timedelta(minutes=6))

    def test_an_unlock_lasts_five_minutes(self, conn):
        now = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)
        token = passkeys.grant(conn, now)["token"]
        assert passkeys.valid(conn, token, now + timedelta(minutes=4, seconds=59))
        assert not passkeys.valid(conn, token, now + timedelta(minutes=5))
        assert not passkeys.valid(conn, "made-up", now)
        assert conn.execute("SELECT COUNT(*) FROM unlocks WHERE token_hash = ?", (token,)).fetchone()[0] == 0


class TestNoWayAround:
    """Ways to see the shop without "Show the shop"."""

    def test_making_it_ordinary_takes_face_id(self, client, secret):
        phone = Phone()
        _set_up(client, phone)
        path = "/api/money/transactions/{}/private".format(secret)
        assert client.delete(path).status_code == 423
        token = _unlock(client, phone).json()["token"]
        assert client.delete(path, headers={passkeys.HEADER: token}).json()["private"] is False

    def test_moving_its_show_date_into_the_past_takes_face_id(self, client, secret):
        _set_up(client, Phone())
        path = "/api/money/transactions/{}/private".format(secret)
        assert client.post(path, json={"label": "Christmas present", "until": "2020-01-01"}).status_code == 423

    def test_making_an_ordinary_purchase_private_needs_nothing(self, client, conn, secret):
        _set_up(client, Phone())
        conn.execute("UPDATE transactions SET private=0 WHERE id=?", (secret,))
        conn.commit()
        path = "/api/money/transactions/{}/private".format(secret)
        assert client.post(path, json={"label": "Birthday"}).json()["private"] is True


class TestTheSwitch:
    def test_turning_it_off_takes_face_id_once_it_is_set_up(self, client, secret):
        phone = Phone()
        _set_up(client, phone)
        assert client.patch("/api/money/settings", json={"face_id": "off"}).status_code == 423
        token = _unlock(client, phone).json()["token"]
        assert client.patch("/api/money/settings", json={"face_id": "off"},
                            headers={passkeys.HEADER: token}).json()["face_id"] == "off"
        assert _shop(client, secret).json()["merchant_name"] == "Catbird"
        assert _begin(client) == {"mode": "off"}

    def test_before_any_passkey_it_turns_off_freely(self, client):
        assert client.patch("/api/money/settings", json={"face_id": "off"}).json()["face_id"] == "off"

    def test_removing_a_device_takes_face_id(self, client):
        phone = Phone()
        token = _set_up(client, phone)
        cid = bytes_to_base64url(phone.cred_id)
        assert client.delete("/api/money/face-id/devices/" + cid).status_code == 423
        assert client.delete("/api/money/face-id/devices/" + cid, headers={passkeys.HEADER: token}).status_code == 200
        assert client.get("/api/money/face-id").json()["devices"] == []


class TestTheAddress:
    @pytest.mark.parametrize("origin", ["http://money.example", "http://100.101.102.103:8090", "", "null",
                                        "https://money.example/path"])
    def test_only_https_is_offered_face_id(self, client, origin):
        response = client.post("/api/money/face-id/begin", json={}, headers={"Origin": origin})
        assert response.status_code == 400

    def test_this_mac_while_developing(self, client):
        begun = client.post("/api/money/face-id/begin", json={}, headers={"Origin": "http://localhost:5173"}).json()
        assert begun["mode"] == "setup" and begun["options"]["rp"]["id"] == "localhost"

    def test_a_passkey_made_at_another_address_is_named(self, client):
        _set_up(client, Phone())
        other = client.post("/api/money/face-id/begin", json={}, headers={"Origin": "https://other.example"}).json()
        # Which devices have it too (2026-11-09), so the screen can say so before the tap.
        assert {k: other[k] for k in ("mode", "hosts")} == {"mode": "elsewhere", "hosts": [HOST]}
        assert [d["name"] for d in other["devices"]] == ["iPhone"]

    def test_forgetting_every_passkey_from_the_server(self, client, conn):
        _set_up(client, Phone())
        assert passkeys.forget_all(conn) == 1
        conn.commit()
        assert _begin(client)["mode"] == "setup"


def test_the_key_material_is_public_only(conn):
    phone = Phone()
    begun = passkeys.begin(conn, ORIGIN)
    passkeys.register(conn, ORIGIN, phone.create(begun["options"]))
    stored = conn.execute("SELECT public_key FROM passkeys").fetchone()["public_key"]
    assert cbor2.loads(stored)[-2] == phone.key.public_key().public_numbers().x.to_bytes(32, "big")
    assert conn.execute("SELECT id FROM passkeys").fetchone()["id"] == bytes_to_base64url(phone.cred_id)
