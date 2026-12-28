"""The career HTTP surface.

The class worth reading is `TestErrorsAreTheRightShape`. Three exception types
have to become three status codes, and the failure mode when they don't is a
validation message arriving as a 500 that tells the client nothing — which is
precisely what a résumé editor does *not* want when it refuses a date.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.career import db as career_db
from apps.career import tailor
from apps.career.routes import api_router


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(career_db, "DB_PATH", str(tmp_path / "career.db"))
    monkeypatch.setattr(career_db, "IMPORT_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(career_db, "_booted", False)
    career_db.boot()

    app = FastAPI()
    app.include_router(api_router, prefix="/api/career")
    return TestClient(app)


@pytest.fixture
def seeded(client):
    client.put("/api/career/profile", json={"full_name": "Alex Rivera"})
    role = client.post(
        "/api/career/roles",
        json={"company": "Northwind", "title": "Global Field Architect", "started_on": "2026-01"},
    ).json()["id"]
    achievement = client.post(
        "/api/career/roles/{}/achievements".format(role),
        json={"body": "Owns the alliance portfolio."},
    ).json()["id"]
    return {"client": client, "role": role, "achievement": achievement}


class TestTheEditorCanRoundTrip:
    def test_an_empty_section_answers_rather_than_erroring(self, client):
        """Every fresh box before an import. The editor has to render this."""
        body = client.get("/api/career/profile").json()
        assert body["profile"] is None
        assert body["roles"] == []
        assert len(body["targets"]) == 5

    def test_a_role_and_its_achievement_come_back_together(self, seeded):
        body = seeded["client"].get("/api/career/profile").json()

        assert body["profile"]["full_name"] == "Alex Rivera"
        assert body["roles"][0]["company"] == "Northwind"
        assert body["roles"][0]["achievements"][0]["body"] == "Owns the alliance portfolio."

    def test_targets_are_set_and_read_back(self, seeded):
        c = seeded["client"]
        response = c.put(
            "/api/career/achievements/{}/targets".format(seeded["achievement"]),
            json={"targets": {"field-cto": 10, "alliances": 8}},
        )
        assert response.status_code == 200

        body = c.get("/api/career/profile").json()
        assert body["roles"][0]["achievements"][0]["targets"] == {"field-cto": 10, "alliances": 8}

    def test_a_summary_round_trips(self, client):
        client.put("/api/career/summaries", json={"body": "The default opening."})
        client.put(
            "/api/career/summaries",
            json={"target_key": "field-cto", "body": "The Field CTO opening."},
        )

        summaries = client.get("/api/career/profile").json()["summaries"]
        assert {s["target_key"]: s["body"] for s in summaries} == {
            None: "The default opening.",
            "field-cto": "The Field CTO opening.",
        }

    def test_deleting_a_role_takes_its_achievements(self, seeded):
        c = seeded["client"]
        assert c.delete("/api/career/roles/{}".format(seeded["role"])).status_code == 200

        body = c.get("/api/career/profile").json()
        assert body["roles"] == []
        assert c.get("/api/career/stats").json()["achievements"] == 0

    def test_stats_surfaces_the_counts_the_guards_use(self, seeded):
        c = seeded["client"]
        c.post(
            "/api/career/roles/{}/achievements".format(seeded["role"]),
            json={"body": "Team of 15.", "confidence": "remembered"},
        )
        stats = c.get("/api/career/stats").json()
        assert stats["unverified"] == 1


class TestErrorsAreTheRightShape:
    def test_a_missing_row_is_404(self, client):
        assert client.put("/api/career/roles/4242", json={"company": "X"}).status_code == 404
        assert client.delete("/api/career/roles/4242").status_code == 404
        assert client.put(
            "/api/career/achievements/4242", json={"body": "x"}
        ).status_code == 404

    def test_an_achievement_on_a_missing_role_is_404(self, client):
        assert client.post(
            "/api/career/roles/4242/achievements", json={"body": "orphan"}
        ).status_code == 404

    def test_an_unknown_target_is_400_and_names_it(self, seeded):
        response = seeded["client"].put(
            "/api/career/achievements/{}/targets".format(seeded["achievement"]),
            json={"targets": {"cto-of-vibes": 1}},
        )
        assert response.status_code == 400
        assert "cto-of-vibes" in response.json()["detail"]

    def test_a_schema_refusal_is_400_not_500(self, client):
        """The one that matters. An impossible month is caught by a CHECK
        constraint, and an unmapped IntegrityError would surface as a 500 —
        an editor cannot tell a user what to fix from that."""
        response = client.post(
            "/api/career/roles",
            json={"company": "X", "title": "Y", "started_on": "2026-13"},
        )
        assert response.status_code == 400, response.text
        assert "refused" in response.json()["detail"]

    def test_an_unknown_confidence_is_400_not_500(self, seeded):
        response = seeded["client"].put(
            "/api/career/achievements/{}".format(seeded["achievement"]),
            json={"confidence": "vibes"},
        )
        assert response.status_code == 400

    def test_targets_must_be_an_object(self, seeded):
        response = seeded["client"].put(
            "/api/career/achievements/{}/targets".format(seeded["achievement"]),
            json={"targets": ["field-cto"]},
        )
        assert response.status_code == 400

    def test_an_empty_body_does_not_crash_any_write(self, seeded):
        """The merged suite fuzzes this too, but locally it is cheap and the
        failure it catches — a KeyError on a missing field becoming a 500 — is
        one route away at all times."""
        c, role = seeded["client"], seeded["role"]
        for method, path in [
            ("put", "/api/career/profile"),
            ("put", "/api/career/summaries"),
            ("put", "/api/career/roles/{}".format(role)),
            ("post", "/api/career/talks"),
            ("post", "/api/career/education"),
        ]:
            response = getattr(c, method)(path, json={})
            assert response.status_code < 500, "{} {} -> {}".format(
                method, path, response.status_code
            )


class TestTheNeverEmitList:
    def test_an_exclusion_can_be_added_and_read_back(self, client):
        created = client.post(
            "/api/career/exclusions",
            json={"phrase": "Property Management LLC", "reason": "never on a résumé"},
        )
        assert created.status_code == 201

        exclusions = client.get("/api/career/profile").json()["exclusions"]
        assert [e["phrase"] for e in exclusions] == ["Property Management LLC"]

    def test_the_same_phrase_twice_is_400_not_500(self, client):
        client.post("/api/career/exclusions", json={"phrase": "Acme Corp"})
        again = client.post("/api/career/exclusions", json={"phrase": "Acme Corp"})
        assert again.status_code == 400


class TestTailoring:
    """The pipeline end to end, with the model stubbed. What is being tested is
    the wiring around it: a refusal is a 503 and not a 500, a document comes
    back with its problems rather than instead of them, and nothing the model
    says becomes text."""

    @pytest.fixture
    def stub(self, monkeypatch):
        def use(reply):
            monkeypatch.setattr(
                tailor.corellm, "call_personal", lambda *a, **k: ("groq", reply))
            monkeypatch.setattr(
                tailor.corellm.LLMConfig, "from_env",
                staticmethod(lambda: type(
                    "C", (), {"configured_providers": lambda self: ("groq",)})()))
        return use

    JOB = "We are hiring a Field CTO to lead strategic technology alliances. " * 3

    def test_it_returns_a_document_built_from_the_database(self, seeded, stub):
        stub([{"id": seeded["achievement"], "why": "relevance"}])
        body = seeded["client"].post("/api/career/tailor", json={"job_text": self.JOB}).json()

        assert body["document"]["bullets"][0]["text"] == "Owns the alliance portfolio."
        assert body["problems"] == []
        assert body["provider"] == "groq"

    def test_a_rewritten_bullet_never_reaches_the_document(self, seeded, stub):
        """The design, through the route this time."""
        stub([{"id": seeded["achievement"], "text": "Owned EVERY alliance, globally."}])
        body = seeded["client"].post("/api/career/tailor", json={"job_text": self.JOB}).json()

        assert body["document"]["bullets"][0]["text"] == "Owns the alliance portfolio."
        assert "EVERY" not in str(body["document"])

    def test_an_invented_id_is_reported_not_rendered(self, seeded, stub):
        stub([{"id": 999}, {"id": seeded["achievement"]}])
        body = seeded["client"].post("/api/career/tailor", json={"job_text": self.JOB}).json()

        assert len(body["document"]["bullets"]) == 1
        assert any("999" in d for d in body["dropped"])

    def test_no_provider_is_503_not_500(self, seeded, monkeypatch):
        """Nothing is wrong with the request — a provider did not answer, and
        the distinction is what tells you whether retrying helps."""
        monkeypatch.setattr(
            tailor.corellm.LLMConfig, "from_env",
            staticmethod(lambda: type(
                "C", (), {"configured_providers": lambda self: ()})()))
        response = seeded["client"].post("/api/career/tailor", json={"job_text": self.JOB})
        assert response.status_code == 503

    def test_an_empty_posting_is_400(self, seeded):
        assert seeded["client"].post(
            "/api/career/tailor", json={"job_text": "too short"}).status_code == 400

    def test_problems_come_back_with_the_document_not_instead_of_it(self, seeded, stub):
        """A failing document is the most informative thing this app can show —
        it names which claim drifted. Hiding it behind an error would leave the
        only useful detail in a log."""
        c = seeded["client"]
        c.put("/api/career/achievements/{}".format(seeded["achievement"]),
              json={"confidence": "remembered"})
        stub([{"id": seeded["achievement"]}])

        body = c.post("/api/career/tailor", json={"job_text": self.JOB}).json()
        assert body["document"]["bullets"], "the document was withheld"
        assert any(p["code"] == "unverified_leads" for p in body["problems"])

    def test_an_older_role_ranked_first_does_not_hide_what_leads(self, seeded, stub):
        """The model put the remembered figure fourth; the page prints the
        newest role first, so it was the opening line and nothing said so."""
        c = seeded["client"]
        old = c.post("/api/career/roles", json={
            "company": "Contoso", "title": "Architect", "started_on": "2015-05", "ended_on": "2019-01"}).json()["id"]
        older = [c.post("/api/career/roles/{}/achievements".format(old), json={"body": b}).json()["id"]
                 for b in ("Built one thing.", "Built another.", "Built a third.")]
        c.put("/api/career/achievements/{}".format(seeded["achievement"]), json={"confidence": "remembered"})
        stub([{"id": i} for i in older + [seeded["achievement"]]])

        body = c.post("/api/career/tailor", json={"job_text": self.JOB}).json()
        assert [b["achievement_id"] for b in body["document"]["bullets"]] == [seeded["achievement"]] + older
        assert [p["code"] for p in body["problems"]] == ["unverified_leads"]

        # Saved from a page that still had the model's order: the same verdict.
        body["document"]["bullets"].append(body["document"]["bullets"].pop(0))
        saved = c.post("/api/career/documents", json={"document": body["document"]}).json()
        assert [p["code"] for p in saved["problems"]] == ["unverified_leads"]

    def test_a_long_posting_says_how_much_of_it_was_read(self, seeded, stub):
        stub([{"id": seeded["achievement"]}])
        c = seeded["client"]
        assert c.post("/api/career/tailor", json={"job_text": self.JOB}).json()["cut"] == ""
        cut = c.post("/api/career/tailor", json={"job_text": "x" * 20001}).json()["cut"]
        assert cut == "Only the first 20,000 of this posting's 20,001 characters were read."


class TestDocuments:
    @pytest.fixture
    def saved(self, seeded):
        c = seeded["client"]
        document = {
            "kind": "resume", "target": None, "summary": "An opening.",
            "bullets": [{"achievement_id": seeded["achievement"],
                         "text": "Owns the alliance portfolio."}],
        }
        response = c.post("/api/career/documents", json={
            "document": document, "company": "Acme", "role_title": "Field CTO"})
        assert response.status_code == 201, response.text
        return {**seeded, "document_id": response.json()["id"], "doc": document}

    def test_a_saved_document_is_verified_again_on_the_server(self, seeded):
        """The client is this app's own editor today, but "verified" is the
        claim the whole section exists to make — not one to take on trust from
        a request body."""
        response = seeded["client"].post("/api/career/documents", json={
            "document": {"kind": "resume", "bullets": [
                {"achievement_id": 999, "text": "Never approved."}]},
            "problems": [],
        })
        assert response.json()["verified"] is False
        assert any(p["code"] == "unknown_achievement" for p in response.json()["problems"])

    @pytest.mark.parametrize("where", ["role_title", "talk", "company", "education", "location"])
    def test_a_never_emit_phrase_is_caught_wherever_it_prints(self, seeded, where):
        """Only the document's own text was read, so a phrase in anything the
        renderer adds around it was printed on a page marked verified."""
        c, phrase = seeded["client"], "Acme Corp"
        c.post("/api/career/exclusions", json={"phrase": phrase})
        if where == "talk":
            c.post("/api/career/talks", json={"title": "Keynote for Acme Corp"})
        elif where == "company":
            c.put("/api/career/roles/{}".format(seeded["role"]), json={"company": phrase})
        elif where == "education":
            c.post("/api/career/education", json={"institution": phrase})
        elif where == "location":
            c.put("/api/career/profile", json={"full_name": "Alex Rivera", "location": phrase})
        got = c.post("/api/career/documents", json={
            "document": {"kind": "resume", "bullets": [
                {"achievement_id": seeded["achievement"], "text": "Owns the alliance portfolio."}]},
            "role_title": phrase if where == "role_title" else "Field CTO"}).json()
        assert got["verified"] is False
        assert [p["code"] for p in got["problems"]] == ["excluded_phrase"]

    def test_it_appears_in_the_list(self, saved):
        documents = saved["client"].get("/api/career/documents").json()["documents"]
        assert [d["company"] for d in documents] == ["Acme"]

    def test_it_renders_as_html(self, saved):
        response = saved["client"].get(
            "/api/career/documents/{}/html".format(saved["document_id"]))
        assert response.status_code == 200
        assert "Owns the alliance portfolio." in response.text
        assert "Alex Rivera" in response.text

    def test_the_pdf_route_says_why_when_it_cannot(self, saved, monkeypatch):
        """503 with a message about PDFs, not a 500 about a C library."""
        from apps.career import render
        monkeypatch.setattr(render, "_checked", True)
        monkeypatch.setattr(render, "_weasyprint", None)

        response = saved["client"].get(
            "/api/career/documents/{}/pdf".format(saved["document_id"]))
        assert response.status_code == 503
        assert "WeasyPrint" in response.json()["detail"]

    @pytest.mark.parametrize("company", ["McDonald’s", "Acme — EMEA", 'Say "hi"', "Müller\r\nX: y"])
    def test_a_name_outside_latin_1_still_downloads(self, seeded, monkeypatch, company):
        """Review (Nov 15): header values are Latin-1, so a curly apostrophe
        pasted from a posting made the PDF a 500 after it had rendered."""
        from apps.career import render
        monkeypatch.setattr(render, "to_pdf", lambda html: b"%PDF-1.4 fake")
        c = seeded["client"]
        doc = c.post("/api/career/documents", json={
            "document": {"kind": "resume", "target": None, "summary": "An opening.",
                         "bullets": [{"achievement_id": seeded["achievement"],
                                      "text": "Owns the alliance portfolio."}]},
            "company": company, "role_title": "CTO"})
        assert doc.status_code == 201, doc.text
        doc = doc.json()
        response = c.get("/api/career/documents/{}/pdf".format(doc["id"]))
        assert response.status_code == 200
        header = response.headers["content-disposition"]
        header.encode("latin-1")
        assert header.startswith('inline; filename="') and "filename*=UTF-8''" in header
        fallback = header.split('filename="', 1)[1].split('"', 1)[0]
        assert fallback.endswith(".pdf") and '"' not in fallback and "\n" not in header

    def test_the_editor_can_ask_before_offering_a_download(self, saved):
        assert "available" in saved["client"].get("/api/career/pdf-available").json()

    def test_a_missing_document_is_404(self, seeded):
        assert seeded["client"].get("/api/career/documents/4242").status_code == 404

    def test_it_records_which_claims_it_used(self, saved):
        citing = saved["client"].get(
            "/api/career/achievements/{}/documents".format(saved["achievement"])).json()
        assert [d["company"] for d in citing["documents"]] == ["Acme"]

    def test_the_record_survives_the_claim_being_deleted(self, saved):
        """The question this exists for: you correct a figure, and want to know
        which of the résumés you already sent said the old number."""
        c = saved["client"]
        assert c.delete("/api/career/achievements/{}".format(saved["achievement"])).status_code == 200

        citing = c.get(
            "/api/career/achievements/{}/documents".format(saved["achievement"])).json()
        assert [d["company"] for d in citing["documents"]] == ["Acme"]

    def test_the_stored_content_does_not_follow_later_edits(self, saved):
        """A document is a record of a claim made on a date. Re-rendering from
        today's rows would quietly change what you believe you sent."""
        c = saved["client"]
        c.put("/api/career/achievements/{}".format(saved["achievement"]),
              json={"body": "Completely different now."})

        stored = c.get("/api/career/documents/{}".format(saved["document_id"])).json()
        assert stored["content"]["bullets"][0]["text"] == "Owns the alliance portfolio."


