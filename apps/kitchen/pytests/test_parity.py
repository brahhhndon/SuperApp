"""The Python port agrees with the JavaScript it replaces, case for case.

Phase 2 moves kitchen's server from Express to FastAPI. `lib/validate.js` and
`lib/matcher.js` are the risky part of that: 300 lines of regex-heavy code with
a documented false-positive history, and CLAUDE.md is explicit that changing
them without running the tests is how old bugs come back.

Porting the test cases is necessary but not sufficient — the ported tests only
check the behaviors somebody already thought to write down. This runs *both*
implementations over one shared corpus and compares every field, so a
disagreement nobody anticipated still fails.

The JavaScript stays authoritative until the port is proven. When these pass,
the Python is a drop-in.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest

from kitchen import matcher, validate

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS_PATH = os.path.join(HERE, "corpus.json")
RUNNER = os.path.join(HERE, "parity_runner.mjs")

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node is needed to run the JavaScript side"
)


@pytest.fixture(scope="module")
def corpus():
    with open(CORPUS_PATH, encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture(scope="module")
def js_results():
    """One node invocation for the whole corpus, not one per case."""
    proc = subprocess.run(
        ["node", RUNNER], capture_output=True, text=True, cwd=HERE, timeout=120
    )
    if proc.returncode != 0:
        pytest.fail("JavaScript runner failed:\n{}".format(proc.stderr))
    return json.loads(proc.stdout)


def _py_matcher(case):
    return {
        "coverLine": matcher.cover_line(case["line"], case["onHand"], case["staples"]),
        "partMatchesOnHand": matcher.part_matches(case["line"], case["onHand"]),
        "partMatchesStaples": matcher.part_matches(case["line"], case["staples"]),
        "haveMatches": matcher.have_matches(case["line"], case["onHand"]),
        "ingTokens": matcher.ing_tokens(case["line"]),
        "splitParts": matcher.split_parts(case["line"]),
    }


def _py_validate(recipe):
    return {
        "issues": validate.validate_recipe(recipe),
        "durations": validate.scan_durations(recipe.get("instructions") or ""),
        "ovenTemps": validate.oven_temps(recipe.get("instructions") or ""),
    }


# ── Matcher ──────────────────────────────────────────────────────────────────


class TestMatcherParity:
    def test_the_corpus_is_not_empty(self, corpus):
        """A parity suite that silently compares nothing passes forever."""
        assert len(corpus["matcher"]) >= 30

    def test_every_matcher_case_agrees(self, corpus, js_results):
        mismatches = []
        for case, expected in zip(corpus["matcher"], js_results["matcher"]):
            actual = _py_matcher(case)
            for field in expected:
                if actual[field] != expected[field]:
                    mismatches.append(
                        "{!r} · {}: js={!r} py={!r}".format(
                            case["line"], field, expected[field], actual[field]
                        )
                    )
        assert not mismatches, "Python and JavaScript disagree:\n  " + "\n  ".join(mismatches)

    def test_the_three_valued_return_survives_the_port(self, corpus, js_results):
        """`part_matches` returns None as well as True/False, and `cover_line`
        depends on the difference between "not covered" and "nothing to cover".
        Python's None and JavaScript's null must line up exactly."""
        for case, expected in zip(corpus["matcher"], js_results["matcher"]):
            actual = _py_matcher(case)
            assert (actual["partMatchesOnHand"] is None) == (
                expected["partMatchesOnHand"] is None
            ), case["line"]
            assert (actual["coverLine"] is None) == (expected["coverLine"] is None), case["line"]


# ── Validator ────────────────────────────────────────────────────────────────


class TestValidateParity:
    def test_the_corpus_is_not_empty(self, corpus):
        assert len(corpus["validate"]) >= 12

    def test_every_recipe_produces_the_same_issues(self, corpus, js_results):
        """Compared including message text and ordering. A prettier phrasing is
        a behavioral change wearing a tidy hat — the UI groups on these
        strings."""
        mismatches = []
        for recipe, expected in zip(corpus["validate"], js_results["validate"]):
            actual = _py_validate(recipe)
            if actual["issues"] != expected["issues"]:
                mismatches.append(
                    "{}\n    js={}\n    py={}".format(
                        (recipe.get("instructions") or "")[:50],
                        expected["issues"],
                        actual["issues"],
                    )
                )
        assert not mismatches, "Issue lists differ:\n  " + "\n  ".join(mismatches)

    def test_duration_scanning_agrees(self, corpus, js_results):
        for recipe, expected in zip(corpus["validate"], js_results["validate"]):
            actual = _py_validate(recipe)
            assert actual["durations"] == expected["durations"], recipe.get("instructions")

    def test_oven_temperature_extraction_agrees(self, corpus, js_results):
        """The three guards here — doneness readings, internal temps, and a
        missing bake cue — are the false-positive history in miniature."""
        for recipe, expected in zip(corpus["validate"], js_results["validate"]):
            actual = _py_validate(recipe)
            assert actual["ovenTemps"] == expected["ovenTemps"], recipe.get("instructions")

    def test_severities_are_the_same_set(self, corpus, js_results):
        for recipe, expected in zip(corpus["validate"], js_results["validate"]):
            actual = _py_validate(recipe)
            assert [i["sev"] for i in actual["issues"]] == [i["sev"] for i in expected["issues"]]


# ── Number formatting, where the two languages genuinely differ ──────────────


class TestNumberFormatting:
    @pytest.mark.parametrize(
        "minutes,expected",
        [(0, "0m"), (5, "5m"), (59, "59m"), (60, "1h"), (90, "1h 30m"), (120, "2h"), (135, "2h 15m")],
    )
    def test_fmt_time_matches_the_javascript(self, minutes, expected):
        """JavaScript prints 2 for 2.0; Python's str() prints "2.0". These
        strings go into user-facing messages that the parity test compares
        character for character."""
        assert validate.fmt_time(minutes) == expected

    def test_fmt_time_handles_nothing(self):
        assert validate.fmt_time(None) == "—"
