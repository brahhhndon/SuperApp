"""The verifier, tested against the ways a generated document can lie.

Each test here is a thing a model has actually been observed to do somewhere:
quote a row it was given but reword it slightly, cite an id that does not
exist, carry a plausible number into prose, lead with the most impressive
figure regardless of how well evidenced it is.

The one to read is `TestAlteredText`. "more than 25% of pipeline" and "25% of
pipeline" are different claims, and a verifier that treats them as the same
because they share most of their words is worse than no verifier — it certifies
the exact failure it exists to catch.
"""

import pytest

from apps.career import verify


def achievement(id, body, **kw):
    row = {"id": id, "body": body, "confidence": "documented",
           "sensitivity": "public", "archived": 0, "as_of": ""}
    row.update(kw)
    return row


SOURCES = [
    achievement(1, "Owns go-to-market strategy across Northwind's most strategic alliances."),
    achievement(2, "Primary technology influencer for more than 25% of company pipeline.",
                confidence="remembered", as_of="2026-09-08"),
    achievement(3, "Generated more than $9.5M in annual team revenue and $2.5M individually.",
                confidence="remembered"),
    achievement(4, "Retained as the only external-platform employee kept on after the $350M acquisition.",
                sensitivity="internal"),
    achievement(5, "An old claim nobody uses.", archived=1),
    achievement(6, "Directed the launch of the first bundled Northwind-Globex SKU."),
]

EXCLUSIONS = [
    {"phrase": "Property Management LLC", "reason": "never on a résumé", "active": 1},
    {"phrase": "Retired Corp", "reason": "no longer relevant", "active": 0},
]


def resume(bullets, **kw):
    doc = {"kind": "resume", "summary": "", "bullets": bullets}
    doc.update(kw)
    return doc


def cite(id, text=None):
    body = next(a["body"] for a in SOURCES if a["id"] == id)
    return {"achievement_id": id, "text": text if text is not None else body}


class TestACleanDocumentPasses:
    def test_verbatim_bullets_from_live_rows(self):
        # Both documented. An earlier version of this fixture led with a
        # `remembered` row and the verifier was right to refuse it — the test
        # was wrong, not the check.
        doc = resume([cite(1), cite(6)])
        assert verify.check(doc, SOURCES, EXCLUSIONS) == []

    def test_typographic_substitutions_are_not_alterations(self):
        """A renderer may typeset quotes and dashes. That changes nothing about
        what is being claimed, and failing on it would train whoever reads
        these reports to ignore them."""
        rows = [achievement(9, 'He called it "the flagship alliance" - and meant it.')]
        doc = resume([{"achievement_id": 9,
                       "text": 'He called it “the flagship alliance” — and meant it.'}])
        assert verify.check(doc, rows) == []


class TestAlteredText:
    """The check that makes "it cannot invent a metric" true about the output
    rather than merely intended about the process."""

    def test_a_reworded_bullet_is_caught(self):
        doc = resume([cite(1, "Owns go-to-market strategy across every major alliance.")])
        codes = [p["code"] for p in verify.check(doc, SOURCES)]
        assert "altered_text" in codes

    def test_dropping_a_hedge_is_caught(self):
        """"more than 25%" and "25%" are different claims. A verifier that let
        this through because the strings mostly match would certify precisely
        the failure it exists to catch."""
        doc = resume([cite(2, "Primary technology influencer for 25% of company pipeline.")])
        codes = [p["code"] for p in verify.check(doc, SOURCES, lead=0)]
        assert "altered_text" in codes

    def test_inflating_a_figure_is_caught(self):
        doc = resume([cite(3, "Generated more than $9.5M in annual team revenue and $5.2M individually.")])
        codes = [p["code"] for p in verify.check(doc, SOURCES, lead=0)]
        assert "altered_text" in codes

    def test_the_report_shows_both_versions(self):
        """So a person can see what changed without opening the database."""
        doc = resume([cite(1, "Owns go-to-market strategy. Also invented fire.")])
        problem = next(p for p in verify.check(doc, SOURCES) if p["code"] == "altered_text")
        assert "invented fire" in problem["rendered"]
        assert problem["stored"] == SOURCES[0]["body"]


