"""The selection step.

The test to read is `TestTheModelCannotWrite`. Everything else here is
housekeeping around one claim: the model returns an ordering, the text comes
from the database, and so a rewritten bullet is not something this code can
produce — not something it detects and rejects, something it cannot express.

The second most useful set is `TestTheMenuCannotLeak`. Archived and internal
rows are absent from what the model is shown rather than filtered out of its
answer. A menu that cannot contain them cannot produce them, which is a stronger
guarantee than a check afterwards and does not depend on the check being right.
"""

import pytest

from apps.career import tailor, verify


PROFILE = {
    "summaries": [
        {"target_key": None, "body": "The default opening."},
        {"target_key": "field-cto", "body": "The Field CTO opening."},
    ],
    "roles": [
        {
            "id": 1, "company": "Northwind", "title": "Global Field Architect",
            "presented_as": "", "started_on": "2026-01", "archived": 0,
            "achievements": [
                {"id": 10, "body": "Owns go-to-market strategy across four alliances.",
                 "confidence": "documented", "sensitivity": "public", "archived": 0,
                 "targets": {"field-cto": 10}},
                {"id": 11, "body": "Primary technology influencer for more than 25% of pipeline.",
                 "confidence": "remembered", "sensitivity": "public", "archived": 0,
                 "targets": {"field-cto": 9}},
                {"id": 12, "body": "An internal-only figure.",
                 "confidence": "documented", "sensitivity": "internal", "archived": 0,
                 "targets": {}},
                {"id": 13, "body": "A retired claim.",
                 "confidence": "documented", "sensitivity": "public", "archived": 1,
                 "targets": {}},
            ],
        },
        {
            "id": 2, "company": "Swift Creek", "title": "Property Manager",
            "presented_as": "", "started_on": "2005-08", "archived": 1,
            "achievements": [
                {"id": 20, "body": "Managed 300+ properties.",
                 "confidence": "documented", "sensitivity": "public", "archived": 0,
                 "targets": {}},
            ],
        },
    ],
}


class TestTheMenuCannotLeak:
    def test_an_archived_role_is_absent(self):
        ids = [c["id"] for c in tailor.candidates(PROFILE)]
        assert 20 not in ids, "an achievement under an archived role reached the menu"

    def test_an_archived_achievement_is_absent(self):
        ids = [c["id"] for c in tailor.candidates(PROFILE)]
        assert 13 not in ids

    def test_internal_is_absent_by_default(self):
        ids = [c["id"] for c in tailor.candidates(PROFILE)]
        assert 12 not in ids

    def test_internal_appears_only_on_opt_in(self):
        ids = [c["id"] for c in tailor.candidates(PROFILE, allow_internal=True)]
        assert 12 in ids

    def test_what_is_left_is_what_should_be(self):
        assert [c["id"] for c in tailor.candidates(PROFILE)] == [10, 11]

    def test_the_prompt_shows_evidence_beside_each_row(self):
        """The model is told which figures are weakly evidenced. It is also
        checked afterwards — saying it twice is cheap, relying on the saying
        is what is not."""
        prompt = tailor.build_prompt("A job.", tailor.candidates(PROFILE), "field-cto")
        assert "[11]" in prompt and "remembered" in prompt
        assert "must not be among the first three lines printed" in prompt

    def test_an_excluded_row_is_not_in_the_prompt_text_either(self):
        prompt = tailor.build_prompt("A job.", tailor.candidates(PROFILE), "field-cto")
        assert "internal-only" not in prompt
        assert "retired claim" not in prompt


