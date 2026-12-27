"""The gap analysis.

`TestResponsibilityVersusOutcome` is the module. Everything else is bookkeeping
around it. The distinction it draws is the one piece of judgment in this
section that is encoded rather than delegated, and it is worth being able to
see exactly where the line falls — hence the parametrized lists of real
sentences rather than a single "it works" test.

The failure to guard against is over-flagging. Eleven of twenty-five bullets
being questioned is a coach; twenty-five of twenty-five is noise, and noise is
how a panel stops being read — a lesson this section already learned once, from
the verifier reporting a problem on nearly every résumé.
"""

import pytest

from apps.career import coach

# One fixed month for every test that reads a date, so a suite run next year
# asks the same question as a suite run today. Nothing in this module is about
# the real calendar.
AS_OF = "2026-09"


def achievement(id, body, **kw):
    row = {"id": id, "body": body, "confidence": "documented",
           "archived": 0, "targets": {"field-cto": 5}}
    row.update(kw)
    return row


def role(id, company, achievements, **kw):
    row = {"id": id, "company": company, "title": "A Title", "presented_as": "",
           "started_on": "2020-01", "ended_on": "2022-01", "archived": 0,
           "achievements": achievements}
    row.update(kw)
    return row


def profile(roles, **kw):
    out = {
        "roles": roles,
        "targets": [{"key": "field-cto", "label": "Field CTO", "active": 1}],
        "summaries": [{"target_key": "field-cto", "body": "An opening."}],
        "talks": [],
    }
    out.update(kw)
    return out


class TestResponsibilityVersusOutcome:
    """A bullet has an outcome if it carries a number *or* a verb of change.

    Not merely a number: "coordinating more than 40 people" is a remit with a
    number in it. Not merely a verb: `led`, `managed` and `owned` are the most
    responsibility-shaped words in the language and are deliberately excluded
    from the outcome list.
    """

    @pytest.mark.parametrize("body", [
        # Real bullets from the imported record that describe a remit.
        "Owns go-to-market strategy, field enablement, and partner alignment across four alliances.",
        "Acts as the external technical authority for the alliance portfolio in keynotes.",
        "Led global professional services, pre/post-sales solutions, and product management.",
        "Managed the full property lifecycle of properties.",
        "Responsible for the roadmap and delivery of releases.",
        "Chaired executive-level forums between two leadership teams.",
    ])
    def test_a_remit_has_no_outcome(self, body):
        assert not coach.has_outcome(body)

    @pytest.mark.parametrize("body", [
        # A verb of change, with no number at all.
        "Reversed a competitive perception into the company's flagship alliance.",
        "Launched an OEM product with Salesforce from concept.",
        "Retained as the only external-platform employee kept on after the acquisition.",
        "Established and owned the Globex strategic technology partnership end to end.",
        # A number, with no verb of change.
        "Primary technology influencer for more than 25% of company pipeline.",
        "Generated more than $9.5M in annual team revenue.",
    ])
    def test_a_result_has_one(self, body):
        assert coach.has_outcome(body)

    def test_led_is_not_treated_as_an_outcome_verb(self):
        """The whole point. Every résumé guide lists `led` as an action verb,
        and it is the single most common way of saying what you were given
        rather than what you did with it."""
        assert not coach.has_outcome("Led a team of.")
        assert not coach.has_outcome("Managed a portfolio.")
        assert not coach.has_outcome("Owned the roadmap.")

    def test_a_number_inside_a_remit_still_counts_as_an_outcome(self):
        """Deliberate, and a limitation worth naming. "Coordinating more than
        40 people" is a remit, but a number is evidence enough that a reader
        learns something — and flagging it would push this toward over-eager."""
        assert coach.has_outcome("Coordinating more than 40 people across engineering.")

    def test_the_remit_test_only_explains_the_flag(self):
        """`is_remit` shapes the wording of a question, never whether one is
        asked. A bullet with no outcome is worth asking about however it
        opens."""
        assert coach.is_remit("Owns the thing.")
        assert not coach.is_remit("Wrote the thing.")
        assert not coach.has_outcome("Wrote the thing.")


