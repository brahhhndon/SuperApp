"""Comparing an old résumé against the record.

The class that earns its place is `TestTheReasonThisExists`: five résumés
disagreed on nine facts, and a comparison that reports "already present" for a
line whose figure has changed is a comparison that hides the one thing worth
finding.

The second is `TestWhatIsNotAClaim`. A résumé is mostly not claims — it is a
name, a phone number, four section headings and eight date ranges — and every
one of those handed to a review queue is a row a person has to read and
dismiss. A hundred and twenty real comparisons is a week of evenings; two
hundred with eighty of them junk is a thing you abandon.
"""

import pytest

from apps.career import diff


RECORD = [
    {"id": 1, "body": "Grew the alliance pipeline 28% across four partner ecosystems."},
    {"id": 2, "body": "Owns the ITSM roadmap and delivery for enterprise accounts."},
    {"id": 3, "body": "Closed 1.2 million in expansion revenue from three named accounts."},
]


class TestTheReasonThisExists:
    def test_the_same_claim_with_a_different_figure_is_a_conflict(self):
        [row] = diff.compare(
            "Grew the alliance pipeline by 35% across four partner ecosystems.", RECORD)
        assert row["verdict"] == "conflict"
        assert row["matched_id"] == 1
        assert "28%" in row["matched_body"]

    def test_a_conflict_outranks_being_present(self):
        """The line is plainly the same claim — a similarity check alone would
        call it present and it would never be read again."""
        [row] = diff.compare(
            "Grew the alliance pipeline by 35% across four partner ecosystems.", RECORD)
        assert row["score"] >= diff.PRESENT * 100

    def test_the_same_figure_spelled_differently_is_not_a_conflict(self):
        """A résumé rewritten three years later never spells a number the same
        way. If $1.2M and 1.2 million read as different figures, every rewrite
        is a conflict and the real one is lost in them."""
        [row] = diff.compare(
            "Closed $1.2M in expansion revenue from three named accounts.", RECORD)
        assert row["verdict"] == "present"

    @pytest.mark.parametrize("left,right", [
        ("$1.2M", "1.2 million"), ("1,200,000", "1.2M"), ("120K", "120,000"),
        ("$3B", "3 billion"),
    ])
    def test_scales_agree(self, left, right):
        assert diff.numbers(left) == diff.numbers(right)

    def test_a_percentage_is_not_the_same_fact_as_the_bare_number(self):
        """"35% of pipeline" and "35 accounts" share a digit and nothing else.
        Collapsing them would invent conflicts, which is worse than missing
        one — an invented conflict sends you looking for a contradiction that
        was never there."""
        assert diff.numbers("35%") != diff.numbers("35 accounts")


