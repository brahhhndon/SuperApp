"""An in-memory S3 bucket that answers `R2Client`'s four calls, for tests.

It checks that every request carries a SigV4 Authorization header for the
configured key id and a payload hash that matches the body, so a client that
stopped signing, or signed the wrong bytes, fails here rather than against R2.
"""

from __future__ import annotations

import hashlib
from typing import Dict, List, Optional
from urllib.parse import parse_qsl, unquote, urlsplit
from xml.sax.saxutils import escape


class Response:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content
        self.text = content.decode("utf-8", "replace")


class FakeS3:
    def __init__(self, bucket: str = "backups", key_id: str = "AKIDTEST",
                 page_size: int = 1000) -> None:
        self.bucket = bucket
        self.key_id = key_id
        self.objects: Dict[str, bytes] = {}
        self.calls: List[tuple] = []
        self.page_size = page_size
        self.refuse_delete: Optional[str] = None     # a key prefix a "bucket lock" protects
        self.fail_put: Optional[str] = None          # a key substring that answers 500
        self.fail_get: Optional[str] = None          # a key substring a GET of answers 500

    def request(self, method, url, headers=None, content=None):
        headers = headers or {}
        body = content or b""
        parts = urlsplit(url)
        self.calls.append((method, parts.path, parts.query))
        auth = headers.get("Authorization", "")
        assert auth.startswith("AWS4-HMAC-SHA256 Credential={}/".format(self.key_id)), auth
        assert "/auto/s3/aws4_request" in auth
        assert headers["x-amz-content-sha256"] == hashlib.sha256(body).hexdigest()
        segments = parts.path.lstrip("/").split("/", 1)
        if unquote(segments[0]) != self.bucket:
            return Response(404, b"<Error><Code>NoSuchBucket</Code></Error>")
        key = unquote(segments[1]) if len(segments) > 1 else ""
        if method == "PUT":
            if self.fail_put and self.fail_put in key:
                return Response(500, b"<Error><Code>InternalError</Code></Error>")
            self.objects[key] = bytes(body)
            return Response(200)
        if method == "DELETE":
            if self.refuse_delete and key.startswith(self.refuse_delete):
                return Response(403, b"<Error><Code>AccessDenied</Code></Error>")
            self.objects.pop(key, None)
            return Response(204)
        if method == "GET" and key:
            if self.fail_get and self.fail_get in key:
                return Response(500, b"<Error><Code>InternalError</Code></Error>")
            if key not in self.objects:
                return Response(404, b"<Error><Code>NoSuchKey</Code></Error>")
            return Response(200, self.objects[key])
        if method == "GET":
            query = dict(parse_qsl(parts.query))
            assert query.get("list-type") == "2"
            keys = sorted(k for k in self.objects if k.startswith(query.get("prefix", "")))
            start = int(query.get("continuation-token", "0"))
            page = keys[start:start + self.page_size]
            truncated = start + self.page_size < len(keys)
            xml = ['<?xml version="1.0" encoding="UTF-8"?>',
                   '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">']
            for k in page:
                xml.append("<Contents><Key>{}</Key></Contents>".format(escape(k)))
            xml.append("<IsTruncated>{}</IsTruncated>".format("true" if truncated else "false"))
            if truncated:
                xml.append("<NextContinuationToken>{}</NextContinuationToken>".format(start + self.page_size))
            xml.append("</ListBucketResult>")
            return Response(200, "".join(xml).encode("utf-8"))
        return Response(405)