class TestWhatGetsAsked:
    def test_a_role_that_is_all_remit_is_the_loudest_gap(self):
        data = profile([role(1, "Northwind", [
            achievement(10, "Owns go-to-market strategy across four alliances."),
            achievement(11, "Acts as the external technical authority."),
        ], ended_on="")])
        gaps = coach.find(data)

        assert gaps[0]["code"] == "role_no_outcome"
        assert "Northwind" in gaps[0]["question"]

    def test_a_current_role_outranks_an_old_one_with_the_same_gap(self):
        """The same gap costs more where a reader looks first."""
        data = profile([
            role(1, "Northwind", [achievement(10, "Owns a thing.")], ended_on="", started_on="2026-01"),
            role(2, "Metro", [achievement(20, "Owns a thing.")], started_on="2012-10"),
        ])
        ordered = [g for g in coach.find(data) if g["code"] == "role_no_outcome"]
        assert [g["role_id"] for g in ordered] == [1, 2]

    def test_a_role_with_outcomes_but_no_numbers_asks_for_a_size(self):
        data = profile([role(1, "Northwind", [
            achievement(10, "Launched the first bundled SKU."),
            achievement(11, "Reversed a competitive perception."),
        ])])
        codes = [g["code"] for g in coach.find(data)]
        assert "role_no_metric" in codes
        assert "role_no_outcome" not in codes

    def test_a_role_with_nothing_recorded_is_asked_about(self):
        data = profile([role(1, "Contoso", [])])
        gap = next(g for g in coach.find(data) if g["code"] == "role_thin")
        assert "nothing recorded" in gap["question"]

    def test_a_long_role_with_one_line_is_asked_about(self):
        """Density, not a count. Measured on the real record, an absolute
        threshold flagged a four-month role — the best-documented one there is,
        per month — and said nothing about twenty months carrying one line."""
        data = profile([role(1, "Contoso", [achievement(10, "Retained after the acquisition.")],
                             started_on="2019-05", ended_on="2021-01")])
        gap = next(g for g in coach.find(data) if g["code"] == "under_documented")
        assert "20 months" in gap["question"] and "1 line" in gap["question"]

    def test_a_short_role_with_two_lines_is_left_alone(self):
        """Two bullets is thorough for four months. The old rule called this
        thin and called twenty months with one line fine."""
        data = profile([role(1, "Pendo", [achievement(10, "Re-architected the platform, 40 accounts."),
                                          achievement(11, "Launched the migration in six weeks.")],
                             started_on="2016-12", ended_on="2017-04")])
        codes = {g["code"] for g in coach.find(data)}
        assert "under_documented" not in codes and "role_thin" not in codes

    def test_density_is_not_applied_to_a_role_too_short_to_measure(self):
        """One bullet for three months is a rate of four a year, which says
        nothing about either."""
        data = profile([role(1, "Brief", [achievement(10, "Did a thing worth $1M.")],
                             started_on="2020-01", ended_on="2020-04")])
        assert not any(g["code"] == "under_documented" for g in coach.find(data))

    def test_a_target_with_no_opening_is_asked_about(self):
        data = profile([role(1, "Northwind", [achievement(10, "Launched a thing.")])], summaries=[])
        gap = next(g for g in coach.find(data) if g["code"] == "target_no_summary")
        assert gap["target_key"] == "field-cto"

    def test_an_untagged_claim_is_asked_about(self):
        """A claim tagged to nothing is invisible to the tailor for every kind
        of role — it may as well not be in the record."""
        data = profile([role(1, "Northwind", [achievement(10, "Launched a thing.", targets={})])])
        assert any(g["code"] == "untagged" for g in coach.find(data))

    def test_an_undocumented_claim_is_asked_about(self):
        data = profile([role(1, "Metro", [
            achievement(10, "Generated $9.5M.", confidence="remembered")])])
        gap = next(g for g in coach.find(data) if g["code"] == "unverified")
        assert "remembered" in gap["question"]

    def test_an_undated_talk_is_asked_about(self):
        data = profile([role(1, "Northwind", [achievement(10, "Launched a thing.")])],
                       talks=[{"id": 1, "title": "Knowledge", "happened_on": "", "archived": 0}])
        assert any(g["code"] == "talk_undated" for g in coach.find(data))

    def test_each_undated_talk_is_its_own_question(self):
        """One key for them all let a dismissed question about one talk
        silence every other."""
        data = profile([role(1, "Northwind", [achievement(10, "Launched a thing.")])],
                       talks=[{"id": i, "title": "Talk {}".format(i), "happened_on": "", "archived": 0}
                              for i in (1, 2)])
        keys = [g["gap_key"] for g in coach.find(data) if g["code"] == "talk_undated"]
        assert sorted(keys) == ["talk_undated:1", "talk_undated:2"]
        left = coach.next_questions(data, asked=[{"gap": "talk_undated:1", "status": "dismissed"}], limit=50)
        assert [g["gap_key"] for g in left if g["code"] == "talk_undated"] == ["talk_undated:2"]