class TestTranscriptsOverTheWire:
    def test_it_is_fetched_by_itself_and_not_with_the_list(self, client):
        talk = client.post("/api/career/talks",
                           json={"title": "Keynote", "transcript": "x" * 5000}).json()["id"]

        listed = client.get("/api/career/profile").json()["talks"][0]
        assert listed["transcript_chars"] == 5000
        assert "transcript" not in listed

        got = client.get("/api/career/talks/{}/transcript".format(talk))
        assert got.status_code == 200
        assert got.json()["transcript"] == "x" * 5000

    def test_an_unknown_talk_is_a_404(self, client):
        assert client.get("/api/career/talks/9999/transcript").status_code == 404

    def test_a_transcript_survives_an_edit_that_does_not_mention_it(self, client):
        """The editor sends the row it was opened on, and that row has no
        transcript in it. Fixing a typo in a title must not destroy the hour of
        speech behind it."""
        talk = client.post("/api/career/talks",
                           json={"title": "Keynote", "transcript": "Every word."}).json()["id"]

        client.put("/api/career/talks/{}".format(talk), json={"title": "Executive Keynote"})

        assert client.get(
            "/api/career/talks/{}/transcript".format(talk)).json()["transcript"] == "Every word."


class TestReorderingOverTheWire:
    def _three(self, client):
        role = client.post("/api/career/roles",
                           json={"company": "T", "title": "CTO", "started_on": "2026-01"}
                           ).json()["id"]
        ids = [client.post("/api/career/roles/{}/achievements".format(role),
                           json={"body": b}).json()["id"]
               for b in ("first", "second", "third")]
        return role, ids

    def test_a_new_order_is_applied_whole(self, client):
        role, ids = self._three(client)
        response = client.put(
            "/api/career/roles/{}/achievements/order".format(role),
            json={"ids": [ids[2], ids[0], ids[1]]})

        assert response.status_code == 200
        assert response.json()["reordered"] == 3
        bodies = [a["body"] for a in
                  client.get("/api/career/profile").json()["roles"][0]["achievements"]]
        assert bodies == ["third", "first", "second"]

    def test_talks_reorder_too(self, client):
        ids = [client.post("/api/career/talks", json={"title": t}).json()["id"]
               for t in ("A", "B", "C")]
        client.put("/api/career/talks/order", json={"ids": [ids[2], ids[1], ids[0]]})
        assert [t["title"] for t in client.get("/api/career/profile").json()["talks"]] \
            == ["C", "B", "A"]

    @pytest.mark.parametrize("payload", [
        {},                                  # nothing at all
        {"ids": "1,2,3"},                    # a string that looks like a list
        {"ids": [1, "2"]},                   # one of them is not a number
        {"ids": [1, 1]},                     # the same row twice
    ])
    def test_a_malformed_order_is_a_400_not_a_500(self, client, payload):
        """`{"ids": [1, 1]}` is the one worth naming: it is well-formed JSON of
        the right type, and applying it would give two rows the same position
        and drop whichever the client thought it had moved."""
        ids = [client.post("/api/career/talks", json={"title": t}).json()["id"]
               for t in ("A", "B")]
        assert ids
        assert client.put("/api/career/talks/order", json=payload).status_code == 400

    def test_an_id_from_another_role_is_a_404(self, client):
        role, ids = self._three(client)
        other = client.post("/api/career/roles",
                            json={"company": "S", "title": "ESA", "started_on": "2019-05"}
                            ).json()["id"]
        stranger = client.post("/api/career/roles/{}/achievements".format(other),
                               json={"body": "elsewhere"}).json()["id"]

        assert client.put(
            "/api/career/roles/{}/achievements/order".format(role),
            json={"ids": [ids[0], stranger]}).status_code == 404


