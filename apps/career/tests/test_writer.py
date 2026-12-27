"""The propose step — the one place a model writes prose that can reach the
record, and the checks that stand between it and doing so.

`TestItCannotInventFacts` is the module. The prompt asks the model not to make
things up; these are what make that true of the output. A candidate that
introduces a figure or a company the note never mentioned is dropped whole,
never trimmed — a bullet with an invented number removed is still a bullet
written by something willing to invent one, and the next one it writes gets no
more trust for having been edited.
"""

import contextlib

import pytest

from apps.career import writer


def stub(monkeypatch, reply, provider="groq"):
    monkeypatch.setattr(
        writer.corellm, "call_personal", lambda *a, **k: (provider, reply))
    monkeypatch.setattr(
        writer.corellm.LLMConfig, "from_env",
        staticmethod(lambda: type("C", (), {"configured_providers": lambda self: ("groq",)})()))


NOTE = ("I was responsible for the Globex partnership. It started out badly "
        "— they saw us as a competitor. By the end we were one of their top "
        "partners and we were selling together.")


class TestItCannotInventFacts:
    def test_an_invented_figure_drops_the_candidate(self, monkeypatch):
        """The note has no numbers, so neither may the bullet."""
        stub(monkeypatch, [
            "Reversed a competitive standoff into a top-tier Globex partnership.",
            "Grew the Globex partnership to 40% of company pipeline.",
        ])
        result = writer.propose(NOTE)

        assert len(result["candidates"]) == 1
        assert "40%" not in result["candidates"][0]
        assert any("40%" in r["reason"] for r in result["rejected"])

    def test_an_invented_company_drops_the_candidate(self, monkeypatch):
        stub(monkeypatch, [
            "Reversed a competitive standoff into a top-tier Globex partnership.",
            "Built joint Globex and Microsoft co-selling motions from nothing.",
        ])
        result = writer.propose(NOTE)

        assert len(result["candidates"]) == 1
        assert any("Microsoft" in r["reason"] for r in result["rejected"])

    def test_a_figure_already_in_the_note_is_allowed(self, monkeypatch):
        """The check is against fabrication, not against numbers. A note that
        says 25% may become a bullet that says 25%."""
        note = "We went from nothing to 25% of pipeline over about six months."
        stub(monkeypatch, ["Grew the partnership to 25% of company pipeline in six months."])

        assert writer.propose(note)["candidates"] == [
            "Grew the partnership to 25% of company pipeline in six months."]

    def test_the_candidate_is_dropped_whole_not_trimmed(self, monkeypatch):
        """Editing the invented part out would keep a sentence written by
        something willing to invent, and hand it the credibility of having
        passed a check."""
        stub(monkeypatch, ["Grew it to 40% of pipeline while reversing a standoff."])

        with pytest.raises(writer.WriterError, match="invented"):
            writer.propose(NOTE)

    def test_a_sentence_initial_word_is_not_a_proper_noun(self, monkeypatch):
        """The first word of a sentence is capitalized by grammar, not by
        meaning. An earlier version treated it as a name and carried a growing
        list of exceptions — The, This, Owned, Led — which still rejected a
        candidate reading "One thing." for naming a company called One."""
        stub(monkeypatch, ["One thing.", "Another thing.", "Reversed a standoff."])
        assert len(writer.propose(NOTE, count=3)["candidates"]) == 3

    def test_the_blind_spot_is_known(self, monkeypatch):
        """Written down rather than pretended away: a candidate that *opens*
        with an invented company passes this check. It is the rarer shape — a
        model inserts "at Microsoft" mid-sentence far more readily than it
        starts a bullet with one — and the number check and the accept step
        both still stand behind it."""
        stub(monkeypatch, ["Microsoft named us partner of the year."])
        assert writer.propose(NOTE)["candidates"] == ["Microsoft named us partner of the year."]

        # Mid-sentence, which is how it actually shows up, is caught.
        stub(monkeypatch, ["Named partner of the year by Microsoft."])
        with pytest.raises(writer.WriterError):
            writer.propose(NOTE)

    def test_ordinary_sentence_openers_are_not_proper_nouns(self, monkeypatch):
        """Without this every candidate is rejected for starting with a capital
        letter, which would make the whole feature look broken rather than
        careful."""
        stub(monkeypatch, [
            "Reversed a competitive standoff into a flagship partnership.",
            "Turned a competitor relationship into a co-selling one.",
            "Established the partnership end to end.",
        ])
        assert len(writer.propose(NOTE)["candidates"]) == 3

    def test_rejections_are_reported_not_swallowed(self, monkeypatch):
        """A model that keeps inventing figures is worth knowing about. Silently
        returning one of three candidates looks like a model that is merely
        unhelpful."""
        stub(monkeypatch, [
            "Reversed a competitive standoff into a flagship partnership.",
            "Drove $12M in joint pipeline.",
        ])
        result = writer.propose(NOTE)

        assert len(result["rejected"]) == 1
        assert "$12m" in result["rejected"][0]["reason"].lower()


