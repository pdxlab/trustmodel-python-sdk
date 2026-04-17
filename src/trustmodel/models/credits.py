"""
Credits-related data models.
"""

from __future__ import annotations

from typing import Union

from trustmodel.compat import BaseModel, Field, field_validator


class Credits(BaseModel):
    """API key credit information."""

    api_key_name: str = Field(..., description="Name of the API key")
    api_key_display: str = Field(..., description="Masked display version of the API key")
    credit_limit: int = Field(..., description="Total credit limit")
    credits_used: int = Field(..., description="Credits already used")
    credits_remaining: int = Field(..., description="Remaining credits (per-key cap)")
    status: str = Field(..., description="API key status")
    addon_credits_remaining: float = Field(default=0, description="Addon credits remaining")
    total_credits_available: float = Field(
        default=0, description="Total credits available (plan + addon)"
    )
    is_developer_plan: bool = Field(default=False, description="Whether user is on developer plan")

    @field_validator("credit_limit", "credits_used", "credits_remaining", mode="before")
    @classmethod
    def validate_credits(cls, v: Union[int, str, None]) -> int:
        """Convert credit values to integers, handling various input types."""
        if v is None:
            return 0
        if isinstance(v, str):
            try:
                return int(v)
            except ValueError:
                return 0
        return int(v)

    @field_validator("addon_credits_remaining", "total_credits_available", mode="before")
    @classmethod
    def validate_float_credits(cls, v: Union[float, int, str, None]) -> float:
        """Convert credit values to floats, handling various input types."""
        if v is None:
            return 0.0
        if isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                return 0.0
        return float(v)