class TestProvenance:
    def test_an_invented_id_is_caught(self):
        doc = resume([{"achievement_id": 999, "text": "Something impressive."}])
        codes = [p["code"] for p in verify.check(doc, SOURCES)]
        assert codes == ["unknown_achievement"]

    def test_a_bullet_citing_nothing_is_caught(self):
        doc = resume([{"text": "Something impressive."}])
        codes = [p["code"] for p in verify.check(doc, SOURCES)]
        assert codes == ["unsourced_bullet"]

    def test_an_archived_row_cannot_be_used(self):
        doc = resume([cite(5)])
        codes = [p["code"] for p in verify.check(doc, SOURCES, lead=0)]
        assert "archived_achievement" in codes


class TestExclusions:
    def test_an_excluded_phrase_anywhere_fails(self):
        doc = resume([cite(1)], summary="Co-owner of Property Management LLC.")
        problems = verify.check(doc, SOURCES, EXCLUSIONS)
        assert [p["code"] for p in problems] == ["excluded_phrase"]

    def test_matching_is_case_insensitive(self):
        doc = resume([cite(1)], summary="co-owner of property management llc.")
        assert any(p["code"] == "excluded_phrase" for p in verify.check(doc, SOURCES, EXCLUSIONS))

    def test_an_inactive_exclusion_does_not_fire(self):
        doc = resume([cite(1)], summary="Formerly of Retired Corp.")
        assert verify.check(doc, SOURCES, EXCLUSIONS) == []

    def test_a_phrase_split_across_fields_is_not_a_match(self):
        """The rule is about what appears, not what could be assembled. Joining
        with a newline rather than a space is what makes that true."""
        doc = resume([{"achievement_id": 1, "text": SOURCES[0]["body"]}],
                     summary="Property Management")
        doc["bullets"].append({"achievement_id": 1, "text": SOURCES[0]["body"]})
        assert not any(p["code"] == "excluded_phrase"
                       for p in verify.check(doc, SOURCES, EXCLUSIONS))


class TestSensitivity:
    def test_internal_needs_an_opt_in(self):
        doc = resume([cite(4)])
        codes = [p["code"] for p in verify.check(doc, SOURCES)]
        assert "internal_without_opt_in" in codes

    def test_opting_in_allows_it(self):
        doc = resume([cite(4)])
        assert verify.check(doc, SOURCES, allow_internal=True) == []

    def test_the_default_is_off(self):
        """Not a stylistic choice: a default that leaks is a default that
        leaks quietly, once, into a document that has already been sent."""
        doc = resume([cite(4)])
        assert verify.check(doc, SOURCES) != []


class TestEvidence:
    def test_a_remembered_figure_may_not_lead(self):
        doc = resume([cite(2), cite(1)])
        codes = [p["code"] for p in verify.check(doc, SOURCES)]
        assert "unverified_leads" in codes

    def test_it_may_appear_further_down(self):
        """Not a ban. Most of a career is remembered rather than documented,
        and excluding it outright would empty the page."""
        doc = resume([cite(1), cite(6), cite(1), cite(2)])
        assert verify.check(doc, SOURCES) == []

    def test_a_cover_letter_may_not_cite_one_at_all(self):
        doc = {"kind": "cover_letter", "body": "I did things.", "bullets": [cite(2)]}
        codes = [p["code"] for p in verify.check(doc, SOURCES)]
        assert "unverified_in_letter" in codes


