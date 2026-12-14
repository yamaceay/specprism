from __future__ import annotations

import datetime
from decimal import Decimal
from typing import Annotated, Optional

from pydantic import UUID4, BaseModel, Field


class Method(BaseModel):
    kind: str
    last4: str | None = None


class Payment(BaseModel):
    id: UUID4
    amount: Decimal = Field(..., description="Minor units.")
    currency: str = "EUR"
    note: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    method: Annotated[Optional["Method"], Field(title="Method")] = None
    created_at: datetime.datetime = Field(default_factory=datetime.datetime.now, alias="created")
