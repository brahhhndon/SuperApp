"""Off-site backup to R2 (#28): signing, encryption, the nightly run, pruning.

No network: R2 is `tests/fake_s3.FakeS3`, an in-memory bucket.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tarfile
from datetime import datetime, timedelta

import pytest

from core import offsite
from core.healthchecks import Skipped
from fake_s3 import FakeS3  # tests/fake_s3.py

KEY = "correct-horse-battery-staple-0123456789"

ALL_SET = {
    "R2_ACCESS_KEY_ID": "AKIDTEST",
    "R2_SECRET_ACCESS_KEY": "secret-not-real",
    "R2_ENDPOINT": "https://acct.r2.cloudflarestorage.com",
    "R2_BUCKET": "backups",
    "BACKUP_ENCRYPTION_KEY": KEY,
}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for name in list(ALL_SET) + ["OFFSITE_BACKUP_ENABLED", "OFFSITE_PREFIX", "OFFSITE_KEEP_DAILY",
                                 "OFFSITE_KEEP_MONTHLY", "BACKUP_CHECK_IGNORE", "BACKUP_MAX_AGE_HOURS"]:
        monkeypatch.delenv(name, raising=False)
    # No live database from another test's environment: the backup check expects a
    # backup of every one that exists (core/restore_drill.py LIVE).
    from core import restore_drill

    for setting, _ in restore_drill.LIVE.values():
        monkeypatch.setenv(setting, str(tmp_path / "absent" / setting))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    env = tmp_path / "host.env"
    # Values that can't occur in hex: the manifest carries sha256 sums, and "abc" turned up inside
    # one on Nov 19 and failed the check below by chance (1.5% per sum, a few runs in a hundred).
    env.write_text("MONEY_TOKEN_KEY=money-secret-value\n# comment\nexport NOTION_TOKEN=notion-secret-value\nEMPTY=\n")
    monkeypatch.setenv("HOST_ENV_PATH", str(env))


def configure(monkeypatch, **extra):
    for name, value in dict(ALL_SET, **extra).items():
        monkeypatch.setenv(name, value)
    return offsite.Config.from_env()


def make_db(path, rows=3):
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    conn.executemany("INSERT INTO t (v) VALUES (?)", [("row %d" % i,) for i in range(rows)])
    conn.commit()
    conn.close()


def make_archive(path, source_dir):
    with tarfile.open(str(path), "w:gz") as archive:
        archive.add(str(source_dir), arcname="digests")


@pytest.fixture
def backups(tmp_path):
    directory = tmp_path / "backups"
    directory.mkdir()
    now = datetime.now()
    stamp = now.strftime("%Y%m%d-%H%M%S")
    old = (now - timedelta(days=1)).strftime("%Y%m%d-%H%M%S")
    make_db(directory / "money-{}.db".format(old), rows=2)
    make_db(directory / "money-{}.db".format(stamp), rows=5)
    make_db(directory / "saved-events-{}.db".format(stamp))
    digests = tmp_path / "digests"
    digests.mkdir()
    (digests / "a.json").write_text("{}")
    make_archive(directory / "digests-{}.tar.gz".format(stamp), digests)
    # Not backups: a release snapshot directory and a stray file.
    (directory / "pre-release-20261111").mkdir()
    (directory / "notes.txt").write_text("x")
    return directory


# ── Signature V4, against AWS's own published examples ───────────────────────
# docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html

AWS_KEY = "AKIAIOSFODNN7EXAMPLE"
AWS_SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
AWS_NOW = datetime(2013, 5, 24, 0, 0, 0)


def _signature(headers):
    return headers["Authorization"].rsplit("Signature=", 1)[1]


def test_sigv4_matches_the_aws_get_object_example():
    headers = offsite.sign("GET", "examplebucket.s3.amazonaws.com", "/test.txt", {},
                           {"Range": "bytes=0-9"}, offsite.EMPTY_SHA256, AWS_KEY, AWS_SECRET,
                           "us-east-1", "s3", AWS_NOW)
    assert _signature(headers) == "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date," in headers["Authorization"]


def test_sigv4_matches_the_aws_list_objects_example():
    headers = offsite.sign("GET", "examplebucket.s3.amazonaws.com", "/", {"max-keys": "2", "prefix": "J"},
                           {}, offsite.EMPTY_SHA256, AWS_KEY, AWS_SECRET, "us-east-1", "s3", AWS_NOW)
    assert _signature(headers) == "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"


def test_sigv4_matches_the_aws_put_object_example():
    import hashlib

    body = b"Welcome to Amazon S3."
    headers = offsite.sign("PUT", "examplebucket.s3.amazonaws.com", "/test%24file.text", {},
                           {"Date": "Fri, 24 May 2013 00:00:00 GMT",
                            "x-amz-storage-class": "REDUCED_REDUNDANCY"},
                           hashlib.sha256(body).hexdigest(), AWS_KEY, AWS_SECRET,
                           "us-east-1", "s3", AWS_NOW)
    assert _signature(headers) == "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"


# ── Encryption ───────────────────────────────────────────────────────────────


def test_encrypt_round_trips_and_the_wrong_key_is_refused():
    blob = offsite.encrypt(b"secret bytes" * 100, KEY)
    assert blob.startswith(b"SAB1") and b"secret bytes" not in blob
    assert offsite.decrypt(blob, KEY) == b"secret bytes" * 100
    with pytest.raises(offsite.DecryptError):
        offsite.decrypt(blob, KEY + "x")


def test_a_tampered_file_is_refused():
    blob = bytearray(offsite.encrypt(b"hello", KEY))
    blob[-1] ^= 1
    with pytest.raises(offsite.DecryptError):
        offsite.decrypt(bytes(blob), KEY)
    with pytest.raises(offsite.DecryptError):
        offsite.decrypt(b"PK\x03\x04 not ours", KEY)


def test_each_encryption_uses_a_fresh_salt_and_nonce():
    assert offsite.encrypt(b"same", KEY)[:32] != offsite.encrypt(b"same", KEY)[:32]


# ── Configuration ────────────────────────────────────────────────────────────


def test_nothing_set_is_not_configured_and_says_which_names():
    status = offsite.status()
    assert status["state"] == "not configured"
    assert "R2_BUCKET is not set" in status["missing"]
    assert "BACKUP_ENCRYPTION_KEY is not set" in status["missing"]


def test_status_never_contains_a_value(monkeypatch):
    configure(monkeypatch)
    text = json.dumps(offsite.status())
    assert offsite.status()["state"] == "configured"
    for value in ALL_SET.values():
        assert value not in text


def test_a_short_key_and_a_plain_http_endpoint_are_refused(monkeypatch):
    config = configure(monkeypatch, BACKUP_ENCRYPTION_KEY="short", R2_ENDPOINT="http://x")
    assert not config.configured
    assert any("shorter than" in p for p in config.problems)
    assert any("https" in p for p in config.problems)


def test_the_job_skips_cleanly_until_configured(backups):
    fake = FakeS3()
    result = offsite.run_offsite_job(client=offsite.R2Client("https://h", "backups", "AKIDTEST", "s", http=fake))
    assert isinstance(result, Skipped)
    assert result.startswith("not configured")
    assert fake.calls == []


def test_the_job_can_be_switched_off(monkeypatch, backups):
    configure(monkeypatch, OFFSITE_BACKUP_ENABLED="false")
    assert isinstance(offsite.run_offsite_job(), Skipped)


# ── The local backups ────────────────────────────────────────────────────────


def test_scan_groups_by_target_newest_first(backups):
    found = offsite.scan(str(backups))
    assert sorted(found) == ["digests", "money", "saved-events"]
    assert found["money"][0].taken_at > found["money"][1].taken_at


def test_a_newest_backup_that_does_not_open_falls_back_and_is_reported(backups):
    newest = sorted(p for p in os.listdir(str(backups)) if p.startswith("money-"))[-1]
    (backups / newest).write_bytes(b"not a database at all" * 50)
    entry = offsite.newest_verified(str(backups))["money"]
    assert entry["backup"] is not None and entry["backup"].name != newest
    assert entry["failed"] and newest in entry["failed"][0]


def test_a_truncated_archive_does_not_verify(backups):
    archive = next(p for p in backups.iterdir() if p.name.endswith(".tar.gz"))
    data = archive.read_bytes()
    archive.write_bytes(data[: len(data) // 2])
    assert offsite.newest_verified(str(backups))["digests"]["backup"] is None


def test_backup_check_passes_on_fresh_good_backups(backups):
    assert offsite.run_backup_check(str(backups)).startswith("3 targets fresh and verified")


def test_backup_check_fails_on_a_stale_target(backups):
    later = datetime.now() + timedelta(hours=30)
    with pytest.raises(offsite.BackupCheckFailed, match="h old"):
        offsite.run_backup_check(str(backups), now=later)


def test_backup_check_ignores_a_retired_target(monkeypatch, backups):
    for path in backups.glob("digests-*"):
        path.write_bytes(b"junk")
    with pytest.raises(offsite.BackupCheckFailed, match="digests"):
        offsite.run_backup_check(str(backups))
    monkeypatch.setenv("BACKUP_CHECK_IGNORE", "digests")
    offsite.run_backup_check(str(backups))


def test_backup_check_fails_for_live_data_with_no_backup_at_all(monkeypatch, backups, tmp_path):
    """review Nov 15 F10: only names that already had a file were checked."""
    live = tmp_path / "trip.db"
    make_db(live)
    monkeypatch.setenv("TRIP_DB_PATH", str(live))
    with pytest.raises(offsite.BackupCheckFailed, match="trip: no backup at all"):
        offsite.run_backup_check(str(backups))
    monkeypatch.setenv("BACKUP_CHECK_IGNORE", "trip")
    offsite.run_backup_check(str(backups))


def test_backup_check_fails_with_no_backups(tmp_path):
    with pytest.raises(offsite.BackupCheckFailed, match="no backups"):
        offsite.run_backup_check(str(tmp_path / "empty"))


# ── The nightly upload ───────────────────────────────────────────────────────


def client_for(fake):
    return offsite.R2Client(ALL_SET["R2_ENDPOINT"], "backups", "AKIDTEST", "secret-not-real", http=fake)


def test_upload_sends_every_target_and_the_env_encrypted(monkeypatch, backups):
    config = configure(monkeypatch)
    fake = FakeS3()
    now = datetime(2026, 11, 14, 4, 52)
    message = offsite.run_offsite_job(config, client_for(fake), now=now)
    daily = "super-app/daily/2026-11-14/"
    names = sorted(k[len(daily):] for k in fake.objects if k.startswith(daily))
    assert "host.env.enc" in names and "manifest.json" in names
    assert sum(n.startswith("money-") for n in names) == 1
    assert "uploaded 4 files" in message and "monthly/2026-11/" in message
    for key, blob in fake.objects.items():
        if key.endswith(".enc"):
            assert blob.startswith(b"SAB1")
            assert b"MONEY_TOKEN_KEY" not in blob
    manifest = json.loads(fake.objects[daily + "manifest.json"])
    assert manifest["complete"] is True
    env = next(f for f in manifest["files"] if f["kind"] == "env")
    assert env["keys"] == 3                      # names counted, no value anywhere
    text = fake.objects[daily + "manifest.json"].decode()
    assert "money-secret-value" not in text and "notion-secret-value" not in text


def test_upload_picks_the_newest_backup_that_opens(monkeypatch, backups):
    config = configure(monkeypatch)
    newest = sorted(p for p in os.listdir(str(backups)) if p.startswith("money-"))[-1]
    (backups / newest).write_bytes(b"garbage" * 100)
    fake = FakeS3()
    with pytest.raises(offsite.OffsiteIncomplete, match="does not open"):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    uploaded = [k for k in fake.objects if "/money-" in k]
    assert uploaded and all(newest not in k for k in uploaded)


def test_a_missing_env_still_uploads_the_backups_and_then_fails(monkeypatch, backups, tmp_path):
    config = configure(monkeypatch)
    monkeypatch.setenv("HOST_ENV_PATH", str(tmp_path / "absent.env"))
    fake = FakeS3()
    with pytest.raises(offsite.OffsiteIncomplete, match="host .env not readable"):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    assert any("/money-" in k for k in fake.objects)
    manifest = json.loads(fake.objects["super-app/daily/2026-11-14/manifest.json"])
    assert manifest["complete"] is False


def test_an_upload_error_is_a_failure_naming_the_file(monkeypatch, backups):
    config = configure(monkeypatch)
    fake = FakeS3()
    fake.fail_put = "saved-events"
    with pytest.raises(offsite.OffsiteIncomplete, match="saved-events.*500"):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))


def test_a_dropped_connection_is_a_failure_naming_the_file_not_a_crash(monkeypatch, backups):
    """Neon review Nov 22 #26: only a non-200 answer became R2Error, so a timeout or a
    dropped connection on one upload escaped every `except R2Error`, and the rest of
    the night's files and the manifest never went up."""
    import httpx

    config = configure(monkeypatch)
    fake = FakeS3()
    real = fake.request

    def flaky(method, url, headers=None, content=None):
        if method == "PUT" and "saved-events" in url:
            raise httpx.ReadTimeout("timed out")
        return real(method, url, headers=headers, content=content)

    fake.request = flaky
    with pytest.raises(offsite.OffsiteIncomplete, match="saved-events.*ReadTimeout"):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    daily = "super-app/daily/2026-11-14/"
    assert any(k.startswith(daily + "money-") for k in fake.objects)
    assert json.loads(fake.objects[daily + "manifest.json"])["complete"] is False


