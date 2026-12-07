"""Backups, and the two things that make them worth having: a snapshot that is
actually consistent, and a path that can't be talked into serving other files.
"""

import os
import sqlite3

import pytest

from app.config import settings
from app.services import backup


@pytest.fixture()
def clean_backup_dir():
    directory = backup.backup_dir()
    os.makedirs(directory, exist_ok=True)
    for name in os.listdir(directory):
        if backup.is_backup_file(name):
            os.unlink(os.path.join(directory, name))
    yield directory
    for name in os.listdir(directory):
        if backup.is_backup_file(name):
            os.unlink(os.path.join(directory, name))


def test_backup_is_a_readable_database_with_the_data_in_it(client, clean_backup_dir):
    created = backup.create_backup()

    path = os.path.join(clean_backup_dir, created.name)
    assert os.path.isfile(path)
    assert created.size_bytes > 0

    # The point of the exercise: the copy opens, and the scan history is there.
    conn = sqlite3.connect(path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0] == 24
        assert conn.execute("SELECT COUNT(*) FROM scans").fetchone()[0] >= 16
    finally:
        conn.close()


def test_prune_keeps_the_newest(client, clean_backup_dir):
    for _ in range(4):
        backup.create_backup(keep=99)

    names_before = [f.name for f in backup.list_backups()]
    assert len(names_before) == 4

    backup.prune(keep=2)

    names_after = [f.name for f in backup.list_backups()]
    assert len(names_after) == 2
    # list_backups sorts newest first, so the survivors are the first two.
    assert names_after == names_before[:2]


def test_create_backup_prunes_to_the_configured_limit(client, clean_backup_dir, monkeypatch):
    monkeypatch.setattr(settings, "backup_keep", 3)
    for _ in range(5):
        backup.create_backup()
    assert len(backup.list_backups()) == 3


@pytest.mark.parametrize(
    "name",
    [
        "../../../etc/passwd",
        "..%2Ftracker.db",
        "/etc/passwd",
        "tracker-2026.db/../../secret",
        "token.json",
        "",
    ],
)
def test_resolve_refuses_anything_that_is_not_a_backup(name):
    """The name arrives from a URL path, so it's treated as hostile."""
    with pytest.raises((ValueError, FileNotFoundError)):
        backup.resolve(name)


def test_api_lists_creates_downloads_and_deletes(client, clean_backup_dir):
    empty = client.get("/api/backups").json()
    assert empty["backups"] == []
    assert empty["enabled"] is True
    assert empty["directory"].endswith("backups")

    created = client.post("/api/backups")
    assert created.status_code == 201
    name = created.json()["name"]
    assert name.startswith("tracker-") and name.endswith(".db")

    listed = client.get("/api/backups").json()
    assert [b["name"] for b in listed["backups"]] == [name]

    downloaded = client.get("/api/backups/{}/download".format(name))
    assert downloaded.status_code == 200
    assert downloaded.content[:16].startswith(b"SQLite format 3")

    assert client.delete("/api/backups/{}".format(name)).status_code == 204
    assert client.get("/api/backups").json()["backups"] == []


def test_api_download_rejects_traversal(client):
    assert client.get("/api/backups/token.json/download").status_code == 400
    assert client.get("/api/backups/tracker-nope.db/download").status_code == 404
