"""Review 2026-11-20: the Career findings."""

from __future__ import annotations

import pytest

from apps.career.tests.test_files import a_pdf
from apps.career.tests.test_routes import client, seeded  # noqa: F401

LINES = ["Annual review, 2025.", "Alex rebuilt the onboarding flow and cut setup time from 9 days to 2.",
         "Alex mentors two engineers and runs the weekly design review for the platform team."]


# ── #6: a limit that is not a number was a 500 ───────────────────────────────

class TestTheTailorLimit:
    @pytest.mark.parametrize("limit", ["ten", [5], {"n": 5}])
    def test_a_limit_that_is_not_a_number_is_a_400(self, seeded, monkeypatch, limit):
        from apps.career import tailor

        monkeypatch.setattr(tailor, "select", lambda *a, **k: pytest.fail("refused first"))
        got = seeded["client"].post("/api/career/tailor",
                                    json={"job_text": "We are hiring a Field CTO. " * 4, "limit": limit})
        assert got.status_code == 400 and "limit" in got.json()["detail"]


# ── #7: a PDF past Claude's page cap was sent whole ──────────────────────────

class TestTheCareerPdfPageCap:
    def test_a_pdf_reports_its_pages(self):
        from apps.career import files

        assert files.read("review.pdf", a_pdf(LINES))["pages"] == 1
        assert files.read("notes.txt", b"plain words")["pages"] is None

    def test_a_pdf_past_the_cap_is_read_as_its_text_alone(self, client, monkeypatch):
        from apps.career import files, writer

        monkeypatch.setattr(files, "MAX_PDF_PAGES", 0)
        monkeypatch.setattr(writer.corellm, "call_personal_blocks", lambda *a, **k: pytest.fail("sent whole"))
        seen = {}

        def text_only(prompt, *a, **k):
            seen["prompt"] = prompt
            return "claude-haiku-5-5", [{"text": "Cut setup time from 9 days to 2.", "role_id": None,
                                         "quote": "cut setup time from 9 days to 2"}]

        monkeypatch.setattr(writer.corellm, "call_personal", text_only)
        got = client.post("/api/career/sources/extract-file",
                          files={"upload": ("review.pdf", a_pdf(LINES), "application/pdf")})
        assert got.status_code == 200, got.text
        assert "cut setup time from 9 days to 2" in seen["prompt"]
        assert got.json()["facts"][0]["text"] == "Cut setup time from 9 days to 2."


# ── a role_id that is not a number was a 500 (found while fixing #6) ─────────

class TestThePromoteRoleId:
    @pytest.mark.parametrize("role_id", [[1], "first", {"id": 1}])
    def test_a_role_id_that_is_not_a_number_is_a_400(self, seeded, role_id):
        got = seeded["client"].post("/api/career/notes/1/promote",
                                    json={"body": "Shipped the thing.", "role_id": role_id})
        assert got.status_code == 400 and "role_id" in got.json()["detail"]