def test_monthly_is_written_once_a_month(monkeypatch, backups):
    config = configure(monkeypatch)
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 1, 4, 52))
    first = dict(fake.objects)
    message = offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 2, 4, 52))
    assert "monthly" not in message
    monthly = {k: v for k, v in fake.objects.items() if "/monthly/" in k}
    assert monthly == {k: v for k, v in first.items() if "/monthly/" in k}


def test_retention_keeps_the_newest_daily_and_monthly_sets(monkeypatch, backups):
    config = configure(monkeypatch, OFFSITE_KEEP_DAILY="3", OFFSITE_KEEP_MONTHLY="2")
    # 45 nights of uploads: a cheap key derivation keeps this test fast. The
    # real scrypt is exercised by every other test here.
    import hashlib

    monkeypatch.setattr(offsite, "_derive", lambda p, salt: hashlib.sha256(salt + p.encode()).digest())
    fake = FakeS3(page_size=7)                       # exercises the continuation token
    start = datetime(2026, 9, 25, 4, 52)
    for day in range(45):
        offsite.run_offsite_job(config, client_for(fake), now=start + timedelta(days=day))
    daily = offsite._folders([k for k in fake.objects], "super-app/daily/")
    monthly = offsite._folders([k for k in fake.objects], "super-app/monthly/")
    assert daily == ["2026-11-06", "2026-11-07", "2026-11-08"]
    assert monthly == ["2026-10", "2026-11"]