class TestUnsourcedNumbers:
    """The cover-letter check. A résumé's bullets are compared verbatim, so a
    number that is not in the source cannot survive `check_provenance` — but a
    letter is written sentence by sentence, and inventing a plausible figure is
    the thing models are best at."""

    def test_a_number_from_nowhere_is_caught(self):
        doc = {"kind": "cover_letter",
               "body": "I grew the partnership to 47% of pipeline.",
               "bullets": [cite(1)]}
        problems = verify.check(doc, SOURCES)
        assert any(p["code"] == "unsourced_number" and "47%" in p["number"] for p in problems)

    def test_a_number_from_a_cited_row_is_allowed(self):
        doc = {"kind": "cover_letter",
               "body": "I generated more than $9.5M in annual team revenue.",
               "bullets": [cite(3)]}
        codes = [p["code"] for p in verify.check(doc, SOURCES)]
        assert "unsourced_number" not in codes

    def test_years_are_not_treated_as_claims(self):
        """A year beside a job is a date, already checked by the role rows.
        Flagging them would bury the numbers this exists for."""
        doc = {"kind": "cover_letter",
               "body": "Since 2015 I have worked on this, and in 2026 I still do.",
               "bullets": [cite(1)]}
        assert verify.check(doc, SOURCES) == []

    def test_a_summary_may_cite_the_whole_record_not_just_this_selection(self):
        """Found by running the real pipeline. A stored opening summarizes a
        career, not the dozen bullets one posting selected — holding it to the
        cited rows reported a problem on nearly every résumé, and a panel that
        always complains is one nobody reads."""
        doc = resume([cite(1)], summary="Influencer for more than 25% of pipeline.")
        assert verify.check(doc, SOURCES) == []

    def test_a_summary_figure_that_is_nowhere_in_the_record_is_still_caught(self):
        """The case actually worth catching: the record changed and the opening
        paragraph did not."""
        doc = resume([cite(1)], summary="Influencer for 80% of company pipeline.")
        problems = verify.check(doc, SOURCES)
        assert any(p["code"] == "unsourced_number" and p["number"] == "80%" for p in problems)

    def test_a_letter_is_still_held_to_what_it_cites(self):
        """The strict half is unchanged — a model wrote this text."""
        doc = {"kind": "cover_letter",
               "body": "I drove more than 25% of pipeline.",
               "bullets": [cite(1)]}
        assert any(p["code"] == "unsourced_number" for p in verify.check(doc, SOURCES))


class TestNumberParsing:
    @pytest.mark.parametrize("text,expected", [
        ("25% of pipeline", ["25%"]),
        ("$9.5M and $2.5M", ["$9.5m", "$2.5m"]),
        ("more than 40 people", ["40"]),
        ("30+ conferences", ["30+"]),
        ("1,200 lines", ["1,200"]),
        ("no numbers here", []),
    ])
    def test_it_reads_a_number_the_way_a_reader_would(self, text, expected):
        assert verify.numbers_in(text) == expected

    def test_a_suffix_is_part_of_the_number(self):
        """"$9.5M" is one claim. Splitting it into "9.5" would make "$9.5B"
        look sourced by a row that says "$9.5M"."""
        assert verify.numbers_in("$9.5B") == ["$9.5b"]
        assert verify.numbers_in("$9.5M") != verify.numbers_in("$9.5B")


class TestEverythingAtOnce:
    def test_all_problems_come_back_together(self):
        """One per round trip through a model is a slow way to find four."""
        doc = resume(
            [cite(2), cite(4), {"achievement_id": 999, "text": "Invented."}],
            summary="Co-owner of Property Management LLC, driving 80% of revenue.",
        )
        codes = {p["code"] for p in verify.check(doc, SOURCES, EXCLUSIONS)}
        assert codes == {
            "unverified_leads", "internal_without_opt_in",
            "unknown_achievement", "excluded_phrase", "unsourced_number",
        }


ROLES = [
    {"id": 1, "started_on": "2015-05", "achievements": [{"id": 1}, {"id": 6}]},
    {"id": 2, "started_on": "2026-01", "achievements": [{"id": 2}, {"id": 3}]},
]


