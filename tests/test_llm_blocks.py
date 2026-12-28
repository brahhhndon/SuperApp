"""Personal content blocks (core/llm.py): an image, a PDF or a cited document
to the personal model, and nothing else.

What is pinned: the request goes to Anthropic with PERSONAL_MODEL, no
refusal fallback and no structured-output format; the hourly key and the
missing key stop it before any request; the ai_log line names the image or
PDF instead of carrying its base64; a cited text block is refused in a user
turn; a cited answer is read into lines with their citations. No network:
`httpx.post` is replaced.
"""

from __future__ import annotations

import pytest

from core import llm

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 32


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


@pytest.fixture
def sent(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRROR_DB_PATH", str(tmp_path / "mirror.db"))
    calls = []

    def install(payload, status_code=200):
        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append({"url": url, "headers": headers or {}, "json": json or {}})
            return FakeResponse(payload, status_code)

        monkeypatch.setattr(llm.httpx, "post", fake_post)
        return calls

    return install


CFG = llm.LLMConfig(anthropic_api_key="k", gemini_api_key="g", groq_api_key="q")


class TestImageType:
    @pytest.mark.parametrize("data,kind", [
        (JPEG, "image/jpeg"), (PNG, "image/png"), (b"RIFF\0\0\0\0WEBPVP8 ", "image/webp"),
        (b"GIF89a" + b"\0" * 10, "image/gif"), (b"\0\0\0\x18ftypheic\0\0\0\0", "image/heic"),
        (b"%PDF-1.7", None), (b"", None),
    ])
    def test_from_the_files_own_bytes(self, data, kind):
        assert llm.image_type(data) == kind

    def test_a_heic_block_is_refused(self):
        with pytest.raises(ValueError, match="JPEG, PNG, WebP or GIF"):
            llm.image_block(b"x", "image/heic")


class TestBlocks:
    def test_an_image_goes_to_the_personal_model_only(self, sent):
        calls = sent({"content": [{"type": "text", "text": '[{"kind": "recipe"}]'}]})
        model, reply = llm.call_personal_blocks(
            [llm.image_block(PNG, "image/png"), {"type": "text", "text": "file it"}], 600, CFG, feature="capture")
        assert (model, reply) == (llm.PERSONAL_MODEL, [{"kind": "recipe"}])
        body = calls[0]["json"]
        assert calls[0]["url"] == "https://api.anthropic.com/v1/messages" and len(calls) == 1
        assert body["model"] == llm.PERSONAL_MODEL == "claude-haiku-5-5"
        assert "fallbacks" not in body                        # a refusal never moves it to another model
        assert body["max_tokens"] == 600 + llm.PERSONAL_THINKING_ROOM
        assert body["messages"][0]["content"][0]["source"]["media_type"] == "image/png"

    def test_no_key_or_no_budget_sends_nothing(self, sent):
        calls = sent({"content": []})
        with pytest.raises(llm.ProviderError, match="ANTHROPIC_API_KEY"):
            llm.call_personal_blocks([{"type": "text", "text": "x"}], 10, llm.LLMConfig(gemini_api_key="g"))
        with pytest.raises(llm.ProviderError, match="hourly limit"):
            llm.call_personal_blocks([{"type": "text", "text": "x"}], 10, CFG,
                                     within_budget=lambda key: key != llm.PERSONAL_BUDGET_KEY)
        assert calls == []

    def test_the_log_names_the_image_and_keeps_no_base64(self, sent):
        from core import ai_log

        sent({"content": [{"type": "text", "text": "[]"}], "usage": {"input_tokens": 900, "output_tokens": 5}})
        block = llm.image_block(JPEG * 1000, "image/jpeg")
        llm.call_personal_blocks([block, {"type": "text", "text": "file it"}], 10, CFG, feature="capture")
        row = ai_log.recent()[0]
        assert (row["feature"], row["model"], row["outcome"], row["tokens_in"]) == (
            "capture", llm.PERSONAL_MODEL, "ok", 900)
        from core import records

        conn = records.connect()
        prompt = conn.execute("SELECT prompt FROM ai_log").fetchone()[0]
        conn.close()
        assert "[image image/jpeg" in prompt and "file it" in prompt
        assert block["source"]["data"][:40] not in prompt

    def test_a_refusal_fails_and_is_logged(self, sent):
        from core import ai_log

        sent({"content": [], "stop_reason": "refusal"})
        with pytest.raises(llm.ProviderError, match="declined"):
            llm.call_personal_blocks([{"type": "text", "text": "x"}], 10, CFG, feature="career")
        assert ai_log.recent()[0]["outcome"] == "refused"

    def test_a_refusal_keeps_its_category(self, sent):
        """Review Nov 20: the block path passed a string where the response goes,
        so its refusal lost stop_details.category."""
        sent({"content": [], "stop_reason": "refusal", "stop_details": {"category": "cyber"}})
        with pytest.raises(llm.ClaudeRefusal) as caught:
            llm.call_personal_blocks([{"type": "text", "text": "x"}], 10, CFG, feature="career")
        assert caught.value.category == "cyber" and "(cyber)" in str(caught.value)

    def test_a_pdf_is_a_base64_document(self):
        block = llm.pdf_block(b"%PDF-1.7", title="Review")
        assert block["source"] == {"type": "base64", "media_type": "application/pdf", "data": "JVBERi0xLjc="}
        assert block["title"] == "Review" and "citations" not in block


class TestCitations:
    ANSWER = {"content": [
        {"type": "text", "text": "Be at "},
        {"type": "text", "text": "the Ángel by 6pm", "citations": [
            {"type": "char_location", "cited_text": "Be at the Ángel de la Independencia by 6pm.",
             "document_index": 0, "start_char_index": 10, "end_char_index": 53}]},
        {"type": "text", "text": "\nAn uncited line"},
    ], "stop_reason": "end_turn"}

    def test_a_cited_document_and_its_answer_in_lines(self, sent):
        calls = sent(self.ANSWER)
        model, segments = llm.call_personal_cited(
            [llm.text_document_block("…note…"), {"type": "text", "text": "One line."}], 300, CFG, feature="gist")
        body = calls[0]["json"]
        assert body["messages"][0]["content"][0]["citations"] == {"enabled": True}
        assert "format" not in body.get("output_config", {})     # citations and a schema are a 400 together
        lines = llm.cited_lines(segments)
        assert [line["text"] for line in lines] == ["Be at the Ángel by 6pm", "An uncited line"]
        assert [c["cited_text"] for c in lines[0]["citations"]] == ["Be at the Ángel de la Independencia by 6pm."]
        assert lines[1]["citations"] == []

    def test_a_cited_answer_is_never_sent_back_in_a_user_turn(self, sent):
        calls = sent(self.ANSWER)
        with pytest.raises(ValueError, match="never sent back"):
            llm.call_personal_cited([self.ANSWER["content"][1], {"type": "text", "text": "and?"}], 10, CFG)
        assert calls == []

    def test_custom_content_chunks(self):
        block = llm.content_document_block(["one", "two"], title="Record")
        assert block["source"] == {"type": "content", "content": [{"type": "text", "text": "one"},
                                                                 {"type": "text", "text": "two"}]}
        assert block["citations"] == {"enabled": True}