def test_a_delete_the_bucket_lock_refuses_is_reported_not_raised(monkeypatch, backups):
    config = configure(monkeypatch, OFFSITE_KEEP_DAILY="1")
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 13, 4, 52))
    fake.refuse_delete = "super-app/daily/2026-11-13/"
    message = offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    assert "refused deletion" in message


def test_download_set_restores_what_was_uploaded(monkeypatch, backups, tmp_path):
    config = configure(monkeypatch)
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    folder = offsite.latest_set(client_for(fake), config.prefix)
    assert folder == "super-app/daily/2026-11-14/"
    out = tmp_path / "restored"
    manifest, problems = offsite.download_set(client_for(fake), folder, KEY, str(out))
    assert problems == []
    assert (out / ".env").read_text().startswith("MONEY_TOKEN_KEY=")
    assert oct((out / ".env").stat().st_mode & 0o777) == "0o600"
    restored = next(p for p in out.iterdir() if p.name.startswith("money-"))
    conn = sqlite3.connect(str(restored))
    assert conn.execute("SELECT count(*) FROM t").fetchone()[0] == 5
    conn.close()


def test_download_with_the_wrong_key_reports_every_file(monkeypatch, backups, tmp_path):
    config = configure(monkeypatch)
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    _manifest, problems = offsite.download_set(client_for(fake), "super-app/daily/2026-11-14/",
                                               "the-wrong-key-entirely-xx", str(tmp_path / "o"))
    assert len(problems) == 4 and all("wrong key" in p for p in problems)


