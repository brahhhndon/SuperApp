"""Generate, validate, audit and improve.

No network: `core.llm.call_model` is replaced per test. What is being checked is
the routing around the provider call — which provider gets picked, what the
budget does, what is written to the database and what deliberately is not.

The last of those is the one that matters most. **Neither audit nor improve ever
writes a fix.** Both hand it back as `pendingFix` for review, and it only reaches
the database through the ordinary `PUT`, the same path as a manual edit.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from core import budget as core_budget
from core import llm as core_llm

from kitchen import deps


@pytest.fixture(autouse=True)
def _clean_budget():
    core_budget.reset()
    yield
    core_budget.reset()


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in ("CF_TEAM_DOMAIN", "CF_ACCESS_AUD", "CF_ACCESS_ALLOWED_EMAILS", "TRUSTED_NETWORKS"):
        monkeypatch.delenv(name, raising=False)
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY", "CEREBRAS_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.setenv(name, "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

    # No create_all: the migration runner builds the schema, which is the same
    # path a fresh deployment takes. Seeding off, so an empty box stays empty.
    monkeypatch.setenv("SEED_ON_STARTUP", "false")
    deps.configure(str(tmp_path / "recipes.db"))

    from kitchen.main import app

    with TestClient(app, client=("127.0.0.1", 51234)) as c:
        yield c


@pytest.fixture
def model(monkeypatch):
    """Replaces the provider call. Records what was asked, returns what you set."""
    calls = []

    class Recorder:
        response = []
        error = None

        def __call__(self, prompt, max_tokens, provider, config, effort=None):
            calls.append({"prompt": prompt, "max_tokens": max_tokens, "provider": provider, "effort": effort})
            if self.error:
                raise self.error
            return self.response

        @property
        def calls(self):
            return calls

    recorder = Recorder()
    monkeypatch.setattr(core_llm, "call_model", recorder)
    return recorder


def a_recipe(**overrides):
    base = {
        "title": "Chicken Thighs",
        "cat": "Dinner",
        "status": "In rotation",
        "protein": "Chicken",
        "servings": 4,
        "ingredients": "2 lb chicken thighs\nsalt",
        "instructions": "1. Sear the thighs to 165°F.",
    }
    base.update(overrides)
    return base


def create(client, **overrides):
    return client.post("/api/recipes", json=a_recipe(**overrides)).json()


# ── Generate ─────────────────────────────────────────────────────────────────


class TestGenerate:
    def test_ideas_reports_which_provider_answered(self, client, model):
        """Not which was asked for. The client needs the real one so Validate
        can pick a different one."""
        salad = {"title": "Kale Salad", "ingredients": "1 bunch kale", "instructions": "1. Toss the kale."}
        model.response = [salad]
        body = client.post("/api/generate/ideas", json={"onHand": ["kale"]}).json()
        assert body["provider"] in core_llm.FREE_PROVIDERS
        assert body["items"] == [salad]

    def test_the_prompt_carries_what_is_on_hand(self, client, model):
        model.response = []
        client.post(
            "/api/generate/ideas",
            json={"onHand": ["kale", "carrots"], "pantryStaples": ["salt"]},
        )
        assert "kale, carrots" in model.calls[0]["prompt"]
        assert "Pantry staples always available: salt" in model.calls[0]["prompt"]

    def test_strict_shopping_mode_changes_the_instruction(self, client, model):
        model.response = []
        client.post("/api/generate/ideas", json={"onHand": ["kale"], "shoppingMode": "strict"})
        client.post("/api/generate/ideas", json={"onHand": ["kale"], "shoppingMode": "open"})
        assert "Use ONLY the on-hand ingredients" in model.calls[0]["prompt"]
        assert "Use ONLY the on-hand ingredients" not in model.calls[1]["prompt"]

    def test_components_asks_for_components_not_meals(self, client, model):
        model.response = []
        client.post("/api/generate/components", json={"onHand": ["basil"]})
        assert "Do NOT suggest full meals" in model.calls[0]["prompt"]

    def test_claude_is_only_used_when_asked_for(self, client, model):
        model.response = []
        client.post("/api/generate/ideas", json={"onHand": ["kale"], "provider": "claude"})
        assert model.calls[0]["provider"] == "claude"

    def test_claude_is_sent_an_effort_per_job(self, client, model):
        """AI model review, Nov 19, item 3: Sonnet's default effort is high, and its
        thinking came out of the 2,500-token answer. Ideas think at medium,
        components and fixes at low; core.llm adds the thinking room."""
        model.response = []
        client.post("/api/generate/ideas", json={"onHand": ["kale"], "provider": "claude"})
        client.post("/api/generate/components", json={"onHand": ["kale"], "provider": "claude"})
        assert [(c["effort"], c["max_tokens"]) for c in model.calls] == [("medium", 2500), ("low", 2500)]

    def test_the_free_path_sends_no_effort(self, client, model):
        model.response = []
        client.post("/api/generate/ideas", json={"onHand": ["kale"]})
        assert model.calls[0]["effort"] is None

    def test_claude_is_never_reached_by_the_free_fallback(self, client, model):
        """It is the one that costs money."""
        model.response = []
        for _ in range(6):
            client.post("/api/generate/ideas", json={"onHand": ["kale"]})
        assert all(c["provider"] != "claude" for c in model.calls)

    def test_a_provider_failure_is_a_502_with_the_reason(self, client, model):
        model.error = core_llm.ProviderError("model decommissioned")
        response = client.post("/api/generate/ideas", json={"onHand": ["kale"]})
        assert response.status_code == 502
        assert "decommissioned" in json.dumps(response.json())

    def test_claude_over_budget_is_a_429(self, client, model):
        model.response = []
        for _ in range(20):
            core_budget.within_budget("claude", feature="kitchen")
        response = client.post(
            "/api/generate/ideas", json={"onHand": ["kale"], "provider": "claude"}
        )
        assert response.status_code == 429

    def test_generation_is_charged_to_kitchen(self, client, model):
        """The whole point of the shared budget: spending is attributed."""
        model.response = []
        client.post("/api/generate/ideas", json={"onHand": ["kale"]})
        spent = sum(
            core_budget.default().usage(p)["by_feature"].get("kitchen", 0)
            for p in core_llm.FREE_PROVIDERS
        )
        assert spent >= 1


# ── Validate ─────────────────────────────────────────────────────────────────


class TestValidate:
    def test_the_checker_is_never_the_provider_that_generated_it(self, client, model):
        model.response = [{"ok": True, "note": ""}]
        body = client.post(
            "/api/generate/validate",
            json={"recipe": a_recipe(), "provider": "groq"},
        ).json()
        assert body["provider"] != "groq"

    def test_the_checker_prefers_a_genuinely_different_model(self, client, model):
        """Groq and Cerebras serve the same model under two names, so one
        checking the other is not a second opinion."""
        model.response = [{"ok": True, "note": ""}]
        body = client.post(
            "/api/generate/validate", json={"recipe": a_recipe(), "provider": "groq"}
        ).json()
        assert body["provider"] != "cerebras"

    def test_repeated_validation_cycles_through_providers(self, client, model):
        model.response = [{"ok": True, "note": ""}]
        first = client.post(
            "/api/generate/validate", json={"recipe": a_recipe(), "provider": "groq"}
        ).json()["provider"]
        second = client.post(
            "/api/generate/validate",
            json={"recipe": a_recipe(), "provider": "groq", "alreadyChecked": [first]},
        ).json()["provider"]
        assert first != second

    def test_running_out_of_providers_is_a_400(self, client, model):
        """Derived from FREE_PROVIDERS rather than naming them.

        This listed the other three by hand and broke the day a fifth provider
        was added — correctly, because there was no longer anyone left to ask.
        The behavior under test is "every provider has had a turn", which is a
        property of the list, not of its length.
        """
        from core.llm import FREE_PROVIDERS

        model.response = [{"ok": True, "note": ""}]
        response = client.post(
            "/api/generate/validate",
            json={
                "recipe": a_recipe(),
                "provider": "groq",
                "alreadyChecked": [p for p in FREE_PROVIDERS if p != "groq"],
            },
        )
        assert response.status_code == 400

    def test_a_claude_generated_suggestion_cannot_be_validated(self, client, model):
        """Enforced server-side, not skipped client-side."""
        response = client.post(
            "/api/generate/validate", json={"recipe": a_recipe(), "provider": "claude"}
        )
        assert response.status_code == 400

    def test_a_recipe_without_instructions_is_a_400(self, client, model):
        response = client.post(
            "/api/generate/validate",
            json={"recipe": {"title": "X"}, "provider": "groq"},
        )
        assert response.status_code == 400

    def test_a_flagged_suggestion_comes_back_with_its_fix(self, client, model):
        model.response = [
            {
                "ok": False,
                "note": "no doneness temp",
                "fix": {"ingredients": "fixed ings", "instructions": "fixed steps"},
            }
        ]
        body = client.post(
            "/api/generate/validate", json={"recipe": a_recipe(), "provider": "groq"}
        ).json()
        assert body["ok"] is False
        assert body["fix"]["ingredients"] == "fixed ings"

    def test_a_fix_on_an_ok_verdict_is_discarded(self, client, model):
        """A fix only means something alongside a problem."""
        model.response = [
            {"ok": True, "note": "", "fix": {"ingredients": "x", "instructions": "y"}}
        ]
        body = client.post(
            "/api/generate/validate", json={"recipe": a_recipe(), "provider": "groq"}
        ).json()
        assert body["fix"] is None

    def test_a_wrong_length_verdict_list_is_a_502(self, client, model):
        model.response = [{"ok": True}, {"ok": True}]
        response = client.post(
            "/api/generate/validate", json={"recipe": a_recipe(), "provider": "groq"}
        )
        assert response.status_code == 502


# ── Audit ────────────────────────────────────────────────────────────────────


class TestAudit:
    def test_an_audit_appends_to_history(self, client, model):
        created = create(client)
        model.response = [{"ok": True, "note": ""}]
        body = client.post("/api/recipes/{}/audit".format(created["id"]), json={}).json()
        assert len(body["audits"]) == 1
        assert body["audits"][0]["ok"] is True

    def test_history_accumulates_rather_than_replacing(self, client, model):
        """`recipe_audits` is a log. Migration 004 dropped the single-snapshot
        columns precisely so a recipe could be re-audited."""
        created = create(client)
        model.response = [{"ok": True, "note": ""}]
        client.post("/api/recipes/{}/audit".format(created["id"]), json={})
        body = client.post("/api/recipes/{}/audit".format(created["id"]), json={}).json()
        assert len(body["audits"]) == 2
        assert len({a["provider"] for a in body["audits"]}) == 2

    def test_each_click_checks_exactly_one_provider(self, client, model):
        created = create(client)
        model.response = [{"ok": True, "note": ""}]
        client.post("/api/recipes/{}/audit".format(created["id"]), json={})
        assert len(model.calls) == 1

    def test_a_specific_provider_can_be_forced(self, client, model):
        created = create(client)
        model.response = [{"ok": True, "note": ""}]
        client.post(
            "/api/recipes/{}/audit".format(created["id"]), json={"provider": "mistral"}
        )
        assert model.calls[0]["provider"] == "mistral"

    def test_exhausting_every_provider_is_a_400(self, client, model):
        """One audit per free provider, then one too many.

        The count comes from FREE_PROVIDERS: a hardcoded 4 stopped exhausting
        the pool the moment a fifth was added, and the test then asserted a 400
        against a route that could still legitimately answer.
        """
        from core.llm import FREE_PROVIDERS

        created = create(client)
        model.response = [{"ok": True, "note": ""}]
        for _ in range(len(FREE_PROVIDERS)):
            client.post("/api/recipes/{}/audit".format(created["id"]), json={})
        response = client.post("/api/recipes/{}/audit".format(created["id"]), json={})
        assert response.status_code == 400

    def test_a_flagged_audit_proposes_a_fix_but_never_applies_it(self, client, model):
        """The property that matters most here."""
        created = create(client)
        model.response = [
            {
                "ok": False,
                "note": "missing temp",
                "fix": {"ingredients": "NEW INGS", "instructions": "NEW STEPS"},
            }
        ]
        body = client.post("/api/recipes/{}/audit".format(created["id"]), json={}).json()
        assert body["pendingFix"]["ingredients"] == "NEW INGS"
        # ...and the stored recipe is untouched.
        assert body["ingredients"] == "2 lb chicken thighs\nsalt"
        stored = client.get("/api/recipes").json()[0]
        assert stored["ingredients"] == "2 lb chicken thighs\nsalt"

    def test_the_fix_is_not_written_into_the_audit_history(self, client, model):
        """That table is history; a fix is a one-shot proposal."""
        created = create(client)
        model.response = [
            {"ok": False, "note": "missing temp", "fix": {"ingredients": "a", "instructions": "b"}}
        ]
        body = client.post("/api/recipes/{}/audit".format(created["id"]), json={}).json()
        assert "fix" not in body["audits"][0]

    def test_auditing_an_idea_with_no_steps_is_a_400(self, client, model):
        created = create(client, ingredients="", instructions="")
        response = client.post("/api/recipes/{}/audit".format(created["id"]), json={})
        assert response.status_code == 400

    def test_auditing_a_missing_recipe_is_a_404(self, client, model):
        assert client.post("/api/recipes/nope/audit", json={}).status_code == 404

    def test_a_provider_failure_leaves_no_audit_row(self, client, model):
        created = create(client)
        model.error = core_llm.ProviderError("provider down")
        assert client.post("/api/recipes/{}/audit".format(created["id"]), json={}).status_code == 502
        assert client.get("/api/recipes").json()[0]["audits"] == []


# ── Improve ──────────────────────────────────────────────────────────────────


class TestImprove:
    def test_an_improvement_is_proposed_never_applied(self, client, model):
        created = create(client)
        model.response = [{"ingredients": "MORE GARLIC", "instructions": "1. Do it."}]
        body = client.post(
            "/api/recipes/{}/improve".format(created["id"]), json={"request": "more garlic"}
        ).json()
        assert body["pendingFix"]["ingredients"] == "MORE GARLIC"
        assert body["ingredients"] == "2 lb chicken thighs\nsalt"

    def test_the_raw_request_rides_back_for_the_swaps_note(self, client, model):
        """So "why did this go from 4/5 to 5/5" has an answer later."""
        created = create(client)
        model.response = [{"ingredients": "x", "instructions": "y"}]
        body = client.post(
            "/api/recipes/{}/improve".format(created["id"]), json={"request": "more garlic"}
        ).json()
        assert body["pendingFixRequest"] == "more garlic"
        assert "more garlic" in body["pendingFixNote"]

    def test_the_request_reaches_the_prompt(self, client, model):
        created = create(client)
        model.response = [{"ingredients": "x", "instructions": "y"}]
        client.post(
            "/api/recipes/{}/improve".format(created["id"]),
            json={"request": "longer marinade"},
        )
        assert 'The cook wants this change: "longer marinade"' in model.calls[0]["prompt"]

    def test_an_empty_request_is_a_400(self, client, model):
        created = create(client)
        assert (
            client.post(
                "/api/recipes/{}/improve".format(created["id"]), json={"request": "   "}
            ).status_code
            == 400
        )

    def test_a_malformed_response_is_a_502(self, client, model):
        created = create(client)
        model.response = [{"ingredients": "only one field"}]
        response = client.post(
            "/api/recipes/{}/improve".format(created["id"]), json={"request": "x"}
        )
        assert response.status_code == 502
        assert "shape mismatch" in json.dumps(response.json())

    def test_an_empty_response_is_a_502(self, client, model):
        created = create(client)
        model.response = []
        assert (
            client.post(
                "/api/recipes/{}/improve".format(created["id"]), json={"request": "x"}
            ).status_code
            == 502
        )

    def test_claude_is_opt_in(self, client, model):
        created = create(client)
        model.response = [{"ingredients": "x", "instructions": "y"}]
        client.post(
            "/api/recipes/{}/improve".format(created["id"]),
            json={"request": "x", "provider": "claude"},
        )
        assert model.calls[0]["provider"] == "claude"
        # A fix is a small directed rewrite: low effort (AI model review, Nov 19, item 3).
        assert model.calls[0]["effort"] == "low"

    def test_improving_a_missing_recipe_is_a_404(self, client, model):
        assert client.post("/api/recipes/nope/improve", json={"request": "x"}).status_code == 404


class TestAnswersInTheWrongShape:
    """Free models bend the shape asked for, each its own way (review Dec 24)."""

    GOOD = {"title": "Salad", "ingredients": "1 kale", "instructions": "1. Toss."}

    def _ideas(self, client, model, *items):
        model.response = list(items)
        return client.post("/api/generate/ideas", json={"onHand": ["kale"]})

    def test_lists_and_words_become_what_a_recipe_holds(self, client, model):
        item = self._ideas(client, model, {
            "title": "Rice bowl", "ingredients": ["1 cup rice", {"amount": "2", "item": "eggs"}],
            "instructions": ["Cook the rice.", "Fry the eggs."], "equipment": "Stovetop, Oven", "tools": ["pan", None],
            "prepTime": "10 minutes", "cookTime": "1 hr 20 min", "passiveTime": "1.5 hours", "servings": "4-6"}
        ).json()["items"][0]
        assert item["ingredients"] == "1 cup rice\n2 eggs"
        assert item["instructions"] == "1. Cook the rice.\n2. Fry the eggs."
        assert item["equipment"] == ["Stovetop", "Oven"] and item["tools"] == ["pan"]
        assert (item["prepTime"], item["cookTime"], item["passiveTime"], item["servings"]) == (10, 80, 90, 4)

    def test_one_that_is_not_a_recipe_is_dropped_and_none_left_is_an_error(self, client, model):
        body = self._ideas(client, model, "words", {"title": "No steps", "ingredients": "x"}, self.GOOD).json()
        assert body["items"] == [self.GOOD]
        assert self._ideas(client, model, {"title": "No steps"}).status_code == 502

    def _validate(self, client, model, verdict):
        model.response = [verdict]
        return client.post("/api/generate/validate", json={"recipe": self.GOOD, "provider": "groq"})

    def test_no_verdict_is_not_a_pass(self, client, model):
        for verdict in ({"note": "looks fine"}, {"ok": "maybe"}, {"ok": None}, "ok"):
            assert self._validate(client, model, verdict).status_code == 502
        body = self._validate(client, model, {"ok": "false", "note": "Raw chicken"}).json()
        assert body["ok"] is False and body["note"] == "Raw chicken"
        assert self._validate(client, model, {"ok": "true"}).json()["ok"] is True

    def test_an_improvement_knows_how_many_it_feeds(self):
        from kitchen import prompts

        assert "Servings: 4\n" in prompts.improvement_prompt({"title": "T", "servings": 4}, "make it for six")
        assert "Servings" not in prompts.improvement_prompt({"title": "T"}, "less salt")

    def test_the_whole_box_is_named_so_none_is_suggested_again(self):
        from kitchen import prompts

        titles = ["Recipe number {}".format(n) for n in range(100)]
        assert "Recipe number 99" in prompts.ideas_prompt({"existingTitles": titles})
        assert "Recipe number 99" in prompts.components_prompt({"existingTitles": titles})
        assert prompts._titles(titles * 5).endswith(tuple(titles)) and len(prompts._titles(titles * 5)) <= 4000