class TestAnExclusionCanBePausedRatherThanDeleted:
    """Two different decisions, and only one of them is reversible. A phrase is
    usually here because of a specific employer, and "not for this document" is
    the common case — deleting to allow it once loses the reason it was added,
    which is the half you cannot reconstruct later."""

    def test_pausing_leaves_the_row_and_its_reason_behind(self, client):
        row = client.post("/api/career/exclusions",
                          json={"phrase": "Acme", "reason": "under NDA until 2027"}
                          ).json()["id"]

        client.put("/api/career/exclusions/{}".format(row), json={"active": False})

        listed = client.get("/api/career/profile").json()["exclusions"]
        assert len(listed) == 1
        assert listed[0]["active"] == 0
        assert listed[0]["reason"] == "under NDA until 2027"

    def test_a_paused_phrase_stops_being_checked(self, client):
        from apps.career import verify
        rows = [{"phrase": "Acme", "active": 0}]
        assert verify.check_exclusions("Acme was the client.", rows) == []

    def test_it_comes_back(self, client):
        row = client.post("/api/career/exclusions", json={"phrase": "Acme"}).json()["id"]
        client.put("/api/career/exclusions/{}".format(row), json={"active": False})
        client.put("/api/career/exclusions/{}".format(row), json={"active": True})
        assert client.get("/api/career/profile").json()["exclusions"][0]["active"] == 1