class TestLeadingIsWhereItPrints:
    """The page groups bullets by role, newest first. The check read the order
    the model chose, so what it called fourth could be the first line printed."""

    def test_a_remembered_figure_ranked_last_still_leads_from_the_newest_role(self):
        doc = resume([cite(1), cite(6), cite(1), cite(2)])
        assert verify.check(doc, SOURCES) == []
        assert [p["code"] for p in verify.check(doc, SOURCES, roles=ROLES)] == ["unverified_leads"]

    def test_the_order_within_a_role_is_kept(self):
        got = verify.printed_order([cite(6), cite(3), cite(1), cite(2)], ROLES)
        assert [b["achievement_id"] for b in got] == [3, 2, 6, 1]

    def test_a_bullet_from_nowhere_is_still_checked(self):
        doc = resume([{"achievement_id": 99, "text": "Invented."}, cite(1)])
        assert "unknown_achievement" in [p["code"] for p in verify.check(doc, SOURCES, roles=ROLES)]


class TestTheOpeningMayUseTheWholeRecord:
    PROFILE = {
        "roles": [
            {"title": "Architect", "scope": "A $40M book across 12 countries", "started_on": "2004-06",
             "ended_on": "2015-01", "team_direct": 4, "team_indirect": 9},
            {"title": "Field CTO", "started_on": "2015-02", "ended_on": ""},
        ],
        "talks": [{"title": "World Tour", "times": 15, "regions": 5}] + [{"title": "A talk"}] * 19,
        "education": [{"institution": "State", "credential": "Class of 48"}],
    }

    def problems(self, summary):
        return [p["number"] for p in verify.check(
            resume([cite(1)], summary=summary), SOURCES, record=verify.record_facts(self.PROFILE),
            years=verify.years_in_roles(self.PROFILE, today="2026-12"))]

    @pytest.mark.parametrize("summary", [
        "Runs a $40M book across 12 countries.",
        "Runs a $40 million book.",
        "Led a team of 13, 4 of them direct.",
        "Gave one keynote 15 times across 5 regions.",
        "30+ conference appearances.",
        "22 years in alliances.",
        "20+ years in alliances.",
        "More than 20 years in alliances.",
    ])
    def test_what_the_record_holds_is_not_a_problem(self, summary):
        assert self.problems(summary) == []

    @pytest.mark.parametrize("summary,number", [
        ("Runs a $40 billion book.", "$40b"),
        ("Led a team of 60.", "60"),
        ("50+ conference appearances.", "50+"),
        ("25+ years in alliances.", "25+"),
        ("16+ years in alliances.", "16+"),
        ("60+ partners in alliances.", "60+"),
    ])
    def test_what_it_does_not_hold_still_is(self, summary, number):
        assert self.problems(summary) == [number]

    def test_no_role_dates_means_no_years(self):
        assert verify.years_in_roles({"roles": []}) is None


class TestThePageIsWhatIsChecked:
    def test_a_phrase_only_the_renderer_prints_is_caught(self):
        problems = verify.check(resume([cite(1)]), SOURCES, EXCLUSIONS,
                                printed="Alex Rivera\nPartner, Property Management LLC")
        assert [p["code"] for p in problems] == ["excluded_phrase"]

    def test_two_lines_do_not_make_a_phrase(self):
        assert verify.check(resume([cite(1)], summary="Property Management"), SOURCES, EXCLUSIONS,
                            printed="Property\nManagement LLC\nProperty Management") == []


class TestAScaleIsPartOfTheNumber:
    def test_every_spelling_of_one_figure_is_the_same(self):
        for text in ("$9.5M", "$9.5 million", "9.5 million dollars", "$9.5 MM"):
            assert verify.numbers_in(text) == ["$9.5m"]
        assert verify.numbers_in("25 percent") == ["25%"]

    def test_and_a_different_scale_is_not(self):
        assert verify.numbers_in("$9.5 billion") == ["$9.5b"]
