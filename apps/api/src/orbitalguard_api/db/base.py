"""SQLAlchemy DeclarativeBase and cross-dialect PostgreSQL/SQLite column types."""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, BigInteger
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


JSONBVariant = JSON().with_variant(JSONB(), "postgresql")
BigIntArrayVariant = JSON().with_variant(ARRAY(BigInteger()), "postgresql")


def ensure_list_of_ints(value: Any) -> list[int]:
    if value is None:
        return []
    return [int(x) for x in value]