class TestItDoesNotCryWolf:
    """Over-flagging is the failure mode. A panel that questions everything is
    a panel nobody reads, which this section has already learned once from the
    verifier."""

    def test_strong_bullets_raise_no_structural_gap(self):
        """The structural checks — outcome, metric, thinness, tagging — must
        stay silent on a record that is good by their own standard."""
        data = profile([role(1, "Northwind", [
            achievement(10, "Launched the first bundled SKU, worth $4M in year one."),
            achievement(11, "Reversed a competitive perception into the flagship alliance."),
            achievement(12, "Grew the partner pipeline by 25%."),
        ])])
        structural = [g for g in coach.find(data) if g["code"] != "facet"]
        assert structural == []

    def test_strong_bullets_can_still_leave_a_dimension_untouched(self):
        """The blind spot this closes. Those three bullets are good, and the
        record still says nothing about the team, who you dealt with, or how
        long it took — none of which a reader of the bullets could notice was
        missing."""
        data = profile([role(1, "Northwind", [
            achievement(10, "Launched the first bundled SKU, worth $4M in year one."),
            achievement(11, "Reversed a competitive perception into the flagship alliance."),
            achievement(12, "Grew the partner pipeline by 25%."),
        ])])
        assert any(g["code"] == "facet" for g in coach.find(data))

    def test_a_record_that_covers_everything_produces_nothing(self):
        """The real "no false positives" test, now that coverage is part of
        what complete means."""
        data = profile([role(1, "Northwind", [
            achievement(10, "Launched the first bundled SKU in six months, worth $4M in year one."),
            achievement(11, "Reversed a competitive perception, inherited as a standoff, "
                            "into the flagship alliance named top-3 by their executives."),
            achievement(12, "Grew the partner pipeline 25% across 40 enterprise customers "
                            "in twelve regions."),
            achievement(13, "Built the ITSM integration architecture on the Salesforce "
                            "platform with a team of nine engineers reporting in."),
        ])])
        assert coach.find(data) == []

    def test_an_archived_role_is_not_coached(self):
        """Kept-but-off history is not a gap. Asking about a job from 2005
        would bury the question about the current one."""
        data = profile([role(1, "Swift Creek", [achievement(10, "Owns a thing.")], archived=1)])
        assert coach.find(data) == []   # including facets: an archived role is not coached

    def test_an_archived_claim_is_not_coached(self):
        data = profile([role(1, "Northwind", [
            achievement(10, "Launched a thing worth $4M."),
            achievement(11, "Owns a retired thing.", archived=1),
        ])])
        assert not any(g.get("achievement_id") == 11 for g in coach.find(data))


class TestTheReading:
    def test_it_counts_rather_than_grades(self):
        """"Four of your twenty-five bullets have no outcome" is actionable.
        "Your résumé scores 72" is not."""
        data = profile([role(1, "Northwind", [
            achievement(10, "Owns a thing."),
            achievement(11, "Launched a thing."),
            achievement(12, "Grew it by 25%.", confidence="remembered"),
        ])])
        reading = coach.summarize(data)

        assert reading == {
            "roles": 1, "bullets": 3, "with_outcome": 2, "without_outcome": 1,
            "unverified": 1, "untagged": 0, "thin_roles": 0,
        }


class TestAskingTwice:
    def test_an_open_question_is_not_re_asked(self):
        """A coach that reopens what you already answered is a coach you stop
        reading."""
        data = profile([role(1, "Northwind", [achievement(10, "Owns a thing.")], ended_on="")])
        first = coach.next_questions(data, asked=[], limit=1)[0]
        asked = [{"gap": first["gap_key"], "role_id": first.get("role_id"),
                  "achievement_id": first.get("achievement_id"),
                  "target_key": first.get("target_key"), "status": "open"}]

        again = coach.next_questions(data, asked=asked, limit=1)
        assert again == [] or again[0]["code"] != first["code"]

    def test_a_dismissed_question_stays_dismissed(self):
        data = profile([role(1, "Northwind", [achievement(10, "Owns a thing.")], ended_on="")])
        first = coach.next_questions(data, asked=[], limit=1)[0]
        asked = [{"gap": first["gap_key"], "role_id": first.get("role_id"),
                  "achievement_id": first.get("achievement_id"),
                  "target_key": first.get("target_key"), "status": "dismissed"}]

        assert all(g["code"] != first["code"] or g.get("role_id") != first.get("role_id")
                   for g in coach.next_questions(data, asked=asked))

    def test_an_answered_question_may_be_asked_again(self):
        """Because answering it should have closed the gap. If the gap is still
        there, the answer did not fix it and the question is still fair."""
        data = profile([role(1, "Northwind", [achievement(10, "Owns a thing.")], ended_on="")])
        first = coach.next_questions(data, asked=[], limit=1)[0]
        asked = [{"gap": first["gap_key"], "role_id": first.get("role_id"),
                  "achievement_id": first.get("achievement_id"),
                  "target_key": first.get("target_key"), "status": "answered"}]

        assert coach.next_questions(data, asked=asked, limit=1)[0]["code"] == first["code"]

    def test_the_list_is_capped(self):
        """A coach that opens with thirty questions gets closed."""
        data = profile([
            role(i, "Company {}".format(i), [achievement(i * 10, "Owns a thing.")])
            for i in range(1, 12)
        ])
        assert len(coach.next_questions(data)) == 5