class TestALiteralPathIsNotEatenByAParameter:
    """The bug this class exists for: `PUT /talks/order` declared after
    `PUT /talks/{talk_id}` is never reached. FastAPI matches in declaration
    order, "order" is taken as a talk id, int coercion fails, and every request
    answers 422 — which does not read as a missing route, it reads as a bad
    request body. Both were written in the same afternoon and only the test
    caught it."""

    def test_the_literal_route_wins(self, client):
        talk = client.post("/api/career/talks", json={"title": "A"}).json()["id"]
        assert client.put("/api/career/talks/order", json={"ids": [talk]}).status_code == 200

    def test_every_literal_segment_is_declared_before_its_parameter(self):
        """Checked over the route table rather than by requesting each one, so
        it holds for routes added later. A literal that shadows nothing is
        fine; a literal declared after the parameter that swallows it is not."""
        from apps.career.routes import api_router

        seen = []
        for route in api_router.routes:
            parts = route.path.strip("/").split("/")
            for earlier, methods in seen:
                if len(earlier) != len(parts) or not (methods & set(route.methods or [])):
                    continue
                shadowed = all(
                    a == b or (a.startswith("{") and not b.startswith("{"))
                    for a, b in zip(earlier, parts))
                assert not shadowed, \
                    "{} is unreachable — {} is declared first".format(
                        route.path, "/".join(earlier))
            seen.append((parts, set(route.methods or [])))


class TestADocumentRecordsWhetherItWentAnywhere:
    def _saved(self, client, achievement, **extra):
        payload = {
            "company": "Acme", "role_title": "Field CTO",
            "document": {"kind": "resume", "summary": "An opening.",
                         "bullets": [{"achievement_id": achievement, "text": "A claim."}]},
        }
        payload.update(extra)
        return client.post("/api/career/documents", json=payload).json()["id"]

    def test_a_new_document_has_not_been_sent(self, seeded):
        client = seeded["client"]
        self._saved(client, seeded["achievement"])
        assert client.get("/api/career/documents").json()["documents"][0]["sent_at"] == ""

    def test_recording_that_it_was_sent(self, seeded):
        client = seeded["client"]
        doc = self._saved(client, seeded["achievement"])

        client.put("/api/career/documents/{}".format(doc), json={"sent_at": "2026-09-08"})

        assert client.get("/api/career/documents").json()["documents"][0]["sent_at"] == "2026-09-08"

    def test_a_date_that_is_not_one_is_a_400_rather_than_stored(self, seeded):
        """2026-13-01 sorts between December and the following January and is
        never noticed again. The schema refuses it; the route has to turn that
        into something the editor can show."""
        client = seeded["client"]
        doc = self._saved(client, seeded["achievement"])

        response = client.put("/api/career/documents/{}".format(doc), json={"sent_at": "2026-13-01"})
        assert response.status_code == 400
        assert client.get("/api/career/documents").json()["documents"][0]["sent_at"] == ""

    def test_it_can_be_unmarked(self, seeded):
        """Marking the wrong row is the likeliest mistake here, so undoing it
        must not require a database client."""
        client = seeded["client"]
        doc = self._saved(client, seeded["achievement"])
        client.put("/api/career/documents/{}".format(doc), json={"sent_at": "2026-09-08"})
        client.put("/api/career/documents/{}".format(doc), json={"sent_at": ""})
        assert client.get("/api/career/documents").json()["documents"][0]["sent_at"] == ""

    def test_one_marked_sent_is_not_removed_whatever_the_screen_asking_knew(self, seeded):
        """Marked sent on the phone, removed from a Mac still showing the old list."""
        client = seeded["client"]
        url = "/api/career/documents/{}".format(self._saved(client, seeded["achievement"]))
        client.put(url, json={"sent_at": "2026-09-08"})

        refused = client.delete(url)
        assert refused.status_code == 409
        assert "marked sent" in refused.json()["detail"]
        assert client.get(url).json()["sent_at"] == "2026-09-08"

        # Another layout, asked for from that same old list, leaves the date alone.
        client.put(url, json={"template": "modern"})
        assert client.delete(url).status_code == 409

        client.put(url, json={"sent_at": ""})
        assert client.delete(url).status_code == 200
        assert client.delete(url).status_code == 404

    def test_marking_one_that_was_just_removed_is_a_404(self, seeded):
        """Removed on one device; marked sent, or "Not sent" undone, on the other."""
        client = seeded["client"]
        url = "/api/career/documents/{}".format(self._saved(client, seeded["achievement"]))
        client.delete(url)
        assert client.put(url, json={"sent_at": "2026-09-08"}).status_code == 404

    def test_a_removal_between_the_look_and_the_write_is_a_404_too(self, seeded, monkeypatch):
        client = seeded["client"]
        doc = self._saved(client, seeded["achievement"])
        connect = career_db.connect

        class Raced:
            def __init__(self):
                self.conn = connect()

            def __getattr__(self, name):
                return getattr(self.conn, name)

            def execute(self, sql, *args):
                if sql.startswith("UPDATE documents"):
                    self.conn.execute("DELETE FROM documents WHERE id = ?", (doc,))
                return self.conn.execute(sql, *args)

        monkeypatch.setattr(career_db, "connect", Raced)
        assert client.put("/api/career/documents/{}".format(doc), json={"sent_at": "2026-09-08"}).status_code == 404

    def test_a_stored_document_cannot_have_its_text_rewritten(self, seeded):
        """The point of keeping the content is that it says what was sent. An
        editable stored document is one that agrees with whatever you last
        thought, which is the opposite of an audit trail — so `content`,
        `problems` and `verified` are outside the whitelist."""
        client = seeded["client"]
        doc = self._saved(client, seeded["achievement"])

        client.put("/api/career/documents/{}".format(doc), json={
            "content": {"bullets": []}, "verified": 1, "problems": [],
            "company": "Acme Corp",
        })

        stored = client.get("/api/career/documents/{}".format(doc)).json()
        assert stored["company"] == "Acme Corp"        # whitelisted, applied
        assert stored["content"]["bullets"]            # not whitelisted, untouched
        assert stored["verified"] == 0                 # still what verification said


