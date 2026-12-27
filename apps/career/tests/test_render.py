"""Rendering a verified document.

Two things here are load-bearing rather than cosmetic.

`TestItStaysImportableWithoutWeasyPrint` is the reason the import is deferred:
WeasyPrint binds to cairo, pango and gdk-pixbuf, which live in the container
image and not in a local virtualenv. A module-level import would not make PDFs
unavailable, it would make the career section unimportable — and the whole test
suite imports it.

`TestNothingUnverifiedIsRendered` holds the boundary. Rendering is not the place
to decide what may be said, and a renderer that quietly drops a bullet it does
not recognize would hide exactly the failure the verifier exists to surface.
"""

import re

import pytest

from apps.career import render


PROFILE = {
    "profile": {
        "full_name": "Alex Rivera", "location": "Brooklyn, NY",
        "email": "b@example.com", "linkedin": "linkedin.com/in/x",
    },
    "roles": [
        {"id": 1, "company": "Northwind & Co", "title": "Global Field Architect",
         "presented_as": "", "location": "New York, NY",
         "started_on": "2026-01", "ended_on": "", "archived": 0,
         "achievements": [
             {"id": 10, "body": "Owns strategy across four alliances."},
             {"id": 11, "body": "Led a team of two directly and nine indirectly."},
         ]},
        {"id": 2, "company": "Contoso", "title": "Enterprise Solution Architect",
         "presented_as": "", "location": "New York, NY",
         "started_on": "2019-05", "ended_on": "2021-01", "archived": 0,
         "achievements": [{"id": 20, "body": "Retained after the acquisition."}]},
    ],
    "education": [{"credential": "B.S. Information Science", "institution": "UNC Chapel Hill"}],
}

DOCUMENT = {
    "kind": "resume", "target": "field-cto", "summary": "An opening line.",
    "bullets": [
        {"achievement_id": 20, "text": "Retained after the acquisition."},
        {"achievement_id": 10, "text": "Owns strategy across four alliances."},
        {"achievement_id": 11, "text": "Led a team of two directly and nine indirectly."},
    ],
}


class TestTheDocumentSurvivesRendering:
    def test_every_bullet_appears(self):
        out = render.to_html(DOCUMENT, PROFILE)
        for bullet in DOCUMENT["bullets"]:
            assert bullet["text"] in out

    def test_roles_are_newest_first_whatever_order_the_bullets_arrived_in(self):
        """The tailor orders by relevance; a résumé reads reverse-chronological.
        Both are true at once — roles are sorted, bullets within a role keep the
        tailor's order."""
        out = render.to_html(DOCUMENT, PROFILE)
        assert out.index("Global Field Architect") < out.index("Enterprise Solution Architect")

    def test_bullets_keep_the_tailors_order_inside_a_role(self):
        out = render.to_html(DOCUMENT, PROFILE)
        assert out.index("Owns strategy") < out.index("Led a team")

    def test_a_current_role_reads_as_present(self):
        out = render.to_html(DOCUMENT, PROFILE)
        assert "Jan 2026 – Present" in out

    def test_dates_are_not_parsed_through_datetime(self):
        """"2026-01" through `strptime` in a New York container resolves to UTC
        midnight and lands in December 2025. This repo has shipped that bug
        twice already, in Today.jsx and in the career editor."""
        assert render._month("2026-01") == "Jan 2026"
        assert "2025" not in render._month("2026-01")

    def test_a_malformed_month_is_left_alone(self):
        assert render._month("2026-13") == "2026-13"
        assert render._month("present") == "present"
        assert render._month("") == ""

    def test_an_ampersand_in_a_company_name_does_not_eat_the_line(self):
        """Not an injection defense — everything here came from this app's own
        forms. It is an ampersand in "Northwind & Co" silently truncating the
        rest of the element."""
        out = render.to_html(DOCUMENT, PROFILE)
        assert "Northwind &amp; Co" in out
        assert "Northwind & Co<" not in out

    def test_the_summary_is_rendered(self):
        assert "An opening line." in render.to_html(DOCUMENT, PROFILE)

    def test_education_and_talks_are_optional(self):
        bare = render.to_html(DOCUMENT, {"profile": {"full_name": "X"}, "roles": []})
        assert "Education" not in bare
        assert "Speaking" not in bare

    def test_talks_appear_when_given(self):
        out = render.to_html(DOCUMENT, PROFILE, talks=[
            {"title": "Unstoppable Business", "venue": "Northwind Connections", "happened_on": "2026"}])
        assert "Unstoppable Business" in out
        assert "Northwind Connections" in out


class TestNothingUnverifiedIsRendered:
    def test_a_bullet_citing_an_unknown_row_is_not_drawn(self):
        """It cannot be: the renderer looks the role up by achievement id, and
        an id it does not know has no role to sit under. That is a consequence
        of the structure rather than a check — the verifier is what refuses
        such a document, well before this point."""
        document = dict(DOCUMENT, bullets=[
            {"achievement_id": 999, "text": "Something nobody approved."}])
        out = render.to_html(document, PROFILE)
        assert "Something nobody approved" not in out

    def test_the_renderer_does_not_invent_a_section_for_orphans(self):
        document = dict(DOCUMENT, bullets=[{"achievement_id": 999, "text": "Orphan."}])
        out = render.to_html(document, PROFILE)
        assert "Experience" not in out


