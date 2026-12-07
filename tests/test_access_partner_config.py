"""A partner address without Cloudflare Access configured is refused at start-up (second review, R2-5).

With CF_ACCESS_PARTNER_EMAILS set but no team domain, audience or owner emails, `enforced` is false:
the gate is off and every request, hers included, is the owner's."""

from __future__ import annotations

import pytest

from core import access


def _config(**more):
    base = dict(team_domain="team", audience="aud", allowed_emails=("owner@example.com",))
    base.update(more)
    return access.AccessConfig(**base)


def test_a_partner_with_access_configured_is_fine(monkeypatch):
    monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "aaaa=me,bbbb=partner")
    _config(partner_emails=("her@example.com",)).validate()


def test_a_partner_without_her_notion_id_refuses_to_start(monkeypatch):
    monkeypatch.setenv("ATTRIBUTION_NOTION_USERS", "aaaa=me")
    with pytest.raises(access.AccessError) as why:
        _config(partner_emails=("her@example.com",)).validate()
    assert "ATTRIBUTION_NOTION_USERS" in str(why.value)


@pytest.mark.parametrize("missing", [{"team_domain": ""}, {"audience": ""}, {"allowed_emails": ()}])
def test_a_partner_address_without_access_configured_refuses_to_start(missing):
    with pytest.raises(access.AccessError) as why:
        _config(partner_emails=("her@example.com",), **missing).validate()
    assert "not configured" in str(why.value)


def test_no_partner_and_no_access_is_still_the_laptop_default():
    access.AccessConfig().validate()          # the owner's own machine: nothing configured, nothing set