class TestTheModelCannotWrite:
    """The design, stated as a test.

    A tailoring tool that asks for rewritten bullets gets bullets that read
    well and occasionally assert things you did not do. This one asks for an
    ordering, so the text is a database read and cannot differ from the
    database.
    """

    # The guarantee has two links and both need holding, which an earlier
    # version of this file missed: it asserted that a rewritten reply produced
    # stored text, but `_ids_from` had already reduced the reply to integers,
    # so `assemble` was never handed the text at all. Breaking `assemble` did
    # not fail the test. Each link is now tested on its own.

    def test_the_reply_is_reduced_to_integers(self):
        """Link one. Whatever a model sends, only ids leave this function —
        so nothing downstream is in a position to trust a string."""
        reply = [
            {"id": 10, "text": "Single-handedly owned ALL global alliances.", "why": "relevance"},
            {"id": 11, "text": "Drove 60% of company pipeline.", "why": "impact"},
        ]
        ids, _ = tailor._ids_from(reply, {c["id"]: c for c in tailor.candidates(PROFILE)})

        assert ids == [10, 11]
        assert all(isinstance(i, int) for i in ids), (
            "something other than an integer survived selection")

    def test_every_bullet_is_a_database_read(self):
        """Link two. `assemble` builds each bullet from the stored row, so the
        rendered text cannot differ from the database — the property that makes
        an altered bullet impossible rather than merely detectable."""
        document = tailor.assemble(PROFILE, [10, 11], "field-cto")

        stored = {
            a["id"]: a["body"]
            for r in PROFILE["roles"] for a in r["achievements"]
        }
        for bullet in document["bullets"]:
            assert bullet["text"] == stored[bullet["achievement_id"]]

    def test_the_two_links_together_drop_a_rewrite(self):
        """End to end, which is how it is actually used."""
        reply = [{"id": 10, "text": "Single-handedly owned ALL global alliances."},
                 {"id": 11, "text": "Drove 60% of company pipeline."}]
        ids, _ = tailor._ids_from(reply, {c["id"]: c for c in tailor.candidates(PROFILE)})
        rendered = " ".join(b["text"] for b in tailor.assemble(PROFILE, ids, "field-cto")["bullets"])

        assert "60%" not in rendered
        assert "Single-handedly" not in rendered
        assert "more than 25% of pipeline" in rendered

    def test_the_assembled_document_passes_provenance(self):
        """It has to, by construction — which is the point. If this ever fails,
        `assemble` has started trusting something it reads rather than the
        database."""
        achievements = [
            a for r in PROFILE["roles"] for a in r["achievements"]
        ]
        document = tailor.assemble(PROFILE, [10, 11], "field-cto")
        problems = verify.check_provenance(
            document, {a["id"]: a for a in achievements})
        assert problems == []

    def test_the_summary_is_the_stored_one(self):
        document = tailor.assemble(PROFILE, [10], "field-cto")
        assert document["summary"] == "The Field CTO opening."

    def test_an_untargeted_document_falls_back_to_the_default(self):
        document = tailor.assemble(PROFILE, [10], "solutions")
        assert document["summary"] == "The default opening."


class TestUnusableSelections:
    @pytest.fixture
    def allowed(self):
        return {c["id"]: c for c in tailor.candidates(PROFILE)}

    def test_an_invented_id_is_dropped_and_reported(self, allowed):
        ids, dropped = tailor._ids_from([{"id": 10}, {"id": 999}], allowed)
        assert ids == [10]
        assert any("999" in d for d in dropped)

    def test_an_id_that_was_kept_off_the_menu_is_dropped(self, allowed):
        """The internal row. Absent from the menu, so naming it is exactly the
        same kind of mistake as inventing one."""
        ids, dropped = tailor._ids_from([{"id": 12}, {"id": 10}], allowed)
        assert ids == [10]

    def test_a_duplicate_is_dropped(self, allowed):
        """Rendering the same bullet twice reads as a bug in the résumé rather
        than in the tool."""
        ids, dropped = tailor._ids_from([{"id": 10}, {"id": 10}], allowed)
        assert ids == [10]
        assert any("twice" in d for d in dropped)

    def test_bare_numbers_are_accepted_too(self, allowed):
        """Providers differ on whether they honor an object shape. The reply
        is still an ordering either way, and refusing it over its packaging
        would mean re-asking for something already correct."""
        assert tailor._ids_from([10, "11"], allowed)[0] == [10, 11]

    def test_order_is_preserved(self, allowed):
        assert tailor._ids_from([{"id": 11}, {"id": 10}], allowed)[0] == [11, 10]

    def test_junk_does_not_raise(self, allowed):
        ids, dropped = tailor._ids_from([None, {"nope": 1}, "abc", {"id": 10}], allowed)
        assert ids == [10]
        assert len(dropped) == 3


