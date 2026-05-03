from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """Base for request/response schemas — strict types, forbid extras, frozen."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=True,
        from_attributes=True,
        populate_by_name=True,
    )


class StrictMutableModel(BaseModel):
    """Same as `StrictModel` but mutable, for cases where mutation is needed."""

    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        frozen=False,
        from_attributes=True,
        populate_by_name=True,
    )


__all__ = ["StrictModel", "StrictMutableModel"]
