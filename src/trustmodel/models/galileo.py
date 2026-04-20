"""
Galileo integration data models.

Response models for the Galileo integration endpoints that communicate
with the TrustModel backend APIs at /sdk/v1/galileo/.

TRUS-644
"""

from __future__ import annotations

from typing import Optional

from trustmodel.compat import BaseModel, Field


class GalileoConnection(BaseModel):
    """A saved Galileo API key connection."""

    id: str = Field(..., description="Connection UUID")
    status: str = Field(..., description="Connection status (active, invalid, revoked)")
    console_url: str = Field(
        default="https://app.galileo.ai",
        description="Galileo console URL",
    )
    created_at: str = Field(..., description="ISO 8601 creation timestamp")


class GalileoProject(BaseModel):
    """A Galileo project."""

    id: str = Field(..., description="Project UUID")
    name: str = Field(..., description="Project name")


class GalileoKeyValidation(BaseModel):
    """Result of validating a Galileo API key."""

    valid: bool = Field(..., description="Whether the key is valid")
    project_count: Optional[int] = Field(
        default=None, description="Number of projects accessible with this key"
    )
    error: Optional[str] = Field(default=None, description="Error message if invalid")


class GalileoEvaluation(BaseModel):
    """Response from creating a Galileo evaluation."""

    evaluation_run_id: int = Field(..., description="ID of the created evaluation run")
    status: str = Field(..., description="Current status (processing, payment_pending)")
    message: str = Field(..., description="Human-readable status message")
    trace_pull_id: Optional[str] = Field(
        default=None, description="UUID of the trace pull operation"
    )