class TestSelectRefusesRatherThanGuesses:
    def test_no_candidates_is_its_own_kind_of_error(self):
        """So the route can answer 400 rather than 503. A provider failing and
        having nothing to say mean opposite things to whoever is waiting: one
        says try again in a minute, the other says go and write something down
        first."""
        with pytest.raises(tailor.NothingToTailor, match="no achievements"):
            tailor.select("A job.", [])

    def test_a_provider_failure_is_not_that(self, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("down")
        monkeypatch.setattr(tailor.corellm, "call_personal", boom)
        monkeypatch.setattr(
            tailor.corellm.LLMConfig, "from_env",
            staticmethod(lambda: type("C", (), {"configured_providers": lambda self: ("groq",)})()))

        with pytest.raises(tailor.TailorError) as caught:
            tailor.select("A job.", tailor.candidates(PROFILE))
        assert not isinstance(caught.value, tailor.NothingToTailor)

    def test_no_claude_key_is_an_error_that_names_it(self):
        with pytest.raises(tailor.TailorError, match="ANTHROPIC_API_KEY"):
            tailor.select("A job.", tailor.candidates(PROFILE),
                          config=tailor.corellm.LLMConfig(groq_api_key="k"))

    def test_a_reply_of_only_bad_ids_is_an_error(self, monkeypatch):
        """Better than an empty résumé that looks like a considered one."""
        monkeypatch.setattr(
            tailor.corellm, "call_personal",
            lambda *a, **k: ("groq", [{"id": 999}, {"id": 998}]))
        monkeypatch.setattr(
            tailor.corellm.LLMConfig, "from_env",
            staticmethod(lambda: type("C", (), {"configured_providers": lambda self: ("groq",)})()))

        with pytest.raises(tailor.TailorError, match="no usable ids"):
            tailor.select("A job.", tailor.candidates(PROFILE))

    def test_a_provider_failure_says_so(self, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("everything is on fire")

        monkeypatch.setattr(tailor.corellm, "call_personal", boom)
        monkeypatch.setattr(
            tailor.corellm.LLMConfig, "from_env",
            staticmethod(lambda: type("C", (), {"configured_providers": lambda self: ("groq",)})()))

        with pytest.raises(tailor.TailorError, match="Claude did not answer"):
            tailor.select("A job.", tailor.candidates(PROFILE))

    def test_the_limit_is_honored(self, monkeypatch):
        monkeypatch.setattr(
            tailor.corellm, "call_personal",
            lambda *a, **k: ("groq", [{"id": 10}, {"id": 11}]))
        monkeypatch.setattr(
            tailor.corellm.LLMConfig, "from_env",
            staticmethod(lambda: type("C", (), {"configured_providers": lambda self: ("groq",)})()))

        result = tailor.select("A job.", tailor.candidates(PROFILE), limit=1)
        assert result["ids"] == [10]


class TestCareerPromptsGoOnlyToClaude:
    """The menu the tailor sends carries claim text verbatim — including
    anything marked internal, when a caller opted in. An employment history
    goes to the paid personal model only, never a free tier, not even as a
    fallback (docs/specs/ai.md; decided 2026-10-25)."""

    def test_select_goes_to_claude(self, monkeypatch):
        seen = {"free": 0, "personal": 0}

        def free(*a, **k):
            seen["free"] += 1
            return "groq", [1]

        def personal(prompt, max_tokens, config, within_budget=None, effort="low", feature="personal"):
            seen["personal"] += 1
            return tailor.corellm.PERSONAL_MODEL, [1]

        monkeypatch.setattr(tailor.corellm, "call_free_provider", free)
        monkeypatch.setattr(tailor.corellm, "call_personal", personal)
        tailor.select("a job", [{"id": 1, "body": "A claim.", "role": "T — CTO",
                                 "confidence": "documented"}],
                      config=tailor.corellm.LLMConfig(groq_api_key="k", anthropic_api_key="a"))
        assert seen == {"free": 0, "personal": 1}


class TestTheCitedPass:
    """docs/specs/ai.md "Career tailoring": pass 1 is prose with citations, pass 2
    is built in code. Each line carries the record's sentence it cites; a line
    that cites nothing, or says more than its citation, is dropped."""

    JOB = "Field CTO for a partner ecosystem: go-to-market strategy and pipeline influence."

    @staticmethod
    def at(index, text):
        return {"type": "content_block_location", "cited_text": text, "document_index": 0,
                "start_block_index": index, "end_block_index": index + 1}

    def run(self, monkeypatch, segments, ids=(11, 10, 12, 13)):
        seen = {}

        def cited(content, max_tokens, config, within_budget=None, effort="low", feature="personal"):
            seen.update(content=content, feature=feature)
            return tailor.corellm.PERSONAL_MODEL, segments

        monkeypatch.setattr(tailor.corellm, "call_personal_cited", cited)
        monkeypatch.setattr(tailor.corellm, "call_personal", lambda *a, **k: pytest.fail("the cited path"))
        monkeypatch.setattr(tailor.corellm, "call_free_provider", lambda *a, **k: pytest.fail("never a free tier"))
        got = tailor.cite(self.JOB, tailor.candidates(PROFILE), list(ids),
                          config=tailor.corellm.LLMConfig(anthropic_api_key="a"))
        return got, seen

    def test_the_record_goes_as_cited_chunks_and_each_line_carries_its_source(self, monkeypatch):
        b11 = "Primary technology influencer for more than 25% of pipeline."
        b10 = "Owns go-to-market strategy across four alliances."
        got, seen = self.run(monkeypatch, [
            {"text": "Influenced more than 25% of pipeline as the primary technologist", "citations": [self.at(0, b11)]},
            {"text": "\n", "citations": []},
            {"text": b10, "citations": [self.at(1, b10)]},
            {"text": "\nGrew pipeline 40% for the Field CTO team", "citations": [self.at(0, b11)]},
            {"text": "\nA natural fit for this role", "citations": []},
        ])
        document, ask = seen["content"]
        # Internal (12) and archived (13) never leave: the chunks are 11 then 10, in the chosen order.
        assert [c["text"] for c in document["source"]["content"]] == [b11, b10]
        assert document["citations"] == {"enabled": True} and seen["feature"] == "career"
        assert "JOB POSTING\n" + self.JOB in ask["text"] and "JSON" in ask["text"]
        assert got["claims"] == [
            {"text": "Influenced more than 25% of pipeline as the primary technologist",
             "citations": [{"achievement_id": 11, "cited_text": b11}], "verbatim": False},
            {"text": b10, "citations": [{"achievement_id": 10, "cited_text": b10}], "verbatim": True},
        ]
        reasons = {r["text"]: r["reason"] for r in got["rejected"]}
        assert "40" in reasons["Grew pipeline 40% for the Field CTO team"]
        assert reasons["A natural fit for this role"] == "cites nothing in your record"

    def test_nothing_cited_is_an_error_not_an_empty_list(self, monkeypatch):
        with pytest.raises(tailor.TailorError, match="cites your record"):
            self.run(monkeypatch, [{"text": "A natural fit.", "citations": []}])

    def test_no_usable_id_sends_nothing(self, monkeypatch):
        with pytest.raises(tailor.NothingToTailor):
            self.run(monkeypatch, [], ids=(12, 13, 99))
