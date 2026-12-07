"""SuperApp's MCP server (server/mcp.py), without a server: the two eras of
the protocol, the header rules, the tools' answers against their own output
schemas, and the limits. The endpoint itself is covered in test_merged.py.

Every rule here is quoted from the specification as read on 2026-10-27
(modelcontextprotocol.io/specification/2026-07-28).
"""

from __future__ import annotations

import base64
import json
import os
import sys
from datetime import date

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for path in (REPO, os.path.join(REPO, "server")):
    if path not in sys.path:
        sys.path.insert(0, path)

from server import mcp  # noqa: E402

TODAY = date(2026, 11, 4)

DAY = {
    "date": "2026-11-04",
    "trip": {"stops": []},
    "dining": {"planned": {"name": "Lilia", "time": "7:30pm", "status": "confirmed"}},
    "kitchen": {"meals": [{"title": "Short ribs"}]},
    "city": {"saved": [{"title": "Jazz on the Roof", "time": "8pm", "venue": "Public Records"}]},
}


def reach(**over):
    calls = []
    base = dict(
        day=lambda iso: calls.append(iso) or {**DAY, "date": iso},
        search=lambda q: {"results": {"kitchen": [{"section": "kitchen", "title": "Short ribs", "kind": "recipe",
                                                   "subtitle": "Korean", "href": "/kitchen"}]},
                          "errors": {"city": "down"}},
        recipe=lambda name: {"title": "Short ribs", "ingredients": "ribs", "instructions": "braise"}
        if "rib" in name.lower() else None,
        place=lambda name: None,
        today=lambda: TODAY,
    )
    base.update(over)
    r = mcp.Reach(**base)
    r.calls = calls
    return r


def modern(method, params=None, rid=1, headers=None, version="2026-07-28"):
    params = dict(params or {})
    params["_meta"] = {mcp.VERSION_KEY: version, mcp.CAPABILITIES_KEY: {},
                       "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"}}
    head = {"MCP-Protocol-Version": version, "Mcp-Method": method}
    if method == "tools/call":
        head["Mcp-Name"] = params.get("name", "")
    head.update(headers or {})
    return json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}).encode(), head


def legacy(method, params=None, rid=1, version="2025-11-25"):
    body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if rid is not None:
        body["id"] = rid
    return json.dumps(body).encode(), {"MCP-Protocol-Version": version}


def call(body, head, r=None, limiter=None):
    return mcp.handle(body, head, r or reach(), limiter or mcp.Limiter())


def validates(value, schema):
    """A small JSON Schema check for the shapes the tools use: types (with
    unions and null), required, properties, items, enum."""
    kinds = schema.get("type")
    if kinds:
        kinds = kinds if isinstance(kinds, list) else [kinds]
        py = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
              "boolean": bool, "null": type(None)}
        if not any(isinstance(value, py[k]) and not (k in ("integer", "number") and isinstance(value, bool))
                   for k in kinds):
            return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    if isinstance(value, dict):
        if any(k not in value for k in schema.get("required", [])):
            return False
        for k, sub in (schema.get("properties") or {}).items():
            if k in value and not validates(value[k], sub):
                return False
    if isinstance(value, list) and "items" in schema:
        return all(validates(v, schema["items"]) for v in value)
    return True