def test_the_cli_decrypts_a_file(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", KEY)
    src = tmp_path / "x.enc"
    src.write_bytes(offsite.encrypt(b"plain", KEY))
    assert offsite.main(["decrypt", str(src), str(tmp_path / "x")]) == 0
    assert (tmp_path / "x").read_bytes() == b"plain"


def test_the_cli_status_prints_no_values(monkeypatch, capsys):
    configure(monkeypatch)
    assert offsite.main(["status"]) == 0
    out = capsys.readouterr().out
    assert '"configured": true' in out
    assert KEY not in out and "secret-not-real" not in out


# ── Review fixes (2026-11-15) ────────────────────────────────────────────────


def test_a_failed_first_night_of_the_month_is_not_the_monthly_set(monkeypatch, backups, tmp_path):
    """A partial set must not take the month's slot: the next night retries it."""
    config = configure(monkeypatch)
    env = os.environ["HOST_ENV_PATH"]
    monkeypatch.setenv("HOST_ENV_PATH", str(tmp_path / "absent.env"))
    fake = FakeS3()
    with pytest.raises(offsite.OffsiteIncomplete):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 12, 1, 4, 52))
    assert not any("/monthly/2026-12/" in k for k in fake.objects)
    monkeypatch.setenv("HOST_ENV_PATH", env)
    message = offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 12, 2, 4, 52))
    assert "monthly/2026-12/" in message
    manifest = json.loads(fake.objects["super-app/monthly/2026-12/manifest.json"])
    assert manifest["complete"] is True
    assert "host.env.enc" in [f["object"] for f in manifest["files"]]


