"""
Model-related data models.
"""

from typing import Dict, List
from pydantic import BaseModel, Field


class APIKeySource(BaseModel):
    """Information about API key sources for model evaluation."""

    trust_model_key_available: bool = Field(..., description="Whether TrustModel platform key is available")
    byok_vendors: List[str] = Field(default_factory=list, description="Vendors where user has BYOK")
    total_byok_vendors: int = Field(..., description="Total number of BYOK vendors")


class Model(BaseModel):
    """AI model information."""

    name: str = Field(..., description="Human-readable model name")
    model_identifier: str = Field(..., description="Model identifier for API calls")
    vendor_identifier: str = Field(..., description="Vendor identifier")
    available_via_trust_model_key: bool = Field(
        ..., description="Whether model can be evaluated using TrustModel platform key"
    )
    available_via_byok: bool = Field(
        ..., description="Whether model can be evaluated using user's own API key"
    )