class TestWhereAClaimHasAlreadyBeenAsserted:
    """The question that decides whether correcting a figure is housekeeping or
    a conversation: is the old number in something Acme has already read."""

    def test_a_claim_in_nothing_cites_nothing(self, seeded):
        client = seeded["client"]
        found = client.get(
            "/api/career/achievements/{}/documents".format(seeded["achievement"])).json()
        assert found["documents"] == []

    def test_it_names_the_documents_and_whether_they_went_out(self, seeded):
        client = seeded["client"]
        doc = client.post("/api/career/documents", json={
            "company": "Acme", "role_title": "Field CTO",
            "document": {"kind": "resume", "summary": "An opening.",
                         "bullets": [{"achievement_id": seeded["achievement"],
                                      "text": "Owns the alliance portfolio."}]},
        }).json()["id"]
        client.put("/api/career/documents/{}".format(doc), json={"sent_at": "2026-09-08"})

        found = client.get(
            "/api/career/achievements/{}/documents".format(seeded["achievement"])).json()
        assert len(found["documents"]) == 1
        assert found["documents"][0]["company"] == "Acme"
        assert found["documents"][0]["sent_at"] == "2026-09-08"

    def test_the_trail_outlives_the_claim(self, seeded):
        """`document_achievements` carries a bare id with no foreign key for
        exactly this. A résumé that said something is a fact about the past,
        and deleting the row does not unsend it."""
        client = seeded["client"]
        client.post("/api/career/documents", json={
            "company": "Acme",
            "document": {"kind": "resume", "summary": "s",
                         "bullets": [{"achievement_id": seeded["achievement"],
                                      "text": "Owns the alliance portfolio."}]},
        })
        client.delete("/api/career/achievements/{}".format(seeded["achievement"]))

        found = client.get(
            "/api/career/achievements/{}/documents".format(seeded["achievement"])).json()
        assert len(found["documents"]) == 1


class TestNothingInTheRepoIsUnreachable:
    """`repo.edit_document` existed for weeks with no route. The audit that was
    supposed to catch it checked the other direction — routes with no caller in
    the frontend — and a function with no route is invisible to that, because
    there is no route for the frontend to not call.

    A write nobody can reach is worse than a missing feature: it reads as
    finished in the repo layer and its tests pass."""

    def test_every_public_repo_function_is_called_from_routes(self):
        import inspect
        import re

        from apps.career import repo, routes

        source = inspect.getsource(routes)
        unreachable = [
            name for name, value in vars(repo).items()
            if not name.startswith("_")
            and inspect.isfunction(value)
            and value.__module__ == repo.__name__
            and not re.search(r"\brepo\.{}\b".format(name), source)
        ]
        assert unreachable == [], \
            "no route reaches: {}".format(", ".join(sorted(unreachable)))


RESUME_2019 = """
ALEX RIVERA
Brooklyn, NY · me@example.com · (555) 123-4567

PROFESSIONAL EXPERIENCE

Northwind — Global Field Architect
New York, NY                                    Jan 2026 – Present
• Owns the alliance portfolio across four partner ecosystems worldwide.
• Built the partner certification program from nothing in six months.
• Ran onboarding for 120 enterprise customers in the first year.

EDUCATION
"""


class TestComparingAnOldDocument:
    def test_a_run_is_stored_and_can_be_read_back(self, seeded):
        """A hundred and twenty comparisons is not a sitting. Held in a
        request, accepting three rows and closing the tab loses the rest and
        there is no way to know which three were done."""
        client = seeded["client"]
        created = client.post("/api/career/compare",
                              json={"label": "2019 résumé", "body": RESUME_2019})
        assert created.status_code == 201
        run = created.json()
        assert run["label"] == "2019 résumé"
        assert len(run["claims"]) == 3

        again = client.get("/api/career/compare/{}".format(run["id"])).json()
        assert [c["text"] for c in again["claims"]] == [c["text"] for c in run["claims"]]

    def test_the_document_itself_is_kept(self, seeded):
        """The comparison is only as good as the rules that produced it, and
        those change. Re-running last month's paste against this month's
        record is the difference between a tool and a one-shot."""
        client = seeded["client"]
        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        assert "PROFESSIONAL EXPERIENCE" in client.get(
            "/api/career/compare/{}".format(run["id"])).json()["body"]

    def test_headings_and_contact_lines_are_not_offered_for_review(self, seeded):
        client = seeded["client"]
        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        text = " ".join(c["text"] for c in run["claims"])
        assert "example.com" not in text
        assert "EDUCATION" not in text

    def test_nothing_is_written_to_the_record_by_comparing(self, seeded):
        client = seeded["client"]
        before = client.get("/api/career/profile").json()["roles"][0]["achievements"]
        client.post("/api/career/compare", json={"body": RESUME_2019})
        after = client.get("/api/career/profile").json()["roles"][0]["achievements"]
        assert len(after) == len(before)

    def test_a_document_with_no_claims_in_it_is_a_400(self, seeded):
        """A pasted contact block, or a page of headings. Storing an empty run
        would put a row in the list that answers nothing."""
        client = seeded["client"]
        response = client.post("/api/career/compare", json={
            "body": "EXPERIENCE\n" * 20 + "me@example.com\n" * 10})
        assert response.status_code == 400

    def test_too_little_to_read_is_a_400(self, seeded):
        assert client_post_short(seeded["client"]).status_code == 400

    def test_the_list_says_how_much_is_left(self, seeded):
        """"2019 résumé, 9 of 24 left" is what tells you where to pick up."""
        client = seeded["client"]
        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        pending = [c for c in run["claims"] if c["status"] == "pending"]
        client.put("/api/career/compare/claims/{}".format(pending[0]["id"]),
                   json={"status": "dismissed"})

        [listed] = client.get("/api/career/compare").json()["imports"]
        assert listed["claims"] == 3
        assert listed["pending"] == 2


def client_post_short(client):
    return client.post("/api/career/compare", json={"body": "Too short."})


