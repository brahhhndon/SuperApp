"""Off-site backup: the newest verified local backups, encrypted, to Cloudflare R2.

Every copy this app kept used to sit on the same Unraid array as the data:
`/data/backups` (core/backup.py) and the appdata plugin's tarballs. A fire,
theft, ransomware or a two-disk failure under single parity lost all of them
at once, and the host `.env` — which holds `MONEY_TOKEN_KEY`, without which
money.db's bank tokens cannot be decrypted — was in no backup at all.

What runs, nightly after the last local backup (city's, at 04:45):

  * `run_backup_check` (`backup_check`, 04:50): every target's newest backup in
    `BACKUP_DIR` is younger than `BACKUP_MAX_AGE_HOURS`, opens cleanly
    (`PRAGMA integrity_check`, or every member of a tarball read back) and has
    not lost the rows older copies have (`core/backup_loss.py`). Needs
    no keys; this is the Healthchecks `backup` check.
  * `run_offsite_job` (`offsite_backup`, 04:52): the newest *verified* backup of
    each target, plus the host `.env`, each compressed and encrypted, to
    ``<prefix>daily/<YYYY-MM-DD>/`` in the bucket, and to
    ``<prefix>monthly/<YYYY-MM>/`` on the first night of a month whose set
    is complete (a failed night leaves the month to the next one). A second
    run on a day whose set is complete does nothing; one after a failed run
    writes beside it, to ``<YYYY-MM-DD>-r02/``, because the bucket's lock
    refuses an overwrite (`_set_folder`). A plain
    ``manifest.json`` (names, sizes, the ciphertext's SHA-256; never a value)
    is written last, with ``complete`` saying whether every file went up. On
    a restore the manifest is untrusted: each name must be a bare backup file
    name that lands inside the restore directory (`_restore_path`). Then the
    oldest folders beyond `OFFSITE_KEEP_DAILY` (30) and `OFFSITE_KEEP_MONTHLY`
    (12) are deleted.

Both must finish before 05:00, when the host's Appdata Backup plugin starts and
eventually stops this container.

**Encryption.** Every object is encrypted, not only the `.env`: these files are
money, career and the partner's plans, and the bucket is someone else's disk.
`cryptography` is already in the image (PyJWT[crypto]), so no new dependency:
scrypt (n=2^15, r=8, p=1) stretches `BACKUP_ENCRYPTION_KEY` with a fresh salt
per object, and AES-256-GCM seals gzip of the file. The format is::

    b"SAB1" | salt (16) | nonce (12) | ciphertext + tag      (header is the AAD)

**The key must live off this server** (Apple Passwords): a key that exists
only in the `.env` it protects is lost in exactly the disaster this is for.
`python -m core.offsite decrypt` needs only `cryptography`, so a restore works
from a Mac with nothing of the app installed but this file.

**S3, without boto3.** R2 speaks the S3 API, and the four calls used here (PUT,
GET, DELETE, ListObjectsV2) are signed with AWS Signature V4 in ~40 lines over
httpx, which the image already has. boto3 + botocore would be ~90 MB of
dependency for those four calls. The signer is checked against AWS's own
published example in tests/test_offsite.py.

**Off until configured.** With any of R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY,
R2_ENDPOINT, R2_BUCKET or BACKUP_ENCRYPTION_KEY unset, the job returns
`Skipped("not configured: ...")`: a clean run that says so, and no
Healthchecks ping. `status()` reports the same with booleans only.
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import logging
import os
import re
import sqlite3
import sys
import tarfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

from core.healthchecks import Skipped

log = logging.getLogger("core.offsite")

FEATURE = "platform"

R2_VARS = ("R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_ENDPOINT", "R2_BUCKET")
KEY_VAR = "BACKUP_ENCRYPTION_KEY"
# Anything shorter is a password, not a key. `openssl rand -base64 32` is 44.
MIN_KEY_LENGTH = 20
# Where the entrypoint leaves its copy of the host .env (docker-entrypoint.sh):
# compose mounts the host file read-only at /run/host.env, root-owned and 0600,
# which uid 99 cannot read; the entrypoint, still root, copies it to a tmpfs
# owned by the app user.
DEFAULT_HOST_ENV = "/run/super-app/host.env"
HOST_ENV_OBJECT = "host.env.enc"
MANIFEST = "manifest.json"


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.environ.get(name) or "").strip())
    except (TypeError, ValueError):
        return default


def backup_dir() -> str:
    return os.environ.get("BACKUP_DIR") or os.path.join("data", "backups")


def host_env_path() -> str:
    return os.environ.get("HOST_ENV_PATH") or DEFAULT_HOST_ENV


# ── Configuration ────────────────────────────────────────────────────────────


@dataclass
class Config:
    access_key_id: str = ""
    secret_access_key: str = ""
    endpoint: str = ""
    bucket: str = ""
    encryption_key: str = ""
    prefix: str = "super-app/"
    keep_daily: int = 30
    keep_monthly: int = 12
    problems: List[str] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> "Config":
        get = lambda name: (os.environ.get(name) or "").strip()  # noqa: E731
        prefix = get("OFFSITE_PREFIX") or "super-app/"
        if not prefix.endswith("/"):
            prefix += "/"
        config = cls(
            access_key_id=get("R2_ACCESS_KEY_ID"),
            secret_access_key=get("R2_SECRET_ACCESS_KEY"),
            endpoint=get("R2_ENDPOINT").rstrip("/"),
            bucket=get("R2_BUCKET"),
            encryption_key=get(KEY_VAR),
            prefix=prefix.lstrip("/"),
            keep_daily=_env_int("OFFSITE_KEEP_DAILY", 30),
            keep_monthly=_env_int("OFFSITE_KEEP_MONTHLY", 12),
        )
        for name in R2_VARS + (KEY_VAR,):
            if not get(name):
                config.problems.append("{} is not set".format(name))
        if config.encryption_key and len(config.encryption_key) < MIN_KEY_LENGTH:
            config.problems.append("{} is shorter than {} characters".format(KEY_VAR, MIN_KEY_LENGTH))
        if config.endpoint and not config.endpoint.startswith("https://"):
            config.problems.append("R2_ENDPOINT must start with https://")
        return config

    @property
    def r2_configured(self) -> bool:
        return all((self.access_key_id, self.secret_access_key, self.endpoint, self.bucket)) \
            and not any(p.startswith("R2_") for p in self.problems)

    @property
    def configured(self) -> bool:
        return not self.problems

    def client(self, http: Any = None) -> "R2Client":
        return R2Client(self.endpoint, self.bucket, self.access_key_id,
                        self.secret_access_key, http=http)


def enabled() -> bool:
    raw = (os.environ.get("OFFSITE_BACKUP_ENABLED") or "true").strip().lower()
    return raw in ("1", "true", "yes", "on")


def status() -> Dict[str, Any]:
    """What is set, as booleans and names. Never a value."""
    config = Config.from_env()
    path = host_env_path()
    return {
        "enabled": enabled(),
        "configured": config.configured,
        "state": "configured" if config.configured else "not configured",
        "missing": list(config.problems),
        "host_env_readable": os.path.isfile(path) and os.access(path, os.R_OK),
        "keep_daily": config.keep_daily,
        "keep_monthly": config.keep_monthly,
    }


# ── Encryption ───────────────────────────────────────────────────────────────

MAGIC = b"SAB1"
SALT_BYTES = 16
NONCE_BYTES = 12
HEADER_BYTES = len(MAGIC) + SALT_BYTES + NONCE_BYTES


class DecryptError(ValueError):
    """Wrong key, a damaged file, or not one of ours."""


def _derive(passphrase: str, salt: bytes) -> bytes:
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode("utf-8"))


def encrypt(plaintext: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not passphrase:
        raise ValueError("no encryption key")
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    header = MAGIC + salt + nonce
    sealed = AESGCM(_derive(passphrase, salt)).encrypt(
        nonce, gzip.compress(plaintext, compresslevel=6, mtime=0), header)
    return header + sealed


def decrypt(blob: bytes, passphrase: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if len(blob) < HEADER_BYTES + 16 or not blob.startswith(MAGIC):
        raise DecryptError("not a super-app backup (no SAB1 header)")
    header = blob[:HEADER_BYTES]
    salt = header[len(MAGIC):len(MAGIC) + SALT_BYTES]
    nonce = header[len(MAGIC) + SALT_BYTES:]
    try:
        packed = AESGCM(_derive(passphrase, salt)).decrypt(nonce, blob[HEADER_BYTES:], header)
    except InvalidTag:
        raise DecryptError("wrong key, or the file is damaged")
    return gzip.decompress(packed)


# ── S3 (Signature Version 4) ─────────────────────────────────────────────────

EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_S3_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


def _uri_encode(value: str, keep_slash: bool) -> str:
    return quote(value, safe="/-_.~" if keep_slash else "-_.~")


def canonical_query(params: Dict[str, str]) -> str:
    return "&".join(
        "{}={}".format(_uri_encode(k, False), _uri_encode(v, False))
        for k, v in sorted(params.items()))


def sign(method: str, host: str, path: str, params: Dict[str, str],
         headers: Dict[str, str], payload_sha256: str, access_key_id: str,
         secret: str, region: str, service: str, now: datetime) -> Dict[str, str]:
    """AWS Signature Version 4. Returns the headers to send, Authorization included.

    `path` is already URI-encoded; `headers` are any extra ones to sign (Range,
    Content-Type). `now` is UTC.
    """
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    day = now.strftime("%Y%m%d")
    signed = {k.lower(): " ".join(str(v).strip().split()) for k, v in headers.items()}
    signed["host"] = host
    signed["x-amz-content-sha256"] = payload_sha256
    signed["x-amz-date"] = amz_date
    names = sorted(signed)
    canonical = "\n".join([
        method,
        path or "/",
        canonical_query(params),
        "".join("{}:{}\n".format(n, signed[n]) for n in names),
        ";".join(names),
        payload_sha256,
    ])
    scope = "{}/{}/{}/aws4_request".format(day, region, service)
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope,
                         hashlib.sha256(canonical.encode("utf-8")).hexdigest()])

    def _hmac(key: bytes, text: str) -> bytes:
        return hmac.new(key, text.encode("utf-8"), hashlib.sha256).digest()

    key = _hmac(("AWS4" + secret).encode("utf-8"), day)
    for part in (region, service, "aws4_request"):
        key = _hmac(key, part)
    signature = hmac.new(key, to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out = {k: v for k, v in headers.items()}
    out["x-amz-content-sha256"] = payload_sha256
    out["x-amz-date"] = amz_date
    out["Authorization"] = "AWS4-HMAC-SHA256 Credential={}/{}, SignedHeaders={}, Signature={}".format(
        access_key_id, scope, ";".join(names), signature)
    return out


class R2Error(RuntimeError):
    pass


class R2Client:
    """The four S3 calls this needs, path-style, region `auto` (R2's)."""

    def __init__(self, endpoint: str, bucket: str, access_key_id: str, secret: str,
                 region: str = "auto", http: Any = None,
                 clock: Optional[Callable[[], datetime]] = None) -> None:
        parts = urlsplit(endpoint)
        self.scheme = parts.scheme or "https"
        self.host = parts.netloc
        self.bucket = bucket
        self.access_key_id = access_key_id
        self.secret = secret
        self.region = region
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self._http = http

    def _client(self) -> Any:
        if self._http is None:
            import httpx

            self._http = httpx.Client(timeout=httpx.Timeout(120.0, connect=15.0))
        return self._http

    def _request(self, method: str, key: str = "", params: Optional[Dict[str, str]] = None,
                 body: bytes = b"", ok: Tuple[int, ...] = (200,)) -> Any:
        params = params or {}
        path = "/" + _uri_encode(self.bucket, False) + ("/" + _uri_encode(key, True) if key else "")
        payload = hashlib.sha256(body).hexdigest() if body else EMPTY_SHA256
        headers = sign(method, self.host, path, params, {}, payload, self.access_key_id,
                       self.secret, self.region, "s3", self.clock())
        query = canonical_query(params)
        url = "{}://{}{}{}".format(self.scheme, self.host, path, "?" + query if query else "")
        import httpx

        try:
            response = self._client().request(method, url, headers=headers, content=body or None)
        except httpx.HTTPError as exc:
            # A timeout or a dropped connection is an R2 failure like a 500: every
            # caller catches R2Error, and this escaped them, so one slow upload
            # stopped the rest of the night's files and the manifest.
            raise R2Error("{} {} did not answer: {}".format(
                method, key or "(bucket)", type(exc).__name__)) from exc
        if response.status_code not in ok:
            # The body of an S3 error is a short XML code ("SignatureDoesNotMatch",
            # "AccessDenied"); it names no secret.
            text = (getattr(response, "text", "") or "")[:300]
            code = re.search(r"<Code>([^<]+)</Code>", text)
            raise R2Error("{} {} answered {}{}".format(
                method, key or "(bucket)", response.status_code,
                ": " + code.group(1) if code else ""))
        return response

    def put(self, key: str, body: bytes) -> None:
        self._request("PUT", key, body=body)

    def get(self, key: str) -> bytes:
        return self._request("GET", key).content

    def delete(self, key: str) -> None:
        self._request("DELETE", key, ok=(200, 204))

    def list(self, prefix: str) -> List[str]:
        keys: List[str] = []
        token = None
        while True:
            params = {"list-type": "2", "prefix": prefix}
            if token:
                params["continuation-token"] = token
            root = ElementTree.fromstring(self._request("GET", params=params).content)
            for item in root.iter(_S3_NS + "Contents"):
                name = item.findtext(_S3_NS + "Key")
                if name:
                    keys.append(name)
            if (root.findtext(_S3_NS + "IsTruncated") or "").lower() != "true":
                return keys
            token = root.findtext(_S3_NS + "NextContinuationToken")
            if not token:
                return keys


# ── The local backups ────────────────────────────────────────────────────────

# `<target>-YYYYMMDD-HHMMSS[-N].db|.tar.gz`, as core/backup.py names them.
# Non-greedy target, so `saved-events-20261114-044500.db` is `saved-events`.
BACKUP_NAME = re.compile(
    r"^(?P<target>[a-z0-9][a-z0-9-]*?)-(?P<stamp>\d{8}-\d{6})(?:-(?P<n>\d+))?(?P<ext>\.db|\.tar\.gz)$")


@dataclass
class LocalBackup:
    target: str
    name: str
    path: str
    taken_at: datetime
    order: Tuple[str, int]

    @property
    def is_sqlite(self) -> bool:
        return self.name.endswith(".db")


def scan(directory: Optional[str] = None) -> Dict[str, List[LocalBackup]]:
    """Every backup file in the directory, by target, newest first."""
    directory = directory or backup_dir()
    found: Dict[str, List[LocalBackup]] = {}
    if not os.path.isdir(directory):
        return found
    for name in os.listdir(directory):
        match = BACKUP_NAME.match(name)
        path = os.path.join(directory, name)
        if not match or not os.path.isfile(path):
            continue
        try:
            taken = datetime.strptime(match.group("stamp"), "%Y%m%d-%H%M%S")
        except ValueError:
            continue
        found.setdefault(match.group("target"), []).append(LocalBackup(
            target=match.group("target"), name=name, path=path, taken_at=taken,
            order=(match.group("stamp"), int(match.group("n") or 1))))
    for items in found.values():
        items.sort(key=lambda b: b.order, reverse=True)
    return found


def verify_sqlite(path: str) -> Tuple[bool, str]:
    """Open read-only and immutable (no journal, no lock) and integrity-check."""
    try:
        conn = sqlite3.connect("file:{}?mode=ro&immutable=1".format(quote(os.path.abspath(path))),
                               uri=True)
        try:
            row = conn.execute("PRAGMA integrity_check").fetchone()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return False, "{}: {}".format(type(exc).__name__, exc)
    if not row or row[0] != "ok":
        return False, "integrity_check: {}".format(row[0] if row else "no answer")
    return True, "ok"


def verify_archive(path: str) -> Tuple[bool, str]:
    """Read every member back, which is what catches a truncated gzip."""
    try:
        count = 0
        with tarfile.open(path, "r:gz") as archive:
            for member in archive:
                count += 1
                if member.isfile():
                    handle = archive.extractfile(member)
                    if handle is not None:
                        while handle.read(1 << 20):
                            pass
        return True, "{} members".format(count)
    except (tarfile.TarError, OSError, EOFError) as exc:
        return False, "{}: {}".format(type(exc).__name__, exc)


def verify(backup: LocalBackup) -> Tuple[bool, str]:
    return verify_sqlite(backup.path) if backup.is_sqlite else verify_archive(backup.path)


def newest_verified(directory: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """Per target: the newest backup that verifies, and any newer ones that did not."""
    result: Dict[str, Dict[str, Any]] = {}
    for target, items in sorted(scan(directory).items()):
        bad: List[str] = []
        chosen = None
        for backup in items:
            ok, detail = verify(backup)
            if ok:
                chosen = backup
                break
            bad.append("{} ({})".format(backup.name, detail))
        result[target] = {"backup": chosen, "failed": bad}
    return result


def _ignored() -> List[str]:
    return [t.strip() for t in (os.environ.get("BACKUP_CHECK_IGNORE") or "").split(",") if t.strip()]


class BackupCheckFailed(RuntimeError):
    pass


def _shortfalls(inventory: Dict[str, Dict[str, Any]], directory: Optional[str],
                now: datetime) -> Dict[str, List[str]]:
    """Per target, what tonight's local backups fall short of: no backup of live
    data, one too old, or one that lost its rows. A set sent off-site with any
    of these is not complete, and the morning check fails on them."""
    from core import backup_loss, restore_drill

    max_age = _env_int("BACKUP_MAX_AGE_HOURS", 26)
    ignored = set(_ignored())
    found: Dict[str, List[str]] = {}
    # The targets that must have a backup: every one whose live data exists
    # (core/restore_drill.py LIVE). The inventory alone is only the names that
    # already have a file, so a target whose job never wrote one was no problem
    # to this check (review Nov 15, core F10).
    for target in sorted(restore_drill.LIVE):
        live = restore_drill.live_path(target)
        if target not in inventory and target not in ignored and live and os.path.exists(live):
            found[target] = ["no backup at all, while its data is at {}".format(live)]
    for target, entry in inventory.items():
        backup = entry["backup"]
        if target in ignored or backup is None:
            continue
        age = (now - backup.taken_at).total_seconds() / 3600.0
        if age > max_age:
            found.setdefault(target, []).append("newest good backup is {:.0f}h old ({})".format(age, backup.name))
        lost = backup_loss.lost(directory or backup_dir(), target)
        if lost:
            found.setdefault(target, []).append(
                "lost rows: {}. The older copies are kept. Restore one, or if this was meant, "
                "run: python -m core.offsite accept {}".format("; ".join(lost), target))
    return found


def run_backup_check(directory: Optional[str] = None,
                     now: Optional[datetime] = None) -> str:
    """Is every target's newest local backup recent, does it open, and does it
    still hold what the older ones do?"""
    now = now or datetime.now()
    inventory = newest_verified(directory)
    ignored = set(_ignored())
    if not inventory:
        raise BackupCheckFailed("no backups at all in {}".format(directory or backup_dir()))
    short = _shortfalls(inventory, directory, now)
    problems = ["{}: {}".format(target, why) for target, whys in short.items() for why in whys]
    fine: List[str] = []
    for target, entry in inventory.items():
        if target in ignored:
            continue
        backup = entry["backup"]
        if entry["failed"]:
            problems.append("{}: newest does not open: {}".format(target, entry["failed"][0]))
        if backup is None:
            problems.append("{}: no backup opens".format(target))
            continue
        if target not in short and not entry["failed"]:
            fine.append(target)
    if problems:
        raise BackupCheckFailed("; ".join(problems))
    return "{} targets fresh and verified: {}".format(len(fine), ", ".join(fine))


# ── The off-site run ─────────────────────────────────────────────────────────


class OffsiteIncomplete(RuntimeError):
    """Something was not uploaded; the rest was."""


def _count_env_keys(text: str) -> int:
    return sum(1 for line in text.splitlines()
               if re.match(r"^\s*(export\s+)?[A-Za-z_][A-Za-z0-9_]*=", line))


def _folders(keys: List[str], base: str) -> List[str]:
    """The date folders directly under `base`, oldest first."""
    seen = set()
    for key in keys:
        if not key.startswith(base):
            continue
        rest = key[len(base):]
        if "/" in rest:
            seen.add(rest.split("/", 1)[0])
    return sorted(seen)


def _manifest_state(client: R2Client, key: str) -> Optional[bool]:
    """True if the manifest says every file went up, False if it says not (or
    is not a manifest at all), None if it could not be read: an R2 error says
    nothing about the set (second review Nov 20, #2)."""
    try:
        blob = client.get(key)
    except R2Error:
        return None
    try:
        return json.loads(blob.decode("utf-8")).get("complete") is True
    except (ValueError, UnicodeDecodeError, AttributeError):
        return False


def _manifest_says_complete(client: R2Client, key: str) -> bool:
    return _manifest_state(client, key) is True


def _sorted_sets(client: R2Client, keys: List[str], base: str,
                 folders: List[str]) -> Tuple[List[str], List[str]]:
    """Those of `folders` whose manifest says every file went up, and those
    whose manifest could not be read, each oldest first."""
    complete, unknown = [], []
    for f in folders:
        key = "{}{}/{}".format(base, f, MANIFEST)
        if key not in keys:
            continue
        state = _manifest_state(client, key)
        if state is None:
            unknown.append(f)
        elif state:
            complete.append(f)
    return complete, unknown


def _complete(client: R2Client, keys: List[str], base: str, folders: List[str]) -> List[str]:
    """Those of `folders` whose manifest says every file went up, oldest first."""
    return _sorted_sets(client, keys, base, folders)[0]




def _doomed(folders: List[str], complete: List[str], keep: int) -> List[str]:
    """Which folders `prune` deletes: retention counts complete sets.

    Counting every folder (review Nov 20, M4) let 30 failed nights, or a
    "Run now" plus a retry's `-r02` folder, push the last complete daily set
    out, while monthly sets are only written on error-free nights. Now:
      * a complete set goes only once `keep` newer complete sets exist, so the
        last complete set is never deleted;
      * an incomplete folder goes once it is outside the newest `keep` folders
        of any kind, as before, so a run of failed nights cannot pile up
        without end (at most `keep` of each kind are left)."""
    kept = set(complete[-keep:])
    recent = set(folders[-keep:])
    return [f for f in folders
            if f not in kept and (f in complete or f not in recent)]


def prune(client: R2Client, base: str, keep: int) -> Tuple[List[str], List[str], str]:
    """Delete the folders under `base` that fall outside retention (`_doomed`):
    the newest `keep` complete sets, and anything newer, stay.

    Returns (folders deleted, deletes refused, why nothing was pruned). The
    last is set, and nothing is deleted, when the listing or any manifest could
    not be read: a complete set whose manifest GET failed would otherwise be
    deleted as a failed night, and flaky-R2 nights are the ones the last
    complete set most needs keeping (second review Nov 20, #2)."""
    if keep <= 0:
        return [], [], ""
    try:
        keys = client.list(base)
    except R2Error as exc:
        return [], [], "{}: could not list ({})".format(base, exc)
    folders = _folders(keys, base)
    complete, unknown = _sorted_sets(client, keys, base, folders)
    if unknown:
        return [], [], "{}: {} manifest{} could not be read ({})".format(
            base, len(unknown), "" if len(unknown) == 1 else "s", ", ".join(unknown))
    doomed = set(_doomed(folders, complete, keep))
    removed, refused = [], []
    for key in keys:
        if key[len(base):].split("/", 1)[0] in doomed:
            try:
                client.delete(key)
                removed.append(key)
            except R2Error as exc:
                # A bucket lock rule refuses deletes younger than its age, which
                # is the point of it. Said, not raised.
                refused.append("{} ({})".format(key, exc))
    return sorted(doomed), refused, ""


def _seal_host_env(passphrase: str) -> Tuple[Optional[Tuple[str, bytes, Dict[str, Any]]], str]:
    """The host .env, encrypted, or why it could not be read. Never its contents."""
    env_path = host_env_path()
    try:
        with open(env_path, "rb") as handle:
            env_plain = handle.read()
    except OSError as exc:
        return None, "host .env not readable at {} ({}): see docs/runbooks/restore.md".format(
            env_path, type(exc).__name__)
    return (HOST_ENV_OBJECT, encrypt(env_plain, passphrase), {
        "kind": "env", "target": "host-env", "source": ".env",
        "plain_bytes": len(env_plain),
        "keys": _count_env_keys(env_plain.decode("utf-8", "replace"))}), ""


def _put_all(client: R2Client, sealed: List[Tuple[str, bytes, Dict[str, Any]]],
             folders: List[str], errors: List[str]) -> List[Dict[str, Any]]:
    """Upload each sealed file to every folder. A failure is added to `errors`,
    which `run_offsite_job` raises on after the rest are up — one bad object
    must not leave the others un-uploaded."""
    files: List[Dict[str, Any]] = []
    for name, blob, meta in sealed:
        try:
            for folder in folders:
                client.put(folder + name, blob)
        except R2Error as exc:
            errors.append("{}: {}".format(name, exc))
            continue
        files.append(dict(meta, object=name, bytes=len(blob),
                          sha256=hashlib.sha256(blob).hexdigest()))
    return files


def _has_complete_manifest(client: R2Client, folder: str) -> bool:
    """Does `folder` hold a manifest that says every file went up?"""
    if folder + MANIFEST not in client.list(folder):
        return False
    return _manifest_says_complete(client, folder + MANIFEST)


def _set_folder(client: R2Client, base: str, name: str) -> Tuple[str, bool]:
    """Where tonight's set named `name` goes under `base`, and whether a
    complete one is already there.

    The bucket keeps a 30-day lock, and a locked object cannot be overwritten,
    so a second run on the same day (a "Run now", a retry after a failure) must
    never write over the first one's files (decided Nov 15). If a folder for
    `name` (or a suffixed one, `name-r02` ...: run 2, never read as a date) already
    holds a complete set, there is nothing to do; otherwise the set goes to the
    next unused suffix. The suffix sorts after the bare name and before the next
    day, so `latest_set` and `prune` still see the folders in date order."""
    taken = [f for f in _folders(client.list(base), base) if f == name or f.startswith(name + "-")]
    for folder in reversed(taken):
        if _has_complete_manifest(client, base + folder + "/"):
            return base + folder + "/", True
    if not taken:
        return base + name + "/", False
    n = 2
    while "{}-r{:02d}".format(name, n) in taken:
        n += 1
    return "{}{}-r{:02d}/".format(base, name, n), False


def run_offsite_job(config: Optional[Config] = None, client: Optional[R2Client] = None,
                    directory: Optional[str] = None, now: Optional[datetime] = None) -> str:
    config = config or Config.from_env()
    if not enabled():
        return Skipped("off: OFFSITE_BACKUP_ENABLED is false")
    if not config.configured:
        return Skipped("not configured: " + "; ".join(config.problems))
    client = client or config.client()
    now = now or datetime.now()
    day = now.strftime("%Y-%m-%d")
    month = now.strftime("%Y-%m")
    daily, done = _set_folder(client, config.prefix + "daily/", day)
    if done:
        return Skipped("today's set is already complete in {}".format(daily))

    errors: List[str] = []
    sealed: List[Tuple[str, bytes, Dict[str, Any]]] = []

    inventory = newest_verified(directory)
    # Sent all the same, but not as a complete set: a restore, and the month's copy, want the last good one.
    errors.extend("{}: {}".format(target, why)
                  for target, whys in _shortfalls(inventory, directory, now).items() for why in whys)
    for target, entry in inventory.items():
        backup = entry["backup"]
        if entry["failed"]:
            errors.append("{}: skipped a newer backup that does not open".format(target))
        if backup is None:
            errors.append("{}: no backup opens".format(target))
            continue
        with open(backup.path, "rb") as handle:
            plain = handle.read()
        blob = encrypt(plain, config.encryption_key)
        sealed.append((backup.name + ".enc", blob, {
            "kind": "sqlite" if backup.is_sqlite else "archive",
            "target": target, "source": backup.name, "plain_bytes": len(plain)}))

    env_sealed, env_error = _seal_host_env(config.encryption_key)
    if env_sealed is not None:
        sealed.append(env_sealed)
    if env_error:
        errors.append(env_error)

    if not sealed:
        raise OffsiteIncomplete("nothing to upload: " + "; ".join(errors))

    files = _put_all(client, sealed, [daily], errors)
    uploaded, total = len(files), sum(f["bytes"] for f in files)

    manifest = json.dumps({
        "format": "SAB1 (scrypt n=2^15 r=8 p=1; AES-256-GCM over gzip)",
        "created_at": now.isoformat(timespec="seconds"),
        "complete": not errors,
        "files": files,
    }, indent=2).encode("utf-8")
    client.put(daily + MANIFEST, manifest)

    # Monthly: the first *complete* set of a month is kept for a year. Only a
    # night with no errors writes it, its manifest last, so a failed first
    # night leaves no monthly set (or a stale partial one) and the next night
    # retries. A monthly upload that itself fails writes no manifest.
    monthly, month_done = _set_folder(client, config.prefix + "monthly/", month)
    want_monthly = not errors and not month_done
    if want_monthly:
        monthly_errors: List[str] = []
        _put_all(client, sealed, [monthly], monthly_errors)
        if monthly_errors:
            errors.extend("monthly " + e for e in monthly_errors)
            want_monthly = False
        else:
            client.put(monthly + MANIFEST, manifest)

    # A prune that could not read the bucket deletes nothing and fails the night, so the R2
    # trouble is seen; the upload above stands, and tomorrow's prune tries again.
    pruned_daily, refused, held = prune(client, config.prefix + "daily/", config.keep_daily)
    pruned_monthly, refused_m, held_m = prune(client, config.prefix + "monthly/", config.keep_monthly)
    refused += refused_m
    errors.extend("pruned nothing under " + why for why in (held, held_m) if why)

    message = "uploaded {} files ({:.1f} MB) to {}{}".format(
        uploaded, total / 1e6, daily, "; and to " + monthly if want_monthly else "")
    if pruned_daily or pruned_monthly:
        message += "; pruned {}".format(", ".join(pruned_daily + pruned_monthly))
    if refused:
        message += "; {} old objects refused deletion (bucket lock?)".format(len(refused))
        log.warning("offsite: could not delete %s", refused[:5])
    if errors:
        raise OffsiteIncomplete(message + ". FAILED: " + "; ".join(errors))
    return message


# ── Finding a set again (the drill and a restore) ────────────────────────────


def latest_set(client: R2Client, prefix: str, tier: str = "daily") -> Optional[str]:
    """The newest complete set under `tier`, as its key prefix.

    An incomplete set (one object failed, a database too big to upload in
    time) may lack the Money database, so a restore or the drill taking last
    night's partial set would restore less than it could (review Nov 20, M4).
    Only when no set is complete is the newest one with any manifest given,
    with a warning."""
    base = "{}{}/".format(prefix, tier)
    keys = client.list(base)
    folders = _folders(keys, base)
    complete, unknown = _sorted_sets(client, keys, base, folders)
    newer = [f for f in unknown if not complete or f > complete[-1]]
    if newer:
        log.warning("offsite: could not read the manifest of %s; it may be a newer complete %s set",
                    ", ".join(newer), tier)
    if complete:
        return "{}{}/".format(base, complete[-1])
    for folder in reversed(folders):
        if "{}{}/{}".format(base, folder, MANIFEST) in keys:
            log.warning("offsite: no complete %s set; using the incomplete %s", tier, folder)
            return "{}{}/".format(base, folder)
    return None


def download_set(client: R2Client, folder: str, passphrase: str,
                 out_dir: str) -> Tuple[Dict[str, Any], List[str]]:
    """Fetch and decrypt every file in one set into `out_dir`.

    Returns the manifest and a list of problems. The `.env` is written 0600.
    """
    manifest = json.loads(client.get(folder + MANIFEST).decode("utf-8"))
    problems: List[str] = []
    os.makedirs(out_dir, exist_ok=True)
    real_out = os.path.realpath(out_dir)
    for entry in manifest.get("files", []):
        name = entry.get("object") if isinstance(entry, dict) else None
        if not isinstance(name, str) or "/" in name or "\\" in name or name.startswith("."):
            problems.append("{}: unsafe name in manifest".format(name))
            continue
        try:
            blob = client.get(folder + name)
        except R2Error as exc:
            problems.append("{}: {}".format(name, exc))
            continue
        if entry.get("sha256") and hashlib.sha256(blob).hexdigest() != entry["sha256"]:
            problems.append("{}: checksum differs from the manifest".format(name))
            continue
        try:
            plain = decrypt(blob, passphrase)
        except DecryptError as exc:
            problems.append("{}: {}".format(name, exc))
            continue
        is_env = entry.get("kind") == "env"
        out_name = ".env" if is_env else entry.get("source") or name[:-4]
        path, unsafe = _restore_path(real_out, out_name, is_env)
        if unsafe:
            problems.append("{}: unsafe restore path in manifest ({})".format(name, unsafe))
            continue
        try:
            # O_NOFOLLOW: a symlink planted at the name is refused, not written through.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        except OSError as exc:
            problems.append("{}: not written to {} ({})".format(name, out_name, type(exc).__name__))
            continue
        with os.fdopen(fd, "wb") as handle:
            handle.write(plain)
    return manifest, problems


def _restore_path(real_out: str, out_name: Any, is_env: bool) -> Tuple[str, str]:
    """Where one restored file goes, or why it may not.

    The manifest is plain JSON in someone else's bucket, so every name in it is
    untrusted: it must be a bare backup file name (``<target>-<stamp>.db`` or
    ``.tar.gz``, which no live database is called) or the fixed ``.env``, it
    must land directly inside the restore directory, and it must not be the
    live host `.env`.
    """
    if not isinstance(out_name, str) or not out_name:
        return "", "no name"
    if not (is_env and out_name == ".env") and not BACKUP_NAME.match(out_name):
        return "", "not a backup file name: {!r}".format(out_name[:80])
    if os.path.basename(out_name) != out_name or "\\" in out_name or "\0" in out_name:
        return "", "not a bare file name"
    path = os.path.join(real_out, out_name)
    if os.path.dirname(os.path.abspath(path)) != real_out:
        return "", "resolves outside the restore directory"
    # A symlink at `path` is refused by O_NOFOLLOW when it is opened.
    if is_env and os.path.realpath(path) == os.path.realpath(host_env_path()):
        return "", "would overwrite the live host .env"
    return path, ""


# ── Command line ─────────────────────────────────────────────────────────────

USAGE = """usage: python -m core.offsite <command>

  status                      what is configured (names only, never values)
  check                       verify the local backups (the backup_check job)
  accept TARGET               the rows TARGET lost were meant to go: stop saying so
  upload                      run the off-site upload now
  list [daily|monthly]        the sets in the bucket
  download [FOLDER] OUT_DIR   fetch and decrypt a set (default: newest daily)
  decrypt IN OUT              decrypt one downloaded .enc file

The key is read from BACKUP_ENCRYPTION_KEY, or asked for when that is unset.
"""


def _passphrase() -> str:
    value = (os.environ.get(KEY_VAR) or "").strip()
    if value:
        return value
    import getpass

    return getpass.getpass("BACKUP_ENCRYPTION_KEY: ").strip()


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        return 0 if args else 2
    command, rest = args[0], args[1:]
    if command == "status":
        print(json.dumps(status(), indent=2))
        return 0
    if command == "check":
        print(run_backup_check())
        return 0
    if command == "accept" and len(rest) == 1:
        from core import backup_loss

        try:
            print("{}: compared from {} on".format(rest[0], backup_loss.accept(backup_dir(), rest[0])))
        except ValueError as exc:
            print(exc)
            return 1
        return 0
    if command == "decrypt" and len(rest) == 2:
        with open(rest[0], "rb") as handle:
            plain = decrypt(handle.read(), _passphrase())
        fd = os.open(rest[1], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(plain)
        print("wrote {} ({} bytes)".format(rest[1], len(plain)))
        return 0
    config = Config.from_env()
    if command == "upload":
        print(run_offsite_job(config))
        return 0
    if not config.r2_configured:
        print("R2 is not configured: " + "; ".join(p for p in config.problems if p.startswith("R2")))
        return 2
    client = config.client()
    if command == "list":
        tier = rest[0] if rest else "daily"
        base = "{}{}/".format(config.prefix, tier)
        for folder in _folders(client.list(base), base):
            print(base + folder + "/")
        return 0
    if command == "download" and rest:
        folder = rest[0] if len(rest) == 2 else latest_set(client, config.prefix)
        if not folder:
            print("no finished set in the bucket")
            return 1
        manifest, problems = download_set(client, folder, config.encryption_key or _passphrase(), rest[-1])
        print("downloaded {} files from {} to {}".format(
            len(manifest.get("files", [])) - len(problems), folder, rest[-1]))
        for problem in problems:
            print("  PROBLEM: " + problem)
        return 1 if problems else 0
    print(USAGE)
    return 2


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