def test_a_partial_monthly_set_left_by_an_older_version_is_redone(monkeypatch, backups):
    # Redone beside it, not over it: the bucket lock refuses an overwrite (decided Nov 15).
    config = configure(monkeypatch)
    fake = FakeS3()
    fake.objects["super-app/monthly/2026-12/manifest.json"] = json.dumps(
        {"complete": False, "files": []}).encode()
    message = offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 12, 2, 4, 52))
    assert "monthly/2026-12-r02/" in message
    assert json.loads(fake.objects["super-app/monthly/2026-12-r02/manifest.json"])["complete"] is True
    assert json.loads(fake.objects["super-app/monthly/2026-12/manifest.json"])["complete"] is False


def test_a_monthly_upload_that_fails_writes_no_monthly_manifest(monkeypatch, backups):
    config = configure(monkeypatch)
    fake = FakeS3()
    fake.fail_put = "monthly/2026-12/saved-events"
    with pytest.raises(offsite.OffsiteIncomplete, match="saved-events"):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 12, 1, 4, 52))
    assert "super-app/monthly/2026-12/manifest.json" not in fake.objects
    fake.fail_put = None
    # The failed night's files are locked in monthly/2026-12/, so the month's set goes beside them.
    assert "monthly/2026-12-r02/" in offsite.run_offsite_job(
        config, client_for(fake), now=datetime(2026, 12, 2, 4, 52))


class LockedS3(FakeS3):
    """R2 with a bucket lock: an object, once written, cannot be written again."""

    def request(self, method, url, headers=None, content=None):
        from urllib.parse import unquote, urlsplit

        key = unquote(urlsplit(url).path.lstrip("/").split("/", 1)[-1])
        if method == "PUT" and key in self.objects:
            from fake_s3 import Response
            return Response(403, b"<Error><Code>AccessDenied</Code><Message>locked</Message></Error>")
        return super().request(method, url, headers, content)


def test_a_second_run_the_same_day_succeeds_under_the_bucket_lock(monkeypatch, backups):
    """BRIEF Nov 15: a rerun wrote over that day's locked objects and failed."""
    config = configure(monkeypatch)
    fake = LockedS3()
    now = datetime(2026, 11, 14, 4, 52)
    offsite.run_offsite_job(config, client_for(fake), now=now)
    before = dict(fake.objects)
    again = offsite.run_offsite_job(config, client_for(fake), now=now.replace(hour=9))
    assert isinstance(again, Skipped) and "already complete" in again and fake.objects == before