class TestModern:
    def test_discover_names_every_version_and_the_tools_capability(self):
        status, body = call(*modern("server/discover"))
        assert status == 200
        result = body["result"]
        assert result["resultType"] == "complete"
        assert result["supportedVersions"][0] == "2026-07-28" and "2025-11-25" in result["supportedVersions"]
        assert result["capabilities"] == {"tools": {"listChanged": False}}
        assert result["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "superapp"

    def test_tools_are_listed_in_one_order_all_read_only(self):
        _, body = call(*modern("tools/list"))
        tools = body["result"]["tools"]
        assert [t["name"] for t in tools] == ["whats_on", "search", "get_recipe", "get_place"]
        assert all(t["annotations"]["readOnlyHint"] for t in tools)
        assert all(t["inputSchema"]["type"] == "object" and "outputSchema" in t for t in tools)

    def test_an_unknown_version_is_400_naming_ours(self):
        status, body = call(*modern("tools/list", version="1900-01-01"))
        assert status == 400
        assert body["error"]["code"] == -32022
        assert body["error"]["data"] == {"supported": list(mcp.SUPPORTED), "requested": "1900-01-01"}

    def test_headers_must_match_the_body(self):
        body, head = modern("tools/list")
        for wrong in ({"MCP-Protocol-Version": "2025-11-25"}, {"Mcp-Method": "tools/call"}):
            status, out = call(body, {**head, **wrong})
            assert (status, out["error"]["code"]) == (400, -32020), wrong
        del head["MCP-Protocol-Version"]
        assert call(body, head)[1]["error"]["code"] == -32020

    def test_mcp_name_is_checked_and_may_be_base64(self):
        body, head = modern("tools/call", {"name": "search", "arguments": {"query": "ribs"}})
        assert call(body, {**head, "Mcp-Name": "get_place"})[0] == 400
        encoded = "=?base64?{}?=".format(base64.b64encode(b"search").decode())
        assert call(body, {**head, "Mcp-Name": encoded})[0] == 200

    def test_a_request_without_client_capabilities_is_malformed(self):
        body, head = modern("tools/list")
        msg = json.loads(body)
        del msg["params"]["_meta"][mcp.CAPABILITIES_KEY]
        status, out = call(json.dumps(msg).encode(), head)
        assert (status, out["error"]["code"]) == (400, -32602)

    def test_an_unknown_method_is_404(self):
        status, body = call(*modern("resources/list"))
        assert (status, body["error"]["code"]) == (404, -32601)


class TestLegacy:
    def test_initialize_answers_the_asked_version_and_mints_no_session(self):
        status, body = call(*legacy("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                   "clientInfo": {"name": "c", "version": "1"}}))
        assert status == 200
        result = body["result"]
        assert result["protocolVersion"] == "2025-06-18"
        assert result["capabilities"]["tools"] == {"listChanged": False}
        assert "resultType" not in result
        # An unknown version gets our newest legacy one.
        _, body = call(*legacy("initialize", {"protocolVersion": "2024-11-05"}))
        assert body["result"]["protocolVersion"] == "2025-11-25"

    def test_the_initialized_notification_is_202_with_no_body(self):
        assert call(*legacy("notifications/initialized", rid=None)) == (202, None)

    def test_then_tools_work_without_per_request_metadata(self):
        status, body = call(*legacy("tools/call", {"name": "get_recipe", "arguments": {"name": "short ribs"}}))
        assert status == 200
        assert body["result"]["structuredContent"]["title"] == "Short ribs"

    def test_a_request_with_no_version_header_reads_as_2025_03_26(self):
        body, _ = legacy("tools/list")
        assert call(body, {})[0] == 200


class TestTransport:
    def test_another_site_cannot_drive_it_from_a_browser(self, monkeypatch):
        monkeypatch.setenv("ALLOWED_HOSTS", "super.example")
        body, head = modern("tools/list")
        assert call(body, {**head, "Origin": "https://evil.example", "Host": "super.example"})[0] == 403
        assert call(body, {**head, "Origin": "https://super.example", "Host": "super.example"})[0] == 200

    def test_a_rebound_name_cannot_drive_it(self, monkeypatch):
        # DNS rebinding: the page and the request both carry the attacker's name,
        # so Origin equals Host. The name has to be the server's own (review Nov 15 F1).
        monkeypatch.setenv("ALLOWED_HOSTS", "super.example")
        body, head = modern("tools/list")
        assert call(body, {**head, "Origin": "http://evil.example:8090", "Host": "evil.example:8090"})[0] == 403
        assert call(body, {**head, "Origin": "http://100.101.102.103:8090", "Host": "100.101.102.103:8090"})[0] == 200
        assert call(body, {**head, "Origin": "https://tower.tail1234.ts.net", "Host": "tower.tail1234.ts.net"})[0] == 200

    def test_garbage_is_a_parse_error(self):
        assert call(b"{nope", {})[1]["error"]["code"] == -32700
        assert call(b'[{"jsonrpc":"2.0"}]', {})[1]["error"]["code"] == -32600

    def test_calls_are_rate_limited_and_said_so(self):
        limiter = mcp.Limiter(per_minute=2, clock=lambda: 100.0)
        body, head = modern("tools/call", {"name": "whats_on", "arguments": {}})
        assert call(body, head, limiter=limiter)[1]["result"]["isError"] is False
        call(body, head, limiter=limiter)
        third = call(body, head, limiter=limiter)[1]["result"]
        assert third["isError"] is True and "a minute" in third["content"][0]["text"]


class TestTools:
    def tool(self, name, args, r=None):
        _, body = call(*modern("tools/call", {"name": name, "arguments": args}), r=r)
        return body["result"] if "result" in body else body

    def test_every_answer_matches_its_own_output_schema(self):
        schemas = {t["name"]: t["outputSchema"] for t in mcp.TOOLS}
        place = reach(place=lambda n: {"name": "Lilia", "section": "dining",
                                       "details": {"cuisine": "Italian", "starred": True, "price": None}})
        for name, args, r in (("whats_on", {"days": 3}, None), ("search", {"query": "ribs"}, None),
                              ("get_recipe", {"name": "ribs"}, None), ("get_place", {"name": "lilia"}, place)):
            result = self.tool(name, args, r)
            assert result["isError"] is False, result
            assert validates(result["structuredContent"], schemas[name]), (name, result["structuredContent"])
            # The spec's SHOULD: the same JSON as text, for clients that read only text.
            assert json.loads(result["content"][0]["text"]) == result["structuredContent"]

    def test_whats_on_reads_each_day_from_today(self):
        r = reach()
        days = self.tool("whats_on", {"days": 3}, r)["structuredContent"]["days"]
        assert r.calls == ["2026-11-04", "2026-11-05", "2026-11-06"]
        assert days[0]["dining"] == {"name": "Lilia", "time": "7:30pm", "status": "confirmed"}
        assert days[0]["meals"] == ["Short ribs"] and days[0]["trip"] is None

    def test_times_come_out_12_hour_as_the_app_shows_them(self):
        # The shapes Mexico City's itinerary had on 2026-10-28.
        trip_day = {**DAY,
                    "trip": {"name": "Mexico City", "title": "Coyoacán + Anahuacalli, Em's counter 21:30", "stops": [
                        {"name": "Breakfast", "time": "9:30", "starts": 570, "booking": "none-needed"},
                        {"name": "Em: counter at 21:30", "time": "21:30", "starts": 1290, "booking": "booked"},
                        {"name": "Lunch", "time": "Lunch", "starts": None, "booking": "none-needed"}]},
                    "dining": {"planned": {"name": "Lilia", "time": "19:30", "status": "confirmed"}},
                    "city": {"saved": [{"title": "Jazz", "time": "8:00 PM", "venue": "Public Records"}]}}
        day = self.tool("whats_on", {}, reach(day=lambda iso: trip_day))["structuredContent"]["days"][0]
        assert day["trip"]["title"] == "Coyoacán + Anahuacalli, Em's counter 9:30pm"
        assert [(s["name"], s["time"]) for s in day["trip"]["stops"]] == [
            ("Breakfast", "9:30am"), ("Em: counter at 9:30pm", "9:30pm"), ("Lunch", "Lunch")]
        assert day["dining"]["time"] == "7:30pm" and day["events"][0]["time"] == "8:00pm"

    def test_a_canceled_night_is_not_on(self):
        canceled = {**DAY, "dining": {"planned": {"name": "Lilia", "status": "cancelled"}}}
        days = self.tool("whats_on", {}, reach(day=lambda iso: canceled))["structuredContent"]["days"]
        assert days[0]["dining"] is None

    def test_bad_arguments_come_back_as_tool_errors_the_model_can_fix(self):
        for args in ({"days": 0}, {"days": 15}, {"days": True}, {"from": "next tuesday"}):
            result = self.tool("whats_on", args)
            assert result["isError"] is True, args
        assert self.tool("search", {"query": "  "})["isError"] is True
        missing = self.tool("get_recipe", {"name": "Beef Wellington"})
        assert missing["isError"] is True and "search" in missing["content"][0]["text"]

    def test_an_unknown_tool_is_a_protocol_error(self):
        out = self.tool("delete_everything", {})
        assert out["error"]["code"] == -32602

    def test_a_failing_section_says_so_and_names_nothing_inside(self):
        def broken(iso):
            raise RuntimeError("/data/secret/path.db is locked")
        result = self.tool("whats_on", {}, reach(day=broken))
        assert result["isError"] is True
        assert "secret" not in result["content"][0]["text"]

    def test_search_reports_which_sections_could_not_answer(self):
        out = self.tool("search", {"query": "ribs"})["structuredContent"]
        assert out["hits"][0]["title"] == "Short ribs" and out["unavailable"] == ["city"]


class TestPick:
    def test_exact_then_only_then_shortest(self):
        rows = [{"t": "Salmon"}, {"t": "Miso-honey salmon with soba"}, {"t": "Salmon tacos"}]
        assert mcp.pick(rows, "SALMON", "t")["t"] == "Salmon"
        assert mcp.pick(rows, "soba", "t")["t"] == "Miso-honey salmon with soba"
        assert mcp.pick(rows[1:], "salmon", "t")["t"] == "Salmon tacos"
        assert mcp.pick(rows, "beef", "t") is None


class TestNothingWrites:
    def test_the_reach_has_only_reads(self):
        """Read-only by construction: the tools can only call what a Reach
        holds, and a Reach holds four reads and a clock."""
        import dataclasses

        assert [f.name for f in dataclasses.fields(mcp.Reach)] == ["day", "search", "recipe", "place", "today"]