class TestAcceptingOneComparison:
    def _run(self, client):
        return client.post("/api/career/compare", json={"body": RESUME_2019}).json()

    def _first(self, run, verdict):
        return next(c for c in run["claims"] if c["verdict"] == verdict)

    def test_accepting_writes_the_text_you_approved_not_the_text_on_the_paper(self, seeded):
        """"What you accept is stored as written" is the rule the whole section
        is built on, and a review queue is exactly where it would be easiest to
        quietly break — the obvious implementation copies `text` across."""
        client = seeded["client"]
        run = self._run(client)
        row = self._first(run, "missing")

        client.post("/api/career/compare/claims/{}/accept".format(row["id"]),
                    json={"role_id": seeded["role"], "body": "A better wording of it."})

        bodies = [a["body"] for a in
                  client.get("/api/career/profile").json()["roles"][0]["achievements"]]
        assert "A better wording of it." in bodies
        assert row["text"] not in bodies

    def test_the_paper_is_not_rewritten_by_accepting_it(self, seeded):
        client = seeded["client"]
        run = self._run(client)
        row = self._first(run, "missing")

        client.post("/api/career/compare/claims/{}/accept".format(row["id"]),
                    json={"role_id": seeded["role"], "body": "A better wording of it."})

        stored = client.get("/api/career/compare/{}".format(run["id"])).json()
        kept = next(c for c in stored["claims"] if c["id"] == row["id"])
        assert kept["text"] == row["text"]
        assert kept["status"] == "accepted"
        assert kept["promoted_to"].startswith("achievements:")

    def test_an_accepted_row_is_not_offered_again(self, seeded):
        client = seeded["client"]
        run = self._run(client)
        row = self._first(run, "missing")
        client.post("/api/career/compare/claims/{}/accept".format(row["id"]),
                    json={"role_id": seeded["role"], "body": "Kept."})

        pending = client.get(
            "/api/career/compare/{}?status=pending".format(run["id"])).json()["claims"]
        assert row["id"] not in [c["id"] for c in pending]

    def test_a_conflict_can_be_resolved_over_the_claim_it_matched(self, seeded):
        """Resolving a conflicting figure is correcting the claim you have, not
        adding a second one that says something different."""
        client = seeded["client"]
        run = client.post("/api/career/compare", json={
            "body": "PROFESSIONAL EXPERIENCE\n"
                    "• Owns the alliance portfolio and grew it 35% this year.\n"
                    "• Something else entirely about hiring in London offices.\n",
        }).json()
        row = run["claims"][0]

        client.post("/api/career/compare/claims/{}/accept".format(row["id"]),
                    json={"replace_id": seeded["achievement"],
                          "body": "Owns the alliance portfolio, grown 35% this year."})

        [claim] = [a for a in client.get("/api/career/profile").json()["roles"][0]["achievements"]
                   if a["id"] == seeded["achievement"]]
        assert claim["body"] == "Owns the alliance portfolio, grown 35% this year."

    def test_it_refuses_to_both_add_and_replace(self, seeded):
        client = seeded["client"]
        row = self._first(self._run(client), "missing")
        assert client.post(
            "/api/career/compare/claims/{}/accept".format(row["id"]),
            json={"role_id": seeded["role"], "replace_id": seeded["achievement"],
                  "body": "Which one?"}).status_code == 400

    def test_it_refuses_to_do_neither(self, seeded):
        client = seeded["client"]
        row = self._first(self._run(client), "missing")
        assert client.post(
            "/api/career/compare/claims/{}/accept".format(row["id"]),
            json={"body": "Into what?"}).status_code == 400

    def test_an_empty_body_is_refused_rather_than_written(self, seeded):
        client = seeded["client"]
        row = self._first(self._run(client), "missing")
        assert client.post(
            "/api/career/compare/claims/{}/accept".format(row["id"]),
            json={"role_id": seeded["role"], "body": "   "}).status_code == 400

    def test_dismissing_is_reversible(self, seeded):
        """Working through a hundred and twenty rows, the mistake you will make
        is setting aside something you meant to keep."""
        client = seeded["client"]
        row = self._first(self._run(client), "missing")

        client.put("/api/career/compare/claims/{}".format(row["id"]),
                   json={"status": "dismissed"})
        client.put("/api/career/compare/claims/{}".format(row["id"]),
                   json={"status": "pending"})

        run = client.get("/api/career/compare/{}?status=pending".format(
            row["import_id"])).json()
        assert row["id"] in [c["id"] for c in run["claims"]]

    def test_a_reopened_row_does_not_add_its_claim_twice(self, seeded):
        """Reopening forgot what accepting had written, so accepting again
        added the same line a second time."""
        client = seeded["client"]
        row = self._first(self._run(client), "missing")
        accept = "/api/career/compare/claims/{}/accept".format(row["id"])
        made = client.post(accept, json={"role_id": seeded["role"], "body": "First wording."}).json()["achievement_id"]

        reopened = client.put("/api/career/compare/claims/{}".format(row["id"]), json={"status": "pending"}).json()
        assert reopened["promoted_to"] == "achievements:{}".format(made)

        again = client.post(accept, json={"role_id": seeded["role"], "body": "Second wording."})
        assert again.status_code == 400 and "already in your record" in again.json()["detail"]
        assert client.post(accept, json={"replace_id": made, "body": "Second wording."}).status_code == 201
        bodies = [a["body"] for a in client.get("/api/career/profile").json()["roles"][0]["achievements"]]
        assert bodies.count("Second wording.") == 1 and "First wording." not in bodies

        # Once the claim is gone from the record, the line can be added again.
        client.delete("/api/career/achievements/{}".format(made))
        assert client.post(accept, json={"role_id": seeded["role"], "body": "Third wording."}).status_code == 201

    def test_accepting_through_the_status_route_is_refused(self, seeded):
        """It would mark the row accepted without writing anything — a claim
        you believe you kept and did not."""
        client = seeded["client"]
        row = self._first(self._run(client), "missing")
        assert client.put("/api/career/compare/claims/{}".format(row["id"]),
                          json={"status": "accepted"}).status_code == 400


class TestRerunning:
    def test_it_compares_the_same_paper_against_the_record_as_it_is_now(self, seeded):
        client = seeded["client"]
        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        missing = [c for c in run["claims"] if c["verdict"] == "missing"]
        assert missing

        # Accept one of them, then re-run: it should no longer be missing.
        client.post("/api/career/compare/claims/{}/accept".format(missing[0]["id"]),
                    json={"role_id": seeded["role"], "body": missing[0]["text"]})
        again = client.post("/api/career/compare/{}/rerun".format(run["id"])).json()

        row = next(c for c in again["claims"] if c["text"] == missing[0]["text"])
        assert row["verdict"] == "present"

    def test_the_first_run_is_left_alone(self, seeded):
        """What you already decided is a decision. A re-run that rewrote the
        old rows would quietly undo it."""
        client = seeded["client"]
        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        client.put("/api/career/compare/claims/{}".format(run["claims"][0]["id"]),
                   json={"status": "dismissed"})

        client.post("/api/career/compare/{}/rerun".format(run["id"]))

        first = client.get("/api/career/compare/{}".format(run["id"])).json()
        assert first["claims"][0]["status"] == "dismissed"
        assert len(client.get("/api/career/compare").json()["imports"]) == 2


class TestDeletingAComparison:
    def test_it_takes_its_rows_with_it(self, seeded):
        client = seeded["client"]
        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        client.delete("/api/career/compare/{}".format(run["id"]))

        assert client.get("/api/career/compare").json()["imports"] == []
        assert client.get("/api/career/compare/{}".format(run["id"])).status_code == 404

    def test_it_does_not_take_what_was_accepted_from_it(self, seeded):
        """The claims are yours now. Deleting the review must not delete the
        record it built."""
        client = seeded["client"]
        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        row = next(c for c in run["claims"] if c["verdict"] == "missing")
        client.post("/api/career/compare/claims/{}/accept".format(row["id"]),
                    json={"role_id": seeded["role"], "body": "Kept from the 2019 version."})

        client.delete("/api/career/compare/{}".format(run["id"]))

        bodies = [a["body"] for a in
                  client.get("/api/career/profile").json()["roles"][0]["achievements"]]
        assert "Kept from the 2019 version." in bodies

    def test_the_front_page_says_how_much_is_left_to_review(self, seeded):
        """A review queue nobody can see from the front page is a review queue
        nobody finishes."""
        client = seeded["client"]
        assert client.get("/api/career/stats").json()["to_review"] == 0

        run = client.post("/api/career/compare", json={"body": RESUME_2019}).json()
        assert client.get("/api/career/stats").json()["to_review"] == len(run["claims"])

        client.put("/api/career/compare/claims/{}".format(run["claims"][0]["id"]),
                   json={"status": "dismissed"})
        assert client.get("/api/career/stats").json()["to_review"] == len(run["claims"]) - 1


