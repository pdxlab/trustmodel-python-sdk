"""Pydantic models for compliance frameworks."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field


class Framework(BaseModel):
    """A compliance framework that can be selected for evaluation."""

    id: str
    name: str
    subtitle: Optional[str] = ""
    slug: str
    description: Optional[str] = ""
    credits: Decimal = Field(default=Decimal("0"))
    framework_type: Optional[str] = Field(
        default=None,
        description="Domain classification (fair_lending, hr_bias, healthcare, general_ai)",
    )

    class Config:
        # allow extra fields from API to not fail
        extra = "allow"