class TestCoverage:
    """The other half of the analysis: what has never been recorded at all.

    Measured against the real imported history, 32 of 72 role/dimension pairs
    were blank — Pendo touched two of nine. None of that is visible to a check
    that reads bullets, because there is nothing in a bullet to read.
    """

    def test_a_dimension_never_mentioned_is_found(self):
        data = profile([role(1, "Pendo", [
            achievement(10, "Re-architected the platform and integrations.")])])
        facets = {g["facet"] for g in coach.find(data) if g["code"] == "facet"}
        assert "money" in facets or "team" in facets

    def test_a_dimension_that_is_mentioned_is_not_asked_about(self):
        touched = coach.coverage(role(1, "Northwind", [
            achievement(10, "Led a team of nine engineers reporting in.")]))
        assert touched["team"] is True

    def test_a_note_counts_as_recorded(self):
        """Something captured but not yet shaped into a bullet is still
        recorded. Asking about it again would be the coach failing to read its
        own inbox."""
        r = role(1, "Pendo", [achievement(10, "Re-architected the platform.")])
        without = coach.coverage(r)
        with_note = coach.coverage(r, notes=[
            {"role_id": 1, "body": "There were about 40 enterprise customers on it."}])

        assert without["reach"] is False
        assert with_note["reach"] is True

    def test_only_a_couple_are_raised_per_role(self):
        """Pendo has seven missing. Asking about all seven would bury the one
        question about the current role that matters more than any of them."""
        data = profile([role(1, "Pendo", [achievement(10, "Did a thing.")])])
        facets = [g for g in coach.find(data) if g["code"] == "facet"]
        assert len(facets) == coach.FACETS_PER_ROLE

    def test_two_missing_dimensions_are_two_questions(self):
        """Keyed on the facet, not on the role. Keying them the same way would
        let the first suppress the second and the coach would ask about one
        dimension per role forever."""
        data = profile([role(1, "Pendo", [achievement(10, "Did a thing.")])])
        first = next(g for g in coach.next_questions(data, asked=[], limit=9)
                     if g["code"] == "facet")
        asked = [{"gap": first["gap_key"], "role_id": 1,
                  "achievement_id": None, "target_key": None, "status": "open"}]

        remaining = [g for g in coach.next_questions(data, asked=asked, limit=9)
                     if g["code"] == "facet"]
        assert remaining, "the second missing dimension was suppressed by the first"
        assert all(g["facet"] != first["facet"] for g in remaining)

    def test_the_stored_key_distinguishes_two_facets(self):
        """The bug this nearly hid: `record_questions` stored `code`, which is
        just "facet" for all nine, so the questions table's unique index would
        have dropped the second one for a role without a word."""
        data = profile([role(1, "Pendo", [achievement(10, "Did a thing.")])])
        facets = [g for g in coach.find(data) if g["code"] == "facet"]

        assert len({g["gap_key"] for g in facets}) == len(facets)
        assert all(g["gap_key"].startswith("facet:") for g in facets)

    def test_every_facet_carries_a_question_worth_asking(self):
        """A facet with no question is a gap that can be detected and not
        raised, which is the same as not detecting it."""
        for key, label, pattern, question in coach.FACETS:
            assert key and label and pattern
            assert len(question) > 40, "{} has no real question".format(key)
            assert question.strip().endswith((".", "?")), key


class TestSmallBatches:
    def test_one_question_is_the_loudest_one(self):
        """The reservation is a cap on crowding, and at limit=1 reserving two
        slots would leave none for anything else. A rule that inverts itself at
        the edges is worse than no rule."""
        data = profile([role(1, "Northwind", [achievement(10, "Owns a thing.")], ended_on="")])
        assert len(coach.next_questions(data, limit=1)) == 1
        assert coach.next_questions(data, limit=1)[0]["code"] == "role_no_outcome"


class TestBothKindsGetAsked:
    """Severity alone lets structural gaps starve coverage ones.

    Measured on the real record: 26 structural gaps against a cap of five, so a
    coverage question would never once have been asked — and those are the ones
    that find what was never written down at all.
    """

    def test_a_batch_reserves_room_for_coverage(self):
        data = profile([
            role(i, "Company {}".format(i), [achievement(i * 10, "Owns a thing.")])
            for i in range(1, 12)
        ])
        batch = coach.next_questions(data)

        assert len(batch) == 5
        assert sum(1 for g in batch if g["code"] == "facet") == coach.FACET_SLOTS
        assert sum(1 for g in batch if g["code"] != "facet") == 5 - coach.FACET_SLOTS

    def test_the_reservation_does_not_invent_questions(self):
        """A record with nothing missing gets no coverage questions, reserved
        slots or not — the slots are a cap on crowding, not a quota to fill."""
        data = profile([role(1, "Northwind", [
            achievement(10, "Launched the first bundled SKU in six months, worth $4M in year one."),
            achievement(11, "Reversed a perception, inherited as a standoff, into the "
                            "flagship alliance named top-3 by their executives."),
            achievement(12, "Grew pipeline 25% across 40 enterprise customers in twelve regions."),
            achievement(13, "Built the ITSM architecture on the Salesforce platform with "
                            "a team of nine engineers reporting in."),
        ])])
        assert coach.next_questions(data) == []

    def test_structural_gaps_still_lead(self):
        """Reserved, not promoted. The loudest thing on the list is still the
        role that reads entirely as a job description."""
        data = profile([role(1, "Northwind", [
            achievement(10, "Owns go-to-market strategy."),
        ], ended_on="")])
        batch = coach.next_questions(data)
        assert batch[0]["code"] != "facet"


