"""Which discovery rows are worth spending a search on.

The research pass runs against every unresolved row on a schedule, so anything
that can never resolve is not a one-off cost — it is a standing one.
"""

from __future__ import annotations

import pytest

from app.models import Discovery, normalize_name
from app.services import discoveries

class TestPlaceholderNamesAreNotResearched:
    """A row with no real name is not a question search can answer.

    The research query is "<name> <where> restaurant", so a row called
    "unnamed bar" searches for the literal word "unnamed". It finds nothing,
    the precision stays unresolved, and `_needs_research` says yes again next
    run — a loop that costs a search and an LLM extraction every time and can
    never terminate.

    Two of these turned up in the logs of a real discovery run: "unnamed bar
    restaurant" and "unnamed rotisserie tavern Carroll Gardens restaurant".
    """

    @pytest.mark.parametrize("name", [
        "unnamed bar",
        "Unnamed rotisserie tavern",
        "unspecified West Village spot",
        "not named yet",
        "no name given",
    ])
    def test_a_placeholder_named_row_is_never_due(self, name):
        row = Discovery(
            name=name, normalized_name=normalize_name(name),
            priority_tier="brooklyn", status="new", opening_date_precision=None,
        )
        assert discoveries._needs_research(row) is False

    def test_a_real_name_with_no_date_is_still_due(self):
        """The guard must not swallow the ordinary case it sits next to."""
        row = Discovery(
            name="Chez Ma Tante", normalized_name=normalize_name("Chez Ma Tante"),
            priority_tier="brooklyn", status="new", opening_date_precision=None,
        )
        assert discoveries._needs_research(row) is True

    def test_a_name_merely_containing_the_word_is_still_researched(self):
        """The marker has to start the name, not appear in it. A restaurant
        genuinely called "The Unnamed" is a real place with a real name."""
        row = Discovery(
            name="The Unnamed", normalized_name=normalize_name("The Unnamed"),
            priority_tier="brooklyn", status="new", opening_date_precision=None,
        )
        assert discoveries._needs_research(row) is True

    def test_new_candidates_with_placeholder_names_are_still_rejected(self):
        """The creation-time backstop is what stops these arriving at all; this
        guard is for rows that predate it. Both, not either."""
        assert discoveries._looks_like_a_placeholder_name("unnamed bar") is True
        assert discoveries._looks_like_a_placeholder_name("Chez Ma Tante") is False
