"""
Credits-related data models.
"""

from pydantic import BaseModel, Field


class Credits(BaseModel):
    """API key credit information."""

    api_key_name: str = Field(..., description="Name of the API key")
    api_key_display: str = Field(..., description="Masked display version of the API key")
    credit_limit: int = Field(..., description="Total credit limit")
    credits_used: int = Field(..., description="Credits already used")
    credits_remaining: int = Field(..., description="Remaining credits")
    status: str = Field(..., description="API key status")