class TestFollowUps:
    """The questions a person who was listening would ask next.

    Derived from what the answer does not contain rather than generated from
    what it does. A model asked to follow up on an answer produces the
    interviewer's stock second question; the absence of a dimension produces
    the question somebody paying attention would ask.
    """

    ROLE = role(1, "Northwind", [achievement(10, "Owns go-to-market strategy.")])
    ANSWER = ("I was responsible for the Globex partnership. It started badly, "
              "they saw us as a competitor. By the end we were selling together.")

    def test_it_asks_about_what_the_answer_left_out(self):
        asked = {f["facet"] for f in coach.follow_ups(self.ANSWER, self.ROLE)}
        assert "team" in asked or "money" in asked

    def test_it_does_not_ask_about_what_the_answer_covered(self):
        """"It started badly … by the end" is a before-and-after, however it is
        phrased."""
        asked = {f["facet"] for f in coach.follow_ups(self.ANSWER, self.ROLE)}
        assert "before_after" not in asked

    def test_a_conversational_duration_counts(self):
        """The detectors were written for bullets — "in six months" — and were
        being applied to prose. "took about six months" is the same fact said
        the way a person says it, and reading it as silence made the coach ask
        a question that had just been answered."""
        answered = self.ANSWER + " The whole thing took about six months."
        asked = {f["facet"] for f in coach.follow_ups(answered, self.ROLE)}
        assert "speed" not in asked

    def test_a_conversational_team_size_counts(self):
        answered = self.ANSWER + " There were nine of us on it by the end."
        asked = {f["facet"] for f in coach.follow_ups(answered, self.ROLE)}
        assert "team" not in asked

    def test_bare_we_does_not_count_as_a_team(self):
        """Deliberately not matched. "we" is in almost every sentence anyone
        writes about their own work, and matching it would suppress the
        question everywhere — a detector that always fires is a detector that
        says nothing."""
        asked = {f["facet"] for f in coach.follow_ups(
            "We rebuilt the whole thing and we were pleased with it.", self.ROLE)}
        assert "team" in asked

    def test_it_does_not_ask_about_what_the_role_already_records(self):
        """Asking "who else was in this" about a job whose bullets already name
        a team of nine is the coach not paying attention, which is how a person
        learns to skip the section."""
        staffed = role(1, "Northwind", [
            achievement(10, "Led a team of nine engineers reporting in.")])
        asked = {f["facet"] for f in coach.follow_ups(self.ANSWER, staffed)}
        assert "team" not in asked

    def test_it_is_capped(self):
        """Three is a conversation. Nine is a form."""
        assert len(coach.follow_ups("Something happened.", self.ROLE)) <= 3

    def test_a_thorough_answer_ends_the_conversation(self):
        thorough = (
            "When I arrived the Globex relationship was a standoff. Over about "
            "six months, with nine of us across two companies, we rebuilt it on the "
            "Salesforce platform integration and briefed their executives quarterly. "
            "It ended up worth $4M of joint pipeline across 40 enterprise customers, "
            "we were named a top-3 partner, and the playbook we published is still used.")
        assert coach.follow_ups(thorough, self.ROLE) == []

    def test_every_facet_has_a_follow_up_of_its_own(self):
        """A dimension that can be detected as missing and has nothing to ask
        about it is a dimension that is silently never raised."""
        for key, _label, _pattern, _question in coach.FACETS:
            assert key in coach.FOLLOW_UPS, key
            assert len(coach.FOLLOW_UPS[key]) > 30