def test_a_rerun_after_a_failed_night_goes_to_a_new_folder_under_the_lock(monkeypatch, backups, tmp_path):
    config = configure(monkeypatch)
    env = os.environ["HOST_ENV_PATH"]
    monkeypatch.setenv("HOST_ENV_PATH", str(tmp_path / "absent.env"))
    fake = LockedS3()
    with pytest.raises(offsite.OffsiteIncomplete):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    monkeypatch.setenv("HOST_ENV_PATH", env)
    message = offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 9, 0))
    assert "daily/2026-11-14-r02/" in message
    assert offsite.latest_set(client_for(fake), "super-app/") == "super-app/daily/2026-11-14-r02/"
    # A third run that day has nothing to do.
    assert isinstance(offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 10, 0)), Skipped)


def _tamper(fake, folder, source):
    manifest = json.loads(fake.objects[folder + "manifest.json"])
    for entry in manifest["files"]:
        if entry["kind"] == "sqlite" and entry["target"] == "money":
            entry["source"] = source
    fake.objects[folder + "manifest.json"] = json.dumps(manifest).encode()


@pytest.mark.parametrize("source", [
    "../../ESCAPED.db", "../money-20261114-045200.db", "{abs}/money.db", "sub/money-20261114-045200.db",
    "money.db", "..", ".env", "money-20261114-045200.db\\..\\x"])
def test_a_tampered_manifest_source_cannot_write_outside_the_restore_dir(monkeypatch, backups,
                                                                         tmp_path, source):
    config = configure(monkeypatch)
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    folder = "super-app/daily/2026-11-14/"
    _tamper(fake, folder, source.replace("{abs}", str(tmp_path)))
    out = tmp_path / "a" / "b" / "restored"
    before = {p for p in tmp_path.rglob("*")}
    _manifest, problems = offsite.download_set(client_for(fake), folder, KEY, str(out))
    assert any("unsafe" in p for p in problems), problems
    created = {p for p in tmp_path.rglob("*")} - before
    assert all(out in p.parents or p == out or p in out.parents for p in created), created
    # The money file was refused; the others still restored.
    assert not any(p.name.startswith("money") for p in out.iterdir())
    assert (out / ".env").exists()


def test_a_symlink_in_the_restore_dir_is_not_followed_onto_a_live_db(monkeypatch, backups, tmp_path):
    config = configure(monkeypatch)
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    folder = "super-app/daily/2026-11-14/"
    manifest = json.loads(fake.objects[folder + "manifest.json"])
    money = next(f for f in manifest["files"] if f["target"] == "money")["source"]
    live = tmp_path / "live-money.db"
    make_db(live, rows=9)
    before = live.read_bytes()
    out = tmp_path / "restored"
    out.mkdir()
    os.symlink(str(live), str(out / money))
    _manifest, problems = offsite.download_set(client_for(fake), folder, KEY, str(out))
    assert any(money in p for p in problems), problems
    assert live.read_bytes() == before


def test_a_restore_never_overwrites_the_live_host_env(monkeypatch, backups, tmp_path):
    config = configure(monkeypatch)
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    live_env = tmp_path / "app"
    live_env.mkdir()
    (live_env / ".env").write_text("LIVE=1\n")
    monkeypatch.setenv("HOST_ENV_PATH", str(live_env / ".env"))
    _manifest, problems = offsite.download_set(client_for(fake), "super-app/daily/2026-11-14/",
                                               KEY, str(live_env))
    assert any(".env" in p for p in problems), problems
    assert (live_env / ".env").read_text() == "LIVE=1\n"


# ── Review fixes (2026-11-20, M4): retention counts complete sets ───────────


def _set(fake, folder, complete):
    fake.objects["super-app/daily/{}/money.db.enc".format(folder)] = b"x"
    fake.objects["super-app/daily/{}/manifest.json".format(folder)] = json.dumps(
        {"complete": complete, "files": []}).encode()