class TestWhatComesBack:
    def test_a_leading_bullet_character_is_stripped(self, monkeypatch):
        stub(monkeypatch, ["- Reversed a competitive standoff.", "• Turned it around."])
        assert writer.propose(NOTE)["candidates"] == [
            "Reversed a competitive standoff.", "Turned it around."]

    def test_duplicates_collapse(self, monkeypatch):
        stub(monkeypatch, ["Reversed a standoff.", "Reversed a standoff."])
        assert writer.propose(NOTE)["candidates"] == ["Reversed a standoff."]

    def test_junk_entries_are_skipped(self, monkeypatch):
        stub(monkeypatch, [None, "", 42, {"nope": 1}, "Reversed a standoff."])
        assert writer.propose(NOTE)["candidates"] == ["Reversed a standoff."]

    def test_the_count_is_capped(self, monkeypatch):
        stub(monkeypatch, ["One thing.", "Another thing.", "That thing.", "This thing."])
        assert len(writer.propose(NOTE, count=2)["candidates"]) == 2

    def test_the_provider_is_reported(self, monkeypatch):
        stub(monkeypatch, ["Reversed a standoff."], provider="cerebras")
        assert writer.propose(NOTE)["provider"] == "cerebras"


class TestItRefusesRatherThanGuesses:
    def test_an_empty_note_is_an_error(self):
        with pytest.raises(writer.WriterError, match="nothing to rewrite"):
            writer.propose("   ")

    def test_no_claude_key_is_an_error_that_names_it(self):
        """Career goes only to Claude (phase 4.9): free keys alone are not enough,
        and the message names the one line of .env that is."""
        with pytest.raises(writer.WriterError, match="ANTHROPIC_API_KEY"):
            writer.propose(NOTE, config=writer.corellm.LLMConfig(groq_api_key="k", mistral_api_key="k"))

    def test_a_provider_failure_says_so(self, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("everything is on fire")
        monkeypatch.setattr(writer.corellm, "call_personal", boom)
        monkeypatch.setattr(
            writer.corellm.LLMConfig, "from_env",
            staticmethod(lambda: type("C", (), {"configured_providers": lambda self: ("groq",)})()))

        with pytest.raises(writer.WriterError, match="Claude did not answer"):
            writer.propose(NOTE)

    def test_every_candidate_being_rejected_says_which_way_it_failed(self, monkeypatch):
        """"Nothing came back" and "everything it sent invented something" are
        different problems with different fixes."""
        stub(monkeypatch, ["Grew it 40%.", "Added $3M."])
        with pytest.raises(writer.WriterError, match="invented something"):
            writer.propose(NOTE)


class TestThePrompt:
    def test_it_names_the_role_when_there_is_one(self):
        prompt = writer.build_prompt(
            NOTE, {"company": "Northwind", "title": "Field CTO", "presented_as": ""})
        assert "Northwind" in prompt and "Field CTO" in prompt

    def test_it_forbids_inventing_figures(self):
        assert "If the note has no number, the bullet has no number" in writer.build_prompt(NOTE)

    def test_it_asks_for_results_not_remits(self):
        """The actual job. Saying it in the prompt is cheap; the check on the
        way out is what makes the other rules true, but this one is a matter of
        taste and can only be asked for."""
        assert "remit" in writer.build_prompt(NOTE)


REVIEW = ("Alex consistently exceeded expectations this year. He rebuilt the "
          "Globex relationship from scratch after it had stalled, and by Q3 "
          "we were running joint pitches with their field team. He also took over "
          "the analyst briefings, which had been ad hoc, and turned them into a "
          "quarterly cadence. A pleasure to work with. He is well regarded across "
          "the partner org.")

ROLES = [
    {"id": 1, "company": "Northwind", "title": "Field CTO", "presented_as": "",
     "started_on": "2026-01", "ended_on": ""},
    {"id": 2, "company": "Contoso", "title": "Architect", "presented_as": "",
     "started_on": "2019-05", "ended_on": "2021-01"},
]


class TestExtraction:
    """Pulling facts out of something already written.

    This is where the depth actually comes from. A performance review, a
    recommendation or an interview transcript is full of things you would never
    put on a résumé, because you do not think of them as achievements —
    somebody else already wrote them down about you.
    """

    def test_a_field_that_is_not_words_is_skipped_not_a_crash(self, monkeypatch):
        good = "Rebuilt a stalled Globex relationship into joint field pitches."
        stub(monkeypatch, [{"text": ["a", "list"], "quote": "x"}, {"text": 7},
                           {"text": good, "role_id": 1, "quote": ["not", "words"]}])
        facts = writer.extract(REVIEW, ROLES)["facts"]
        assert [(f["text"], f["quote"]) for f in facts] == [(good, "")]

    def test_facts_come_back_attributed(self, monkeypatch):
        stub(monkeypatch, [
            {"text": "Rebuilt a stalled Globex relationship into joint field pitches.",
             "role_id": 1, "quote": "rebuilt the Globex relationship from scratch"},
        ])
        result = writer.extract(REVIEW, ROLES)

        assert result["facts"][0]["role_id"] == 1
        assert "Globex" in result["facts"][0]["text"]

    def test_an_invented_figure_is_rejected_here_too(self, monkeypatch):
        """Same contract as `propose`. The review gives no numbers, so neither
        may anything drawn from it."""
        stub(monkeypatch, [
            {"text": "Rebuilt the Globex relationship, worth $8M in joint pipeline.",
             "role_id": 1, "quote": "rebuilt the Globex relationship"},
            {"text": "Turned ad hoc analyst briefings into a quarterly cadence.",
             "role_id": 1, "quote": "turned them into a quarterly cadence"},
        ])
        result = writer.extract(REVIEW, ROLES)

        assert len(result["facts"]) == 1
        assert any("$8m" in r["reason"].lower() for r in result["rejected"])

    def test_a_quote_that_is_not_in_the_document_is_dropped(self, monkeypatch):
        """The citation is what makes a fact checkable. One that cannot be
        found is decoration, and decoration that looks like evidence is worse
        than none — so the fact survives and the false quote does not."""
        stub(monkeypatch, [
            {"text": "Turned ad hoc analyst briefings into a quarterly cadence.",
             "role_id": 1, "quote": "he single-handedly transformed the entire org"},
        ])
        result = writer.extract(REVIEW, ROLES)

        assert result["facts"][0]["quote"] == ""
        assert "quarterly cadence" in result["facts"][0]["text"]

    def test_a_quote_survives_being_respaced(self, monkeypatch):
        stub(monkeypatch, [
            {"text": "Turned ad hoc analyst briefings into a quarterly cadence.",
             "role_id": 1, "quote": "turned   them  into\n a quarterly cadence"},
        ])
        assert writer.extract(REVIEW, ROLES)["facts"][0]["quote"] != ""

    def test_an_unknown_role_id_becomes_unattributed(self, monkeypatch):
        """Better to ask which role than to file it under one that does not
        exist — an achievement on the wrong job is worse than one in an inbox."""
        stub(monkeypatch, [
            {"text": "Rebuilt a stalled relationship.", "role_id": 99, "quote": ""},
        ])
        assert writer.extract(REVIEW, ROLES)["facts"][0]["role_id"] is None

    def test_duplicates_collapse(self, monkeypatch):
        stub(monkeypatch, [
            {"text": "Rebuilt a stalled relationship.", "role_id": 1, "quote": ""},
            {"text": "Rebuilt a stalled relationship.", "role_id": 2, "quote": ""},
        ])
        assert len(writer.extract(REVIEW, ROLES)["facts"]) == 1

    def test_an_empty_document_is_an_error(self):
        with pytest.raises(writer.WriterError, match="nothing to read"):
            writer.extract("   ")

    def test_the_prompt_names_the_roles_so_facts_can_be_attributed(self):
        prompt = writer.build_extract_prompt(REVIEW, ROLES)
        assert "[1] Northwind" in prompt and "[2] Contoso" in prompt

    def test_the_prompt_rejects_praise_without_substance(self):
        """"A pleasure to work with" is in the review and is not a fact. Asked
        for in the prompt; there is no way to check it after the fact, and
        pretending otherwise would be worse than saying so."""
        assert "A pleasure to work with" in writer.build_extract_prompt(REVIEW)


class TestWriterPromptsGoOnlyToClaude:
    """`propose` sends a note the person wrote; `extract` sends a whole
    document they pasted. Both are their own words, so both go to the paid
    personal model and never to a free tier, not even as a fallback
    (docs/specs/ai.md; decided 2026-10-25)."""

    def _capture(self, monkeypatch):
        seen = {"free": 0, "personal": 0}

        def free(*a, **k):
            seen["free"] += 1
            return "groq", []

        def personal(prompt, max_tokens, config, within_budget=None, effort="low", feature="personal", **kw):
            seen["personal"] += 1
            return writer.corellm.PERSONAL_MODEL, []

        monkeypatch.setattr(writer.corellm, "call_free_provider", free)
        monkeypatch.setattr(writer.corellm, "call_personal", personal)
        return seen

    def test_propose_goes_to_claude(self, monkeypatch):
        seen = self._capture(monkeypatch)
        with contextlib.suppress(writer.WriterError):
            writer.propose("I ran the onboarding for a hundred and twenty customers.",
                           config=writer.corellm.LLMConfig(groq_api_key="k", anthropic_api_key="a"))
        assert seen == {"free": 0, "personal": 1}

    def test_extract_goes_to_claude(self, monkeypatch):
        seen = self._capture(monkeypatch)
        with contextlib.suppress(writer.WriterError):
            writer.extract("A long document about the work. " * 20, [],
                           config=writer.corellm.LLMConfig(groq_api_key="k", anthropic_api_key="a"))
        assert seen == {"free": 0, "personal": 1}


class TestHowClaudeIsAsked:
    """AI model review, Nov 19: extract is structured output; both keep thinking
    (they write), unlike the classification jobs."""

    def _seen(self, monkeypatch):
        seen = []

        def personal(prompt, max_tokens, config, **kw):
            seen.append(kw)
            return writer.corellm.PERSONAL_MODEL, []

        monkeypatch.setattr(writer.corellm, "call_personal", personal)
        return seen

    def test_extract_sends_its_schema_and_keeps_thinking(self, monkeypatch):
        seen = self._seen(monkeypatch)
        with contextlib.suppress(writer.WriterError):
            writer.extract("A long document about the work. " * 20, [],
                           config=writer.corellm.LLMConfig(anthropic_api_key="a"))
        assert seen[0]["schema"] == writer.FACT_SCHEMA and "thinking" not in seen[0]
        assert writer.corellm.strict_schema_problems([writer.corellm.array_schema(writer.FACT_SCHEMA)]) == []

    def test_propose_keeps_thinking(self, monkeypatch):
        seen = self._seen(monkeypatch)
        with contextlib.suppress(writer.WriterError):
            writer.propose("I ran onboarding.", config=writer.corellm.LLMConfig(anthropic_api_key="a"))
        assert "thinking" not in seen[0]


class TestExtractFromAPdf:
    """#11: an uploaded PDF goes to Claude as the PDF itself (a document block),
    and every fact is still checked against its text layer."""

    SOURCE = ("Annual review, 2025. Alex rebuilt the Globex onboarding flow and cut setup time "
              "from 9 days to 2. Alex is a pleasure to work with and mentors two engineers.")

    def test_the_pdf_goes_as_a_document_block_and_the_checks_run_on_its_text(self, monkeypatch):
        seen = {}

        def blocks(content, max_tokens, config, within_budget=None, effort="low", feature="personal"):
            seen.update(content=content, feature=feature)
            return writer.corellm.PERSONAL_MODEL, [
                {"text": "Cut Globex setup time from 9 days to 2.", "role_id": None,
                 "quote": "cut setup time from 9 days to 2"},
                {"text": "Cut setup time by 80%.", "role_id": None, "quote": ""},
                {"text": "Mentors two engineers.", "role_id": None, "quote": "read off a chart in the PDF"},
            ]

        monkeypatch.setattr(writer.corellm, "call_personal_blocks", blocks)
        monkeypatch.setattr(writer.corellm, "call_personal", lambda *a, **k: pytest.fail("the PDF, not a paste"))
        monkeypatch.setattr(writer.corellm, "call_free_provider", lambda *a, **k: pytest.fail("never a free tier"))
        got = writer.extract(self.SOURCE, [], pdf=b"%PDF-1.4 fake",
                             config=writer.corellm.LLMConfig(anthropic_api_key="a"))
        document, ask = seen["content"]
        assert document["type"] == "document" and document["source"]["media_type"] == "application/pdf"
        assert seen["feature"] == "career"
        assert "the PDF attached above" in ask["text"] and "Globex onboarding" not in ask["text"]
        assert [f["text"] for f in got["facts"]] == ["Cut Globex setup time from 9 days to 2.",
                                                     "Mentors two engineers."]
        assert got["facts"][0]["quote"] == "cut setup time from 9 days to 2"
        assert got["facts"][1]["quote"] == ""                    # a quote the text layer lacks is not shown
        assert [r["text"] for r in got["rejected"]] == ["Cut setup time by 80%."]

    def test_a_paste_still_sends_its_text(self, monkeypatch):
        prompts = []
        monkeypatch.setattr(writer.corellm, "call_personal",
                            lambda prompt, *a, **k: (prompts.append(prompt), ("m", []))[1])
        with contextlib.suppress(writer.WriterError):
            writer.extract(self.SOURCE, [], config=writer.corellm.LLMConfig(anthropic_api_key="a"))
        assert "DOCUMENT:\nAnnual review, 2025." in prompts[0]


class TestAFigureHoweverItIsWritten:
    @pytest.mark.parametrize("candidate,note", [
        ("Closed a $9.5 billion deal.", "closed a deal worth $9.5 million"),
        ("Tripled partner revenue.", "partner revenue went up a lot"),
        ("Closed a ten million dollar deal.", "closed a big deal"),
        ("Signed several hundred partners.", "signed a lot of partners"),
        ("Cut setup time in half.", "cut setup time"),
        ("Ran twenty-five workshops.", "ran workshops"),
    ])
    def test_one_the_note_does_not_have_is_caught(self, candidate, note):
        assert writer._keeps_the_facts(candidate, note)

    @pytest.mark.parametrize("candidate,note", [
        ("Closed a $9.5M deal.", "closed a deal worth $9.5 million"),
        ("Tripled partner revenue.", "partner revenue grew 3x"),
        ("Grew partner revenue 3x.", "we tripled partner revenue"),
        ("Closed a $10M deal.", "closed a ten million dollar deal"),
        ("Ran 25 workshops.", "ran twenty-five workshops"),
        ("Led 150 people.", "led one hundred and fifty people"),
        ("Cut setup time in half.", "halved the setup time"),
        ("Was the one person they called.", "they called me first"),
        ("Moved 1200 users.", "moved 1,200 users"),
    ])
    def test_one_it_has_in_another_spelling_is_not(self, candidate, note):
        assert writer._keeps_the_facts(candidate, note) is None


class TestAName:
    def test_one_that_opens_the_note_is_in_the_note(self):
        assert writer._keeps_the_facts("Rebuilt onboarding for Google.", "Google asked us to rebuild onboarding.") is None

    def test_one_behind_a_bracket_is_still_a_name(self):
        assert "Microsoft" in writer._keeps_the_facts("Rebuilt onboarding (Microsoft).", "rebuilt onboarding")


class TestNothingIsCutInSilence:
    def test_a_long_document_says_how_much_was_read(self, monkeypatch):
        sent = {}

        def call(prompt, *a, **k):
            sent["prompt"] = prompt
            return "groq", [{"text": "Reversed a standoff.", "role_id": None, "quote": ""}]

        stub(monkeypatch, [])
        monkeypatch.setattr(writer.corellm, "call_personal", call)
        got = writer.extract("x" * writer.MAX_DOCUMENT + "THE END")
        assert "THE END" not in sent["prompt"]
        assert got["cut"] == "Only the first 60,000 of this document's 60,007 characters were read."

    def test_a_whole_one_says_nothing(self, monkeypatch):
        stub(monkeypatch, ["Reversed a standoff."])
        assert writer.propose(NOTE)["cut"] == ""