class TestFieldsSettleCoverage:
    """Where a field exists it answers the question, rather than being searched
    for words a detector happens to know."""

    def test_a_team_size_covers_the_team_dimension(self):
        bare = role(1, "Northwind", [achievement(10, "Owns the alliance portfolio.")])
        assert coach.coverage(bare)["team"] is False

        staffed = dict(bare, team_direct=2, team_indirect=9)
        assert coach.coverage(staffed)["team"] is True

    def test_a_number_alone_would_never_match_a_word_pattern(self):
        """The reason fields beat prose here: nine people recorded as 9 has no
        word in it for a keyword detector to find."""
        assert not coach._FACET_PATTERNS["team"].search("2 9")
        assert coach.coverage(dict(role(1, "X", []), team_direct=9))["team"] is True

    def test_technologies_cover_the_tech_dimension(self):
        filled = dict(role(1, "X", [achievement(10, "Did a thing.")]),
                      technologies="Globex, Salesforce")
        assert coach.coverage(filled)["tech"] is True

    def test_reporting_line_covers_seniority(self):
        filled = dict(role(1, "X", [achievement(10, "Did a thing.")]), reported_to="CRO")
        assert coach.coverage(filled)["seniority"] is True

    def test_scope_text_is_still_searched_like_prose(self):
        """It is free text on purpose — what "scope" means differs too much
        between a solution architect and a field CTO for columns — so it is
        read the same way a bullet is."""
        filled = dict(role(1, "X", [achievement(10, "Did a thing.")]),
                      scope="Owned a $4M budget across APAC")
        assert coach.coverage(filled)["money"] is True

    def test_an_empty_field_settles_nothing(self):
        filled = dict(role(1, "X", [achievement(10, "Did a thing.")]),
                      reported_to="", technologies="   ", team_direct=0)
        touched = coach.coverage(filled)
        assert touched["seniority"] is False
        assert touched["tech"] is False
        assert touched["team"] is False


class TestTheArc:
    """The shape of the whole record.

    Everything else in this module reads one role or one bullet. A career has a
    through-line neither can see, and it is the part a person is worst at
    describing about themselves because they lived it one job at a time.
    """

    CAREER = profile([
        role(1, "Metro", [achievement(10, "Sold IT contracts to the public sector.")],
             started_on="2012-10", ended_on="2014-12"),
        role(2, "Pendo", [achievement(20, "Re-architected the Salesforce platform.")],
             started_on="2016-12", ended_on="2017-04"),
        role(3, "Samanage", [achievement(30, "Built the Salesforce ITSM integration.")],
             started_on="2017-04", ended_on="2019-05"),
        role(4, "Northwind", [achievement(40, "Launched the Salesforce OEM product.")],
             started_on="2021-02", ended_on=""),
    ], summaries=[{"target_key": None, "body": "An opening that mentions nothing in particular."}])

    def test_a_short_stint_is_raised(self):
        """Four months is a question somebody will ask, and the answer is much
        better prepared than assembled in the room."""
        found = coach.arc(self.CAREER, today="2026-09")
        assert [s["months"] for s in found["short"]] == [4]

    def test_a_current_role_is_not_called_short(self):
        """"You have only been there eight months" is an observation about the
        calendar, not a question anybody asks."""
        recent = profile([role(1, "Northwind", [achievement(10, "Did a thing.")],
                               started_on="2026-01", ended_on="")])
        assert coach.arc(recent, today="2026-09")["short"] == []

    def test_a_role_that_has_not_started_reads_as_no_time_served(self):
        """An accepted offer is a real state, and it was rendering as "-40 mo"
        of tenure on the screen. Zero is the honest reading, and it keeps the
        role out of the density check, which needs a year before a rate means
        anything."""
        future = profile([role(1, "Next", [achievement(10, "Will do a thing.")],
                               started_on="2030-01", ended_on="")])
        found = coach.arc(future, today="2026-09")

        assert found["roles"][0]["months"] == 0
        assert found["short"] == []
        assert not any(g["code"] == "under_documented" for g in coach.find(future))

    def test_a_gap_in_the_history_is_found(self):
        found = coach.arc(self.CAREER, today="2026-09")
        gaps = [g for g in found["gaps"] if g["kind"] == "gap"]
        # 2014-12 to 2016-12, and 2019-05 to 2021-02.
        assert {g["months"] for g in gaps} == {24, 21}

    def test_a_notice_period_is_not_a_gap(self):
        """One month between two jobs is how leaving works."""
        tight = profile([
            role(1, "A", [achievement(10, "x")], started_on="2020-01", ended_on="2021-01"),
            role(2, "B", [achievement(20, "y")], started_on="2021-02", ended_on=""),
        ])
        assert coach.arc(tight, today="2026-09")["gaps"] == []

    def test_an_overlap_is_reported_as_one(self):
        overlapping = profile([
            role(1, "A", [achievement(10, "x")], started_on="2020-01", ended_on="2021-06"),
            role(2, "B", [achievement(20, "y")], started_on="2021-01", ended_on=""),
        ])
        found = coach.arc(overlapping, today="2026-09")["gaps"]
        assert found and found[0]["kind"] == "overlap" and found[0]["months"] == 5

    def test_a_thread_spans_the_roles_it_appears_in(self):
        threads = {t["term"]: t for t in coach.arc(self.CAREER, today="2026-09")["threads"]}
        assert threads["Salesforce"]["roles"] == 3
        assert threads["Salesforce"]["from"] == "2016"
        assert threads["Salesforce"]["to"] == "2021"

    def test_an_employer_is_not_a_theme(self):
        """Three roles at one company would otherwise make the employer the
        strongest thread in the career — true, and useless."""
        threads = {t["term"] for t in coach.arc(self.CAREER, today="2026-09")["threads"]}
        assert "Northwind" not in threads and "Samanage" not in threads

    def test_a_sentence_opener_is_not_a_theme(self):
        """The first version reported "Led" and "Administrated" as
        career-spanning themes. A capital letter at the start of a sentence is
        grammar, not meaning — the same lesson writer.py learned about proper
        nouns."""
        verby = profile([
            role(1, "A", [achievement(10, "Led the thing.")], started_on="2020-01", ended_on="2021-01"),
            role(2, "B", [achievement(20, "Led the other thing.")], started_on="2021-02", ended_on=""),
        ])
        assert {t["term"] for t in coach.arc(verby, today="2026-09")["threads"]} == set()

    def test_a_two_word_product_stays_one_thread(self):
        """Matching word by word made the two-word half of the pattern dead
        code, so "Service Cloud" came back as "Service" and "Cloud" — two
        themes where there is one product."""
        cloudy = profile([
            role(1, "A", [achievement(10, "Built on Service Cloud for them.")],
                 started_on="2020-01", ended_on="2021-01"),
            role(2, "B", [achievement(20, "Extended the Service Cloud build.")],
                 started_on="2021-02", ended_on=""),
        ])
        threads = {t["term"] for t in coach.arc(cloudy, today="2026-09")["threads"]}
        assert "Service Cloud" in threads
        assert "Service" not in threads and "Cloud" not in threads