class TestWhatIsNotAClaim:
    RESUME = """
ALEX RIVERA
Brooklyn, NY · me@example.com · (555) 123-4567 · linkedin.com/in/alexrivera

PROFESSIONAL EXPERIENCE

Samanage — Enterprise Solution Architect
New York, NY                                    May 2015 – Jan 2019
• Ran onboarding for 120 enterprise customers in the first year.

Contoso
2019 - 2021
- Closed $1.2M in expansion revenue from three named accounts.

EDUCATION
B.S. Information Science
"""

    def test_only_the_two_claims_come_out(self):
        found = diff.claims(self.RESUME)
        assert len(found) == 2
        assert found[0].startswith("Ran onboarding")
        assert found[1].startswith("Closed $1.2M")

    @pytest.mark.parametrize("line", [
        "me@example.com",
        "Brooklyn, NY · me@example.com · (555) 123-4567",
        "linkedin.com/in/alexrivera and github.com/example",
        "https://example.com/a-very-long-profile-url-that-is-long",
    ])
    def test_a_contact_line_is_not_a_claim(self, line):
        assert diff.claims(line) == []

    @pytest.mark.parametrize("line", [
        "New York, NY                                    May 2015 – Jan 2019",
        "Samanage, New York — January 2015 to Present",
        "Contoso 2019 - 2021",
    ])
    def test_a_date_range_is_not_a_claim(self, line):
        assert diff.claims(line) == []

    def test_a_heading_in_capitals_is_not_a_claim(self):
        assert diff.claims("PROFESSIONAL EXPERIENCE AND SELECTED ACHIEVEMENTS") == []

    def test_a_real_bullet_with_an_acronym_in_it_still_is(self):
        """The capitals rule is on the ratio of letters, not on the presence of
        capitals — otherwise "Grew ARR 40% and owned the ITSM roadmap" reads as
        shouting and is silently dropped."""
        assert diff.claims("Grew ARR 40% and owned the ITSM roadmap for EMEA.") != []

    def test_the_bullet_character_does_not_survive_into_the_text(self):
        [line] = diff.claims("• Ran onboarding for 120 enterprise customers in year one.")
        assert line.startswith("Ran onboarding")

    @pytest.mark.parametrize("marker", ["•", "-", "–", "—", "*", "▪", "·"])
    def test_every_bullet_character_a_pdf_produces(self, marker):
        [line] = diff.claims(
            "{} Ran onboarding for 120 enterprise customers in year one.".format(marker))
        assert line.startswith("Ran onboarding")

    def test_the_same_line_twice_is_one_comparison(self):
        """Two résumés' worth of the same bullet, or a header repeated on every
        page of a PDF export."""
        text = ("Ran onboarding for 120 enterprise customers in the first year.\n"
                "Ran onboarding for 120 enterprise customers in the first year.")
        assert len(diff.claims(text)) == 1

    def test_a_reworded_duplicate_is_still_two(self):
        """Deduplication is on the exact content-word set. Anything looser and
        two genuinely different claims about the same work collapse into one."""
        text = ("Ran onboarding for 120 enterprise customers in the first year.\n"
                "Ran onboarding for 400 enterprise customers by the third year.")
        assert len(diff.claims(text)) == 2


class TestTheVerdicts:
    def test_something_the_record_has_never_heard_of_is_missing(self):
        [row] = diff.compare(
            "Built the partner certification program from nothing in six months.", RECORD)
        assert row["verdict"] == "missing"
        assert row["matched_id"] is None
        assert row["matched_body"] == ""

    def test_the_same_claim_reworded_is_changed_not_missing(self):
        [row] = diff.compare(
            "Owned the ITSM product roadmap for enterprise customers.", RECORD)
        assert row["verdict"] in ("changed", "present")
        assert row["matched_id"] == 2

    def test_a_reword_that_keeps_almost_no_words_reads_as_missing(self):
        """Honest about the limit rather than tuned around it. Two content
        words in common is not evidence, and a floor low enough to catch this
        is a floor that matches every bullet to every other bullet — measured
        at 0.42 for two claims about entirely different work."""
        [row] = diff.compare(
            "Held responsibility for roadmap decisions across the ITSM portfolio.", RECORD)
        assert row["verdict"] == "missing"

    def test_an_expanded_claim_is_not_punished_for_saying_more(self):
        """Plain Jaccard scores the record's fuller version badly against a
        2017 one-liner purely for containing more, which is backwards — the
        fuller one is the one you kept."""
        terse = "Closed 1.2 million in expansion revenue."
        assert diff.similarity(terse, RECORD[2]["body"]) >= diff.PRESENT

    def test_conflicts_come_first_and_present_comes_last(self):
        text = "\n".join([
            "Closed $1.2M in expansion revenue from three named accounts.",
            "Built the partner certification program from nothing in six months.",
            "Grew the alliance pipeline by 35% across four partner ecosystems.",
        ])
        verdicts = [r["verdict"] for r in diff.compare(text, RECORD)]
        assert verdicts[0] == "conflict"
        assert verdicts[-1] == "present"

    def test_an_empty_record_makes_everything_missing_rather_than_erroring(self):
        """The state of a fresh box. Comparing against nothing is a legitimate
        first move — it is how a résumé becomes a record."""
        rows = diff.compare("Built the partner certification program from nothing.", [])
        assert [r["verdict"] for r in rows] == ["missing"]