class TestItStaysImportableWithoutWeasyPrint:
    """The reason the import is deferred. Locally there is no cairo, and a
    module-level import would make the career section unimportable rather than
    making PDFs unavailable."""

    def test_the_module_imports_regardless(self):
        assert callable(render.to_html)
        assert callable(render.available)

    def test_html_works_whether_or_not_pdf_does(self):
        out = render.to_html(DOCUMENT, PROFILE)
        assert out.startswith("<!doctype html>")

    def test_asking_is_cheap_and_answers_the_same_way_twice(self):
        render.reset()
        assert render.available() is render.available()

    def test_a_missing_library_is_a_clear_error_not_an_importerror(self, monkeypatch):
        """So a route can offer the HTML instead of returning a 500 whose
        message is about a C library nobody asked about."""
        render.reset()
        monkeypatch.setattr(render, "_checked", True)
        monkeypatch.setattr(render, "_weasyprint", None)

        with pytest.raises(render.PdfUnavailable, match="cairo"):
            render.to_pdf("<html></html>")

    def test_it_renders_a_pdf_where_the_library_exists(self):
        """Skipped locally, runs in the image. The assertion is deliberately
        crude — a real PDF starts with %PDF, and anything that does is enough
        to prove the binding works."""
        if not render.available():
            pytest.skip("WeasyPrint not installed here — it is in the container image")

        pdf = render.to_pdf(render.to_html(DOCUMENT, PROFILE))
        assert pdf.startswith(b"%PDF")
        assert len(pdf) > 1000


class TestPrintRules:
    """Small things that only show up on paper."""

    def test_a_role_is_not_split_across_pages(self):
        assert "page-break-inside: avoid" in render.STYLES

    def test_a_heading_does_not_end_a_page(self):
        assert "page-break-after: avoid" in render.STYLES

    def test_it_is_sized_for_letter_not_a4(self):
        assert re.search(r"@page\s*\{[^}]*size:\s*Letter", render.STYLES)


class TestATalkThatHappenedMoreThanOnce:
    """One line with three facts in it. Dropping any of them loses the thing
    that makes it worth listing."""

    @pytest.mark.parametrize("talk,expected", [
        ({"happened_on": "2024", "through": "2026", "times": 15, "regions": 5},
         " (2024–2026, 15×, 5 regions)"),
        ({"happened_on": "2026", "through": "", "times": 12, "regions": 12},
         " (2026, 12×, 12 regions)"),
        ({"happened_on": "2026", "through": "2026", "times": 1, "regions": 1},
         " (2026)"),
        ({"happened_on": "", "through": "", "times": 1, "regions": 0},
         ""),
    ])
    def test_it_reads_the_way_it_should(self, talk, expected):
        assert render.talk_detail(talk) == expected

    def test_the_machinery_is_invisible_for_a_one_off(self):
        """Most talks happened once. A row that says "1×, 1 region" is noise
        dressed as precision."""
        assert render.talk_detail({"happened_on": "2026", "times": 1, "regions": 1}) == " (2026)"

    def test_a_span_that_does_not_move_is_a_single_year(self):
        assert render.talk_detail(
            {"happened_on": "2026", "through": "2026", "times": 3}) == " (2026, 3×)"

    def test_it_appears_in_the_rendered_document(self):
        out = render.to_html(DOCUMENT, PROFILE, talks=[{
            "title": "Northwind Converge World Tour", "venue": "Northwind",
            "happened_on": "2024", "through": "2026", "times": 15, "regions": 5}])
        assert "2024–2026, 15×, 5 regions" in out