class TestTheArcRaisesQuestions:
    def test_an_unclaimed_thread_is_asked_about(self):
        """The one observation here that is about the story rather than the
        record: six years of one thing, invisible in the paragraph a reader
        reads first."""
        found = [g for g in coach.find(TestTheArc.CAREER) if g["code"] == "thread_unclaimed"]
        assert any("Salesforce" in g["question"] for g in found)

    def test_a_thread_the_opening_already_names_is_not_raised(self):
        claimed = dict(TestTheArc.CAREER, summaries=[
            {"target_key": None, "body": "Six years of Salesforce platform work."}])
        found = [g for g in coach.find(claimed) if g["code"] == "thread_unclaimed"]
        assert not any("Salesforce" in g["question"] for g in found)

    def test_the_opening_check_uses_word_boundaries(self):
        """`"IT" in "with"` is true. Matching by substring silently suppresses
        exactly the short acronyms — AI, PM, GTM — a summary is most likely to
        omit."""
        career = profile([
            role(i, "C{}".format(i), [achievement(i * 10, "Shipped an AI feature.")],
                 started_on="20{}-01".format(14 + i), ended_on="20{}-01".format(15 + i))
            for i in (1, 2, 3)
        ], summaries=[{"target_key": None, "body": "I have worked with many things."}])
        found = [g for g in coach.find(career) if g["code"] == "thread_unclaimed"]
        assert any("AI" in g["question"] for g in found), "'AI' was swallowed by 'with'"

    def test_two_unclaimed_threads_are_two_questions(self):
        """Same shape as facets: one code, many values. A bare code would let
        the first thread suppress every other."""
        found = [g for g in coach.find(TestTheArc.CAREER) if g["code"] == "thread_unclaimed"]
        assert len({g["gap_key"] for g in found}) == len(found)
        assert all(g["gap_key"].startswith("thread:") for g in found)


class TestSeriesTalks:
    """A talk given fifteen times is not fifteen talks, and it is not one
    either. The count is the entire reason a roadshow is worth listing —
    "spoke at the World Tour" and "spoke at the World Tour fifteen times across
    five regions" are different claims."""

    def series(self, **kw):
        talk = {"id": 1, "title": "Northwind Converge World Tour", "venue": "Northwind",
                "happened_on": "2024", "through": "", "times": 1, "regions": 0,
                "archived": 0}
        talk.update(kw)
        return profile([role(1, "T", [achievement(10, "Did a thing.")])], talks=[talk])

    def test_a_series_recorded_once_is_asked_about(self):
        found = [g for g in coach.find(self.series()) if g["code"] == "talk_series"]
        assert found and "World Tour" in found[0]["question"]

    def test_a_series_with_a_count_is_not(self):
        found = [g for g in coach.find(self.series(times=15, through="2026"))
                 if g["code"] == "talk_series"]
        assert found == []

    @pytest.mark.parametrize("title", [
        "Northwind Converge World Tour", "Globex AI Summit series",
        "The Annual Partner Roadshow", "London User Group",
    ])
    def test_titles_that_describe_a_series_are_recognized(self, title):
        found = [g for g in coach.find(self.series(title=title))
                 if g["code"] == "talk_series"]
        assert found, title

    def test_a_one_off_title_is_not(self):
        """"Unstoppable Business with Autonomous IT" is a talk, not a
        program. Asking how many times he gave it would be the tool guessing
        at what a title means."""
        found = [g for g in coach.find(self.series(title="Unstoppable Business with Autonomous IT"))
                 if g["code"] == "talk_series"]
        assert found == []

    def test_a_series_can_still_be_undated(self):
        """Two different questions about one row. Answering "how many times"
        does not supply a date, and the earlier version returned before it
        could ask for one."""
        codes = {g["code"] for g in coach.find(self.series(happened_on=""))}
        assert "talk_series" in codes and "talk_undated" in codes

    def test_two_series_are_two_questions(self):
        data = profile([role(1, "T", [achievement(10, "x")])], talks=[
            {"id": 1, "title": "A World Tour", "happened_on": "2024", "times": 1, "archived": 0},
            {"id": 2, "title": "A Summit series", "happened_on": "2025", "times": 1, "archived": 0},
        ])
        found = [g for g in coach.find(data) if g["code"] == "talk_series"]
        assert len({g["gap_key"] for g in found}) == 2


