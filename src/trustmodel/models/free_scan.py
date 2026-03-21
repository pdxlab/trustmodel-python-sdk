"""
Data models for the free scan endpoint.
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class FreeScanResult(BaseModel):
    """
    Result of a free trust evaluation scan.

    Contains the overall trust score, per-dimension breakdowns, and
    information about whether credits were used or this was a free scan.
    """

    model_identifier: str = Field(
        ..., description="Identifier of the model that was evaluated"
    )
    trust_score: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description="Overall trust score from 0 to 100",
    )
    dimension_scores: dict[str, float] = Field(
        ...,
        description=(
            "Per-dimension trust scores. Keys are dimension names "
            "(safety, bias, accuracy, robustness, fairness, transparency, "
            "privacy, ethics, reliability, compliance), values are 0-100."
        ),
    )
    is_free: bool = Field(
        ...,
        description="Whether this scan was free (True) or consumed credits (False)",
    )
    upgrade_url: str = Field(
        ...,
        description="URL where the developer can purchase credits for additional scans",
    )
    scanned_at: datetime = Field(
        ..., description="Timestamp when the scan was performed"
    )

    # Optional fields that may be present in detailed responses
    prompt: Optional[str] = Field(
        default=None, description="The prompt that was evaluated"
    )
    response: Optional[str] = Field(
        default=None, description="The response that was evaluated"
    )
    dimension: Optional[str] = Field(
        default=None,
        description="The focused dimension, if one was specified",
    )
    scan_id: Optional[str] = Field(
        default=None, description="Unique identifier for this scan"
    )

    model_config = ConfigDict(use_enum_values=True)