class TestTheSpeakingSectionActuallyReachesPaper:
    """`talks=` and `headline=` were parameters no caller passed.

    The Talks tab collected thirty-eight rows, its order was described as
    controlling what a résumé lists first, and no résumé this app produced had
    a speaking section on it at all. The test above — `test_talks_appear_when_
    given` — passed `talks=` directly and was green throughout, which is the
    whole lesson: a test that exercises a path no caller takes proves the
    function works and nothing about the app.

    So this asserts against the route, not the renderer.
    """

    def test_a_rendered_document_has_the_speaking_section_on_it(self, tmp_path, monkeypatch):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from apps.career import db as career_db
        from apps.career.routes import api_router

        monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "career.db"))
        monkeypatch.setattr(career_db, "IMPORT_PATH", str(tmp_path / "absent.json"))
        monkeypatch.setattr(career_db, "_booted", False)
        career_db.boot()

        app = FastAPI()
        app.include_router(api_router, prefix="/api/career")
        client = TestClient(app)

        role = client.post("/api/career/roles", json={
            "company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01",
        }).json()["id"]
        claim = client.post("/api/career/roles/{}/achievements".format(role),
                            json={"body": "Owns the alliance portfolio."}).json()["id"]
        client.post("/api/career/talks", json={
            "title": "Unstoppable Business", "venue": "Northwind Connections",
            "happened_on": "2024", "through": "2026", "times": 15, "regions": 5})
        document = client.post("/api/career/documents", json={
            "company": "Acme", "role_title": "Field CTO",
            "document": {"kind": "resume", "summary": "An opening.",
                         "bullets": [{"achievement_id": claim,
                                      "text": "Owns the alliance portfolio."}]},
        }).json()["id"]

        html = client.get("/api/career/documents/{}/html".format(document)).text
        assert "Unstoppable Business" in html
        assert "2024–2026, 15×, 5 regions" in html
        # And the title being pitched for, under the name.
        assert "Field CTO" in html

    def test_an_archived_talk_is_not_on_it(self, tmp_path, monkeypatch):
        """Archived means "kept, but never offered to a résumé". The renderer
        prints whatever list it is handed, so the filtering has to happen at
        the caller — which is exactly the sort of thing that gets forgotten
        when a parameter is wired up late."""
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from apps.career import db as career_db
        from apps.career.routes import api_router

        monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "career.db"))
        monkeypatch.setattr(career_db, "IMPORT_PATH", str(tmp_path / "absent.json"))
        monkeypatch.setattr(career_db, "_booted", False)
        career_db.boot()

        app = FastAPI()
        app.include_router(api_router, prefix="/api/career")
        client = TestClient(app)

        role = client.post("/api/career/roles", json={
            "company": "Northwind", "title": "CTO", "started_on": "2026-01"}).json()["id"]
        claim = client.post("/api/career/roles/{}/achievements".format(role),
                            json={"body": "A claim."}).json()["id"]
        client.post("/api/career/talks", json={"title": "Retired Keynote", "archived": 1})
        document = client.post("/api/career/documents", json={
            "document": {"kind": "resume", "summary": "s",
                         "bullets": [{"achievement_id": claim, "text": "A claim."}]},
        }).json()["id"]

        assert "Retired Keynote" not in client.get(
            "/api/career/documents/{}/html".format(document)).text


class TestTheLayouts:
    """Three skins over one base. The base is not taste — it is the page size
    and the rules that stop a role splitting across a page break."""

    def test_every_layout_keeps_the_print_rules(self):
        for name in render.TEMPLATES:
            css = render.styles_for(name)
            assert "page-break-inside: avoid" in css, name
            assert "page-break-after: avoid" in css, name
            assert re.search(r"@page\s*\{[^}]*size:\s*Letter", css), name

    def test_every_layout_actually_differs(self):
        """Three names over one stylesheet would be a picker that does
        nothing, which is worse than one layout honestly offered."""
        drawn = {name: render.to_html(DOCUMENT, PROFILE, template=name)
                 for name in render.TEMPLATES}
        assert len(set(drawn.values())) == len(render.TEMPLATES)

    def test_the_content_is_the_same_whichever_layout_it_is_in(self):
        for name in render.TEMPLATES:
            out = render.to_html(DOCUMENT, PROFILE, template=name)
            for bullet in DOCUMENT["bullets"]:
                assert bullet["text"] in out, name

    def test_an_unknown_layout_draws_rather_than_raising(self):
        """A document stored under a layout that has since been renamed is
        still a record of something that was sent. Refusing to draw it because
        a stylesheet moved would lose the wrong thing."""
        assert render.styles_for("a-layout-that-was-deleted") == render.styles_for("classic")
        assert render.to_html(DOCUMENT, PROFILE, template="nonsense").startswith("<!doctype")

    def test_the_old_constant_still_names_the_default(self):
        assert render.STYLES == render.styles_for(render.DEFAULT_TEMPLATE)


class TestTheWordsOnThePage:
    def test_they_are_everything_that_prints_a_line_at_a_time(self):
        profile = {
            "profile": {"full_name": "Alex Rivera", "email": "alex@example.com"},
            "roles": [{"id": 1, "company": "Smith & Sons", "title": "Architect", "location": "Leeds",
                       "started_on": "2020-01", "ended_on": "",
                       "achievements": [{"id": 5, "body": "Built it."}]}],
            "education": [{"credential": "BA", "institution": "State"}],
        }
        page = render.to_html(
            {"summary": "An\nopening.", "target": "field-cto", "bullets": [{"achievement_id": 5, "text": "Built it."}]},
            profile, headline="Field CTO", talks=[{"title": "World Tour", "venue": "Expo", "happened_on": "2024"}])
        lines = render.printed_text(page).split("\n")
        for line in ("Alex Rivera", "Field CTO", "alex@example.com", "An opening.", "Smith & Sons · Leeds",
                     "Built it.", "World Tour — Expo (2024)", "BA — State"):
            assert line in lines
        assert not any("font" in line or "field-cto" in line for line in lines)