class TestSimilarityItself:
    def test_word_order_does_not_matter(self):
        assert diff.similarity("grew the pipeline by 35%", "the pipeline grew by 35%") > 0.9

    def test_two_bullets_about_different_work_are_not_similar(self):
        """They share "and the of to with" and nothing else. Without a stop
        list this scores well above the floor and every claim matches every
        other one."""
        assert diff.similarity(
            "Responsible for the delivery of the roadmap to the enterprise accounts",
            "Responsible for the hiring of the team in the London office") < diff.RELATED

    def test_nothing_is_similar_to_nothing(self):
        assert diff.similarity("", "anything at all") == 0.0
        assert diff.similarity("anything at all", "") == 0.0

    def test_plurals_do_not_split_a_match(self):
        assert diff.tokens("four partner ecosystems") == diff.tokens("four partner ecosystem")

    def test_it_does_not_stem_far_enough_to_confuse_a_noun_with_a_verb(self):
        """"Responsible for delivery" is a remit; "delivered" is an outcome.
        This repo has already shipped a bug that read the first as the second,
        and the fix was to stop stemming past plurals."""
        assert diff.tokens("delivery") != diff.tokens("delivered")


class TestAConflictDoesNotCryWolf:
    """The measured limit of counting words: two bullets about genuinely
    different work in the same domain score 0.42–0.60 on shared vocabulary
    alone, which is the range real rewordings live in. `changed` is allowed to
    be a maybe. `conflict` asserts something specific about the facts, so it
    is not."""

    DIFFERENT_WORK = [
        {"id": 1, "body": "Built the partner certification program for the alliance ecosystem."},
    ]

    def test_two_different_claims_sharing_vocabulary_are_not_a_conflict(self):
        [row] = diff.compare(
            "Grew the alliance pipeline 28% across four partner ecosystems.",
            self.DIFFERENT_WORK)
        assert row["verdict"] != "conflict"

    def test_neither_side_having_a_figure_is_never_a_conflict(self):
        """Most bullets have no number in them. Without this, every reworded
        bullet with no figures reports as a conflict about nothing."""
        record = [{"id": 1, "body": "Owns the ITSM roadmap and delivery for enterprise accounts."}]
        [row] = diff.compare("Owns the ITSM roadmap and delivery for enterprise clients.", record)
        assert row["verdict"] in ("present", "changed")

    def test_a_figure_the_record_has_dropped_is_a_conflict(self):
        """The other direction, and worth the same attention: the 2019 version
        said 35% and the record's version of the same line has no number at
        all. That is a statistic you stopped citing, not a rewording."""
        record = [{"id": 1, "body": "Grew the alliance pipeline across four partner ecosystems."}]
        [row] = diff.compare(
            "Grew the alliance pipeline 35% across four partner ecosystems.", record)
        assert row["verdict"] == "conflict"

    def test_the_floor_sits_above_where_unrelated_work_scores(self):
        """Pinned as a number so a later tweak to the scoring has to look at
        this. Measured, not chosen: 0.42 is two claims about different work."""
        assert diff.CONFLICT > 0.42
        assert diff.RELATED < diff.CONFLICT < diff.PRESENT


class TestABulletThePageWrapped:
    """A PDF gives back lines, not bullets. Half a claim conflicted with the
    whole one in the record, and Replace wrote the half over it."""

    def test_is_one_claim_and_agrees_with_the_record(self):
        text = ("• Closed 1.2 million in expansion revenue\n"
                "from three named accounts.\n"
                "• Grew the alliance pipeline by a total of\n"
                "28% across four partner ecosystems.\n")
        rows = diff.compare(text, RECORD)
        assert sorted((r["matched_id"], r["verdict"]) for r in rows) == [(1, "present"), (3, "present")]
        assert "Closed 1.2 million in expansion revenue from three named accounts." in [r["text"] for r in rows]

    def test_what_follows_a_bullet_is_not_pulled_into_it(self):
        bullet = "Grew the alliance pipeline 28% across four partner ecosystems"
        for after in ("Senior Manager, Northwind Partner Programs", "2019 – 2021", "alex@example.com", "",
                      "• closed a renewal"):
            assert diff.claims("• {}\n{}".format(bullet, after))[0] == bullet