class TestPreviewingALayout:
    """Judging a design does not need the tailor. Going through it costs a
    model call and gives you six bullets, which is the one length at which
    every layout looks fine."""

    def test_it_draws_the_whole_record(self, seeded):
        client = seeded["client"]
        client.post("/api/career/roles/{}/achievements".format(seeded["role"]),
                    json={"body": "A second claim nobody selected."})

        html = client.get("/api/career/preview").text
        assert "Owns the alliance portfolio." in html
        assert "A second claim nobody selected." in html

    def test_it_writes_nothing(self, seeded):
        client = seeded["client"]
        client.get("/api/career/preview?template=modern")
        assert client.get("/api/career/documents").json()["documents"] == []

    def test_each_layout_draws_differently(self, seeded):
        client = seeded["client"]
        drawn = {name: client.get("/api/career/preview?template={}".format(name)).text
                 for name in ("classic", "compact", "modern")}
        assert len(set(drawn.values())) == 3

    def test_an_internal_claim_is_not_in_a_preview(self, seeded):
        """Internal is opt-in per document, and a preview is not a document —
        so there is nothing to opt in with. It stays out."""
        client = seeded["client"]
        hidden = client.post("/api/career/roles/{}/achievements".format(seeded["role"]),
                             json={"body": "Something under NDA.",
                                   "sensitivity": "internal"}).json()["id"]
        assert hidden
        assert "Something under NDA." not in client.get("/api/career/preview").text

    def test_an_archived_claim_is_not_in_a_preview(self, seeded):
        client = seeded["client"]
        old = client.post("/api/career/roles/{}/achievements".format(seeded["role"]),
                          json={"body": "A retired figure.", "archived": 1}).json()["id"]
        assert old
        assert "A retired figure." not in client.get("/api/career/preview").text

    def test_an_empty_record_previews_rather_than_erroring(self, client):
        """The state of a fresh box, and the moment you are most likely to
        click a layout to see what the thing even looks like."""
        response = client.get("/api/career/preview")
        assert response.status_code == 200
        assert response.text.startswith("<!doctype")

    def test_the_layouts_are_listed_for_the_picker(self, client):
        body = client.get("/api/career/templates").json()
        assert body["default"] == "classic"
        assert {t["key"] for t in body["templates"]} == {"classic", "compact", "modern"}
        assert all(t["label"] and t["blurb"] for t in body["templates"])


class TestADocumentRemembersItsLayout:
    def test_it_is_stored_with_the_document(self, seeded):
        client = seeded["client"]
        doc = client.post("/api/career/documents", json={
            "company": "Acme", "template": "modern",
            "document": {"kind": "resume", "summary": "s",
                         "bullets": [{"achievement_id": seeded["achievement"],
                                      "text": "Owns the alliance portfolio."}]},
        }).json()["id"]

        assert client.get("/api/career/documents").json()["documents"][0]["template"] == "modern"
        assert "Helvetica Neue" in client.get(
            "/api/career/documents/{}/html".format(doc)).text

    def test_it_defaults_rather_than_drawing_nothing(self, seeded):
        client = seeded["client"]
        client.post("/api/career/documents", json={
            "document": {"kind": "resume", "summary": "s",
                         "bullets": [{"achievement_id": seeded["achievement"],
                                      "text": "Owns the alliance portfolio."}]}})
        assert client.get("/api/career/documents").json()["documents"][0]["template"] == "classic"

    def test_the_layout_can_be_changed_afterwards(self, seeded):
        """The text of a stored document is fixed — it is what was sent. The
        layout is not the same kind of fact, and re-rendering an old résumé in
        a new design to see how it reads is a reasonable thing to want."""
        client = seeded["client"]
        doc = client.post("/api/career/documents", json={
            "document": {"kind": "resume", "summary": "s",
                         "bullets": [{"achievement_id": seeded["achievement"],
                                      "text": "Owns the alliance portfolio."}]}}).json()["id"]

        client.put("/api/career/documents/{}".format(doc), json={"template": "compact"})
        assert client.get("/api/career/documents").json()["documents"][0]["template"] == "compact"


class TestUploadingAFile:
    """One route for every caller. The comparison and the transcript box want
    the same thing — text in a box a person then edits — and the accept step
    afterwards is unchanged, which is the whole reason a file is allowed in at
    all."""

    def _docx(self, paragraphs):
        import io

        import docx

        document = docx.Document()
        for line in paragraphs:
            document.add_paragraph(line)
        buffer = io.BytesIO()
        document.save(buffer)
        return buffer.getvalue()

    def test_a_word_file_comes_back_as_text(self, client):
        body = self._docx(["ALEX RIVERA", "Grew the pipeline 35% across four ecosystems."])
        response = client.post(
            "/api/career/files/read",
            files={"upload": ("resume-2019.docx", body,
                              "application/vnd.openxmlformats-officedocument."
                              "wordprocessingml.document")})

        assert response.status_code == 200
        got = response.json()
        assert got["filename"] == "resume-2019.docx"
        assert got["kind"] == "docx"
        assert "Grew the pipeline 35%" in got["text"]

    def test_it_writes_nothing(self, client):
        client.post("/api/career/files/read",
                    files={"upload": ("resume.docx", self._docx(["A claim."]), "application/x")})
        assert client.get("/api/career/compare").json()["imports"] == []
        assert client.get("/api/career/profile").json()["talks"] == []

    def test_an_unreadable_file_is_a_400_that_says_what_to_do(self, client):
        """Not a 500. An unreadable file is a fact about the file, and the
        message is shown to a person."""
        response = client.post(
            "/api/career/files/read",
            files={"upload": ("resume.doc", b"\xd0\xcf\x11\xe0", "application/msword")})
        assert response.status_code == 400
        assert "Save As .docx" in response.json()["detail"]

    def test_the_text_it_returns_is_what_the_comparison_takes(self, client):
        """The round trip that matters: file in, text out, comparison from the
        text — with the line structure the claim splitter needs intact."""
        body = self._docx([
            "ALEX RIVERA",
            "b@example.com · (555) 123-4567",
            "PROFESSIONAL EXPERIENCE",
            "Grew the alliance pipeline by 35% across four partner ecosystems.",
            "Built the partner certification program from nothing in six months.",
            "Ran onboarding for 120 enterprise customers in the first year.",
        ])
        text = client.post(
            "/api/career/files/read",
            files={"upload": ("resume-2019.docx", body, "application/x")}).json()["text"]

        run = client.post("/api/career/compare",
                          json={"label": "2019 résumé", "body": text}).json()
        assert len(run["claims"]) == 3
        assert all("example.com" not in c["text"] for c in run["claims"])

    def test_a_big_file_is_not_read_whole_and_the_parse_leaves_the_loop(self, client, monkeypatch):
        """Review (Nov 15): the whole upload was read before the size check,
        and pypdf ran on the event loop every section shares."""
        import asyncio

        from starlette.datastructures import UploadFile

        from apps.career import files
        asked, ran = [], []
        real_read = UploadFile.read
        real_parse = files.read

        async def spy(self, size=-1):
            asked.append(size)
            return await real_read(self, size)

        def fake_read(filename, data):
            try:
                asyncio.get_running_loop()
                ran.append("on the loop")
            except RuntimeError:
                ran.append("in a thread")
            return real_parse(filename, data)

        monkeypatch.setattr(UploadFile, "read", spy)
        monkeypatch.setattr(files, "MAX_BYTES", 100)
        monkeypatch.setattr(files, "read", fake_read)
        response = client.post("/api/career/files/read",
                               files={"upload": ("notes.txt", b"x" * 5000, "text/plain")})
        assert response.status_code == 400 and "limit" in response.json()["detail"]
        assert asked == [101]
        assert ran == ["in a thread"]

    def test_it_fills_a_transcript(self, client):
        talk = client.post("/api/career/talks", json={"title": "Keynote"}).json()["id"]
        text = client.post(
            "/api/career/files/read",
            files={"upload": ("transcript.txt",
                              ("So the thing we kept finding was this. " * 40).encode(),
                              "text/plain")}).json()["text"]

        client.put("/api/career/talks/{}".format(talk), json={"transcript": text})
        assert client.get(
            "/api/career/talks/{}/transcript".format(talk)).json()["transcript"] == text