def test_failed_nights_and_retries_never_prune_the_last_complete_sets(monkeypatch):
    """30 incomplete nights used to push every complete daily set out of the 30 kept."""
    fake = FakeS3()
    for day in ("2026-11-01", "2026-11-02", "2026-11-03"):
        _set(fake, day, True)
    for day in ("2026-11-04", "2026-11-05", "2026-11-05-r02", "2026-11-06", "2026-11-07"):
        _set(fake, day, False)
    fake.objects["super-app/daily/2026-11-08/money.db.enc"] = b"x"   # no manifest at all
    client = client_for(fake)
    pruned, _, _ = offsite.prune(client, "super-app/daily/", 3)
    left = offsite._folders(list(fake.objects), "super-app/daily/")
    assert left[:3] == ["2026-11-01", "2026-11-02", "2026-11-03"]
    # The incomplete ones outside the newest three folders go; the newest stay.
    assert pruned == ["2026-11-04", "2026-11-05", "2026-11-05-r02"]
    assert left[3:] == ["2026-11-06", "2026-11-07", "2026-11-08"]
    # And a restore takes the newest complete set, not last night's partial one.
    assert offsite.latest_set(client, "super-app/") == "super-app/daily/2026-11-03/"


def test_complete_sets_past_retention_still_go(monkeypatch):
    fake = FakeS3()
    for day in ("2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04"):
        _set(fake, day, True)
    _set(fake, "2026-11-02-r02", False)
    pruned, _, _ = offsite.prune(client_for(fake), "super-app/daily/", 2)
    assert pruned == ["2026-11-01", "2026-11-02", "2026-11-02-r02"]


def test_with_no_complete_set_latest_set_falls_back_to_a_partial_one():
    fake = FakeS3()
    _set(fake, "2026-11-04", False)
    assert offsite.latest_set(client_for(fake), "super-app/") == "super-app/daily/2026-11-04/"


def test_a_restore_takes_the_newest_complete_set_over_a_newer_partial_one():
    fake = FakeS3()
    _set(fake, "2026-11-03", True)
    _set(fake, "2026-11-04", False)
    _set(fake, "2026-11-04-r02", False)
    assert offsite.latest_set(client_for(fake), "super-app/") == "super-app/daily/2026-11-03/"


# ── Second review (2026-11-20, #2): an unreadable manifest prunes nothing ────


def test_an_unreadable_manifest_prunes_nothing():
    """A complete set whose manifest GET failed was read as incomplete and
    deleted, on exactly the flaky-R2 nights the last complete set matters."""
    fake = FakeS3()
    _set(fake, "2026-11-01", True)                       # the last complete set
    for day in ("2026-11-02", "2026-11-03", "2026-11-04"):
        _set(fake, day, False)
    before = dict(fake.objects)
    fake.fail_get = "2026-11-01/manifest.json"
    pruned, refused, held = offsite.prune(client_for(fake), "super-app/daily/", 2)
    assert (pruned, refused) == ([], []) and "2026-11-01" in held
    assert fake.objects == before
    fake.fail_get = None
    assert offsite.prune(client_for(fake), "super-app/daily/", 2)[0] == ["2026-11-02"]   # the instrument


def test_a_list_failure_prunes_nothing():
    class Down:
        def list(self, base):
            raise offsite.R2Error("list: 503")

    pruned, _, held = offsite.prune(Down(), "super-app/daily/", 2)
    assert pruned == [] and "could not list" in held


def test_the_night_says_prune_was_held_and_keeps_the_upload(monkeypatch, backups):
    config = configure(monkeypatch, OFFSITE_KEEP_DAILY="1")
    fake = FakeS3()
    offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 13, 4, 52))
    fake.fail_get = "daily/2026-11-13/manifest.json"
    with pytest.raises(offsite.OffsiteIncomplete, match="pruned nothing under super-app/daily/"):
        offsite.run_offsite_job(config, client_for(fake), now=datetime(2026, 11, 14, 4, 52))
    assert "super-app/daily/2026-11-13/manifest.json" in fake.objects
    fake.fail_get = None
    assert offsite.latest_set(client_for(fake), "super-app/") == "super-app/daily/2026-11-14/"


def test_latest_set_says_when_a_newer_manifest_could_not_be_read(caplog):
    fake = FakeS3()
    _set(fake, "2026-11-03", True)
    _set(fake, "2026-11-04", True)
    fake.fail_get = "2026-11-04/manifest.json"
    with caplog.at_level("WARNING", logger=offsite.log.name):
        assert offsite.latest_set(client_for(fake), "super-app/") == "super-app/daily/2026-11-03/"
    assert "2026-11-04" in caplog.text
