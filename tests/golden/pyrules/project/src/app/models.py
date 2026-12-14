from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import ClassVar, Optional

import pydantic as pd
from pydantic import BaseModel, Field, field_validator


class Base(BaseModel):
    id: str


class Payment(Base):
    """A payment."""

    amount: Decimal = Field(..., description="Minor units.")
    currency: str = "EUR"
    note: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    registry: ClassVar[dict] = {}

    @field_validator("currency")
    @classmethod
    def upper(cls, v: str) -> str:
        return v.upper()


class Refund(pd.BaseModel):
    payment_id: str
    reason: str = Field(default="unspecified", alias="why")


class Status(str, Enum):
    PENDING = "pending"
    DONE = "done"


class NotAModel:
    x: int = 1
