"""Applying a PATCH body to an ORM row.

`model_dump(exclude_unset=True)` gets the hard half right: a field the client did
not send is absent from the dict, so "leave this alone" and "set this to null" stay
distinguishable. What it cannot know is that some of those columns are NOT NULL —
so an explicit `null` for one of them parses, validates, is written onto the row,
and fails at flush with `IntegrityError`. A **500 for a request that should have
been a 422**, and the client is told "Internal Server Error" for what is simply a
bad field.

Found by fuzzing a freshly booted instance with hostile bodies:
`PATCH /api/dining/restaurants/1` with `{"name": null}`. `name` was not the only
one, and that is the reason this is a helper rather than a line in one router —
`drop_minute`, `link_verified` and `starred` on the same endpoint, `status` on
planned nights, `block_type` on calendar blocks. Six fields across three
endpoints, and the fuzz corpus happened to contain a null only for `name`.

Asking the table which columns are nullable is the whole fix, and it keeps being
right when a column is added or made nullable later — which a hand-written list of
field names would not.
"""

from typing import Any, Dict

from fastapi import HTTPException


def reject_impossible_nulls(row: Any, changes: Dict[str, Any]) -> None:
    """422 if the body sets a NOT NULL column to null. Say which, and what to do.

    Separate from applying, so a caller that needs to transform a value first
    (restaurants rewrites `open_days` into its column form) can still check the
    body before touching the row.
    """
    columns = type(row).__table__.columns
    nulled = sorted(
        key for key, value in changes.items()
        if value is None and key in columns and not columns[key].nullable
    )
    if nulled:
        raise HTTPException(
            status_code=422,
            detail=(
                "{} cannot be null. Leave a field out of the body to keep its "
                "current value.".format(", ".join(nulled))
            ),
        )


def apply_update(row: Any, changes: Dict[str, Any]) -> None:
    """Check the body, then write it onto the row."""
    reject_impossible_nulls(row, changes)
    for key, value in changes.items():
        setattr(row, key, value)