class TestCareerSpendsFromTheSharedPot:
    """It did not, for months. `within_budget` defaulted to None and no route
    passed one, so career's calls neither counted against the window that
    dining, kitchen and city draw on nor had a floor reserved for them — the
    exact double-spend `core/budget.py` was written to end, reintroduced by a
    feature added after it."""

    def test_every_model_call_is_metered(self, seeded):
        import inspect

        from apps.career import routes as career_routes

        source = inspect.getsource(career_routes)
        for call in ("tailor.select(", "writer.propose(", "writer.extract("):
            start = source.index(call)
            # The argument list, however it is wrapped.
            window = source[start:start + 400]
            assert "within_budget=_within_budget" in window.split(")")[0] + ")", call

    def test_it_is_charged_to_career_and_not_to_someone_else(self, monkeypatch):
        from apps.career import routes as career_routes

        seen = {}

        def fake(provider, feature=None, limit=None):
            seen["provider"] = provider
            seen["feature"] = feature
            return True

        monkeypatch.setattr(career_routes.corebudget, "within_budget", fake)

        assert career_routes._within_budget("groq") is True
        assert seen == {"provider": "groq", "feature": "career"}

    def test_career_has_a_floor_so_a_roundup_cannot_starve_it(self):
        from core import budget as budget_module

        assert budget_module.FLOORS.get("career", 0) > 0


class TestExtractingFromAPdf:
    """POST /sources/extract-file: the PDF itself to Claude, its text layer for
    the checks, the upload limits of /files/read, nothing written."""

    def test_a_pdf_is_read_as_a_document_and_writes_nothing(self, client, monkeypatch):
        from apps.career import writer
        from apps.career.tests.test_files import a_pdf

        seen = {}

        def blocks(content, max_tokens, config, within_budget=None, effort="low", feature="personal"):
            seen["content"] = content
            return "claude-haiku-5-5", [{"text": "Cut setup time from 9 days to 2.", "role_id": None,
                                         "quote": "cut setup time from 9 days to 2"}]

        monkeypatch.setattr(writer.corellm, "call_personal_blocks", blocks)
        pdf = a_pdf(["Annual review, 2025.", "Alex rebuilt the onboarding flow and cut setup time from 9 days to 2.",
                     "Alex mentors two engineers and runs the weekly design review for the platform team."])
        got = client.post("/api/career/sources/extract-file",
                          files={"upload": ("review.pdf", pdf, "application/pdf")})
        assert got.status_code == 200, got.text
        assert got.json()["facts"][0]["text"] == "Cut setup time from 9 days to 2."
        assert seen["content"][0]["source"]["media_type"] == "application/pdf"
        assert all(not r.get("achievements") for r in client.get("/api/career/profile").json()["roles"])

    def test_not_a_pdf_or_a_scan_is_a_400_before_any_model(self, client, monkeypatch):
        from apps.career import writer
        from apps.career.tests.test_files import a_pdf

        monkeypatch.setattr(writer.corellm, "call_personal_blocks", lambda *a, **k: pytest.fail("refused first"))
        word = client.post("/api/career/sources/extract-file", files={"upload": ("r.docx", b"PK\x03\x04", "x")})
        assert word.status_code == 400 and "only a PDF" in word.json()["detail"]
        empty = client.post("/api/career/sources/extract-file",
                            files={"upload": ("scan.pdf", a_pdf(["p. 1"]), "application/pdf")})
        assert empty.status_code == 400 and "scan" in empty.json()["detail"]

    def test_a_big_file_is_refused_at_the_files_limit(self, client, monkeypatch):
        from apps.career import files

        monkeypatch.setattr(files, "MAX_BYTES", 50)
        big = client.post("/api/career/sources/extract-file",
                          files={"upload": ("big.pdf", b"%PDF-1.4" + b"0" * 100, "application/pdf")})
        assert big.status_code == 400 and "limit" in big.json()["detail"]


class TestTheCitedTailoring:
    def test_lines_come_back_with_their_source_and_nothing_is_written(self, seeded, monkeypatch):
        from apps.career import tailor

        client = seeded["client"]
        body = "Owns the alliance portfolio."

        def cited(content, max_tokens, config, within_budget=None, effort="low", feature="personal"):
            assert [c["text"] for c in content[0]["source"]["content"]] == [body]
            return "claude-haiku-5-5", [{"text": "Owned the alliance portfolio end to end", "citations": [
                {"type": "content_block_location", "cited_text": body, "start_block_index": 0, "end_block_index": 1}]}]

        monkeypatch.setattr(tailor.corellm, "call_personal_cited", cited)
        got = client.post("/api/career/tailor/cited", json={
            "job_text": "A partner alliances lead for a growing platform company.",
            "ids": [seeded["achievement"], 999, "x", True]})
        assert got.status_code == 200, got.text
        assert got.json()["claims"][0]["citations"] == [{"achievement_id": seeded["achievement"], "cited_text": body}]
        assert client.get("/api/career/documents").json()["documents"] == []

    def test_a_short_posting_or_no_ids_is_a_400(self, seeded):
        client = seeded["client"]
        assert client.post("/api/career/tailor/cited", json={"job_text": "short", "ids": [1]}).status_code == 400
        assert client.post("/api/career/tailor/cited", json={
            "job_text": "A partner alliances lead for a growing platform company.", "ids": []}).status_code == 400


class TestANoteIsRemembered:
    def test_accepting_one_does_not_call_it_documented(self, seeded):
        c = seeded["client"]
        for sent, stored in (({}, "remembered"), ({"confidence": "documented"}, "documented")):
            note = c.post("/api/career/notes", json={"body": "Grew it."}).json()["id"]
            made = c.post("/api/career/notes/{}/promote".format(note), json={
                "body": "Grew it.", "role_id": seeded["role"], **sent}).json()["id"]
            rows = c.get("/api/career/profile").json()["roles"][0]["achievements"]
            assert next(a for a in rows if a["id"] == made)["confidence"] == stored

    def test_a_note_drawn_from_a_document_says_so(self, seeded):
        c = seeded["client"]
        c.post("/api/career/notes", json={"body": "Mine.", "words_from": "document"})
        c.post("/api/career/sources/keep", json={"body": "The model's."})
        assert {n["body"]: n["words_from"] for n in c.get("/api/career/notes").json()["notes"]} == {
            "Mine.": "", "The model's.": "document"}