class TestTheMonthlyReview:
    """Everything else here is pull — true when you open the screen, invisible
    the rest of the time. A record decays because things happen and nobody
    writes them down, and the moment to record a keynote is the week you gave
    it."""

    CAREER = profile([
        role(1, "Northwind", [
            achievement(10, "Owns the alliance portfolio."),
            achievement(11, "Influenced 25% of pipeline.", as_of="2025-01"),
        ], started_on="2026-01", ended_on=""),
    ])

    def test_it_names_a_figure_going_stale(self):
        digest = coach.review(self.CAREER, today="2026-09")
        assert digest["stale"] and digest["stale"][0]["months"] == 20

    def test_a_fresh_figure_is_not_stale(self):
        fresh = profile([role(1, "T", [achievement(10, "x", as_of="2026-08")])])
        assert coach.review(fresh, today="2026-09")["stale"] == []

    def test_it_counts_notes_captured_and_never_shaped(self):
        digest = coach.review(self.CAREER, notes=[
            {"id": 1, "body": "something", "promoted_to": ""},
            {"id": 2, "body": "shaped", "promoted_to": "achievements:5"},
        ], today="2026-09")
        assert digest["unshaped"] == 1

    def test_it_carries_only_a_few_questions(self):
        """A digest that lists everything is one nobody opens twice."""
        assert len(coach.review(self.CAREER, today="2026-09")["top"]) <= coach.REVIEW_ITEMS

    def test_the_message_reads_as_sentences(self):
        """"11 remit-only" means nothing on a lock screen."""
        text = coach.review_message(coach.review(self.CAREER, today="2026-09"))
        assert "responsible for" in text
        assert "months old" in text

    def test_a_complete_record_says_so_rather_than_padding(self):
        done = profile([role(1, "T", [
            achievement(10, "Launched the SKU in six months, worth $4M across 40 customers."),
            achievement(11, "Reversed a standoff, inherited badly, into the flagship alliance, "
                            "named top-3 by their executives."),
            achievement(12, "Built the integration on the Salesforce platform with nine engineers."),
        # Eighteen months, not thirty-two. An earlier version of this fixture
        # called itself complete while carrying three lines across nearly three
        # years, which the density check was right to flag.
        ], started_on="2025-03", ended_on="")])
        text = coach.review_message(coach.review(done, today="2026-09"))
        assert "Nothing outstanding" in text

    def test_it_honors_a_dismissal(self):
        """The bug this class exists to prevent, found by probing rather than
        by a test: the screen honored a dismissal and the digest did not, so
        the monthly notification would push a question you had explicitly
        declined — into the one channel you cannot skim past."""
        # Same `today` on both sides. `next_questions` measures a current role
        # up to it, so asking undated and comparing against a dated digest lets
        # the two disagree about which question is first — and then this
        # assertion passes because the key is absent rather than because it was
        # filtered, which is the one way this test could stop testing anything.
        first = coach.next_questions(self.CAREER, limit=1, today=AS_OF)[0]
        asked = [{"gap": first["gap_key"], "role_id": first.get("role_id"),
                  "achievement_id": first.get("achievement_id"),
                  "target_key": first.get("target_key"), "status": "dismissed"}]

        digest = coach.review(self.CAREER, today=AS_OF, asked=asked)
        assert all(g["gap_key"] != first["gap_key"] for g in digest["top"])

    def test_without_that_it_would_re_ask(self):
        """The negative half, so the guard cannot quietly stop guarding."""
        first = coach.next_questions(self.CAREER, limit=1, today=AS_OF)[0]
        digest = coach.review(self.CAREER, today=AS_OF)
        assert any(g["gap_key"] == first["gap_key"] for g in digest["top"])

    def test_the_stale_threshold_matches_the_editor(self):
        """The screen warns at six months. Two thresholds for one idea is two
        places to be wrong."""
        assert coach.STALE_MONTHS == 6
