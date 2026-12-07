"""An explicit null for a NOT NULL column is a 422, not a 500.

`model_dump(exclude_unset=True)` distinguishes "field absent" from "field set to
null" — which is right, and is why a PATCH body can leave things alone. What it
cannot know is that some of those columns are NOT NULL, so an explicit null
parsed, validated, was written onto the row, and failed at flush with
`IntegrityError`: a 500, and a client told "Internal Server Error" for a bad
field.

Found by fuzzing a freshly booted instance with hostile bodies —
`PATCH /api/dining/restaurants/1` with `{"name": null}`. The fuzz corpus happened
to contain a null only for `name`; asking each table which of its columns are
nullable found five more, across three endpoints.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import models, schemas
from app.updates import apply_update, reject_impossible_nulls


def _not_null_updatable(model, schema):
    columns = model.__table__.columns
    return sorted(
        name for name in schema.model_fields
        if name in columns and not columns[name].nullable and not columns[name].primary_key
    )


ENDPOINTS = [
    ("restaurants", models.Restaurant, schemas.RestaurantUpdate),
    ("planned nights", models.PlannedNight, schemas.PlannedNightUpdate),
    ("calendar blocks", models.CalendarBlock, schemas.CalendarBlockUpdate),
]


class TestTheFieldsThatCannotBeNull:
    def test_the_set_is_not_empty_for_any_of_the_three(self):
        """If this ever goes empty the helper is unnecessary — but it is not, and
        a reader should be able to see which fields are at stake."""
        found = {name: _not_null_updatable(m, s) for name, m, s in ENDPOINTS}
        assert found == {
            "restaurants": ["closed", "drop_minute", "link_verified", "name", "starred"],
            "planned nights": ["status", "surprise"],
            "calendar blocks": ["block_type"],
        }, found


class TestRejection:
    @pytest.mark.parametrize("label,model,schema", ENDPOINTS,
                             ids=[e[0] for e in ENDPOINTS])
    def test_every_not_null_field_is_refused_as_null(self, label, model, schema):
        row = model()
        for field in _not_null_updatable(model, schema):
            with pytest.raises(HTTPException) as caught:
                reject_impossible_nulls(row, {field: None})
            assert caught.value.status_code == 422, field
            assert field in caught.value.detail, field

    def test_the_message_says_what_to_do_instead(self):
        """"Internal Server Error" told the client nothing. This has to say which
        field and that omitting it is the way to leave a value alone."""
        with pytest.raises(HTTPException) as caught:
            reject_impossible_nulls(models.Restaurant(), {"name": None})
        detail = caught.value.detail
        assert "name" in detail
        assert "cannot be null" in detail
        assert "leave" in detail.lower()

    def test_several_bad_fields_are_reported_together(self):
        with pytest.raises(HTTPException) as caught:
            reject_impossible_nulls(
                models.Restaurant(), {"name": None, "starred": None, "tip": None})
        detail = caught.value.detail
        assert "name" in detail and "starred" in detail
        assert "tip" not in detail, "tip is nullable and must not be blamed"

    def test_a_nullable_column_may_be_set_to_null(self):
        """The point of allowing an explicit null at all: clearing a field."""
        row = models.Restaurant(name="Somewhere", tip="old tip")
        apply_update(row, {"tip": None})
        assert row.tip is None

    def test_an_absent_field_is_untouched(self):
        row = models.Restaurant(name="Somewhere", tip="keep me")
        apply_update(row, {})
        assert row.name == "Somewhere"
        assert row.tip == "keep me"

    def test_a_real_value_is_written(self):
        row = models.Restaurant(name="Somewhere")
        apply_update(row, {"name": "Elsewhere"})
        assert row.name == "Elsewhere"

    def test_a_field_that_is_not_a_column_is_passed_through(self):
        """A schema field with no column behind it must not be blamed for being
        null — the table is the authority, and it has nothing to say about one."""
        row = models.Restaurant(name="Somewhere")
        reject_impossible_nulls(row, {"not_a_column": None})

    def test_nothing_is_written_when_the_body_is_refused(self):
        """It raises before applying, so a rejected body leaves the row alone —
        otherwise a 422 would still have half-changed it."""
        row = models.Restaurant(name="Somewhere", tip="keep me")
        with pytest.raises(HTTPException):
            apply_update(row, {"tip": "changed", "name": None})
        assert row.tip == "keep me"


class TestThroughTheApi:
    def test_patching_a_restaurant_name_to_null_is_a_422(self, client):
        made = client.post("/api/restaurants", json={
            "name": "Null Test", "platform": "resy", "drop_type": "rolling",
            "days_out": 14, "drop_hour": 9,
        })
        assert made.status_code == 201, made.text
        rid = made.json()["id"]

        got = client.patch("/api/restaurants/{}".format(rid), json={"name": None})
        assert got.status_code == 422, got.text
        assert "name" in got.text

        # And the row is unharmed.
        after = client.get("/api/restaurants/{}".format(rid))
        assert after.status_code == 200
        assert after.json()["name"] == "Null Test"

    @pytest.mark.parametrize("field", ["name", "drop_minute", "link_verified", "starred", "closed"])
    def test_every_not_null_restaurant_field_is_a_422_through_the_api(self, client, field):
        made = client.post("/api/restaurants", json={
            "name": "Null Test {}".format(field), "platform": "resy",
            "drop_type": "rolling", "days_out": 14, "drop_hour": 9,
        })
        rid = made.json()["id"]
        got = client.patch("/api/restaurants/{}".format(rid), json={field: None})
        assert got.status_code == 422, (field, got.status_code, got.text[:160])

    def test_a_nullable_field_can_still_be_cleared_through_the_api(self, client):
        made = client.post("/api/restaurants", json={
            "name": "Clearable", "platform": "resy", "drop_type": "rolling",
            "days_out": 14, "drop_hour": 9, "tip": "something",
        })
        rid = made.json()["id"]
        got = client.patch("/api/restaurants/{}".format(rid), json={"tip": None})
        assert got.status_code == 200, got.text
        assert got.json()["tip"] is None
