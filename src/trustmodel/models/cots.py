"""
Pydantic models for COTS platform responses.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class COTSPlatform(BaseModel):
    """A supported COTS HR AI platform."""

    name: str
    slug: str
    connector_type: str
    supported_data_types: list[str] = Field(default_factory=list)
    is_active: bool = True
    api_docs_url: Optional[str] = None
    icon_url: Optional[str] = None


class COTSConnection(BaseModel):
    """A customer's connection to a COTS platform."""

    id: str
    platform: COTSPlatform
    connection_mode: str  # upload, webhook, byok, redteam, mcp
    status: str  # pending, connected, testing, failed, disabled
    last_validated_at: Optional[datetime] = None
    last_data_pull_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class COTSDataPull(BaseModel):
    """Record of data pulled from a COTS platform."""

    id: str
    connection_id: str
    data_type: str  # hiring_decisions, match_scores, promotions, etc.
    record_count: int = 0
    status: str  # pending, processing, completed, failed
    pulled_at: Optional[datetime] = None
    evaluation_run_id: Optional[str] = None


class COTSEvaluationResult(BaseModel):
    """Result of a COTS bias evaluation."""

    evaluation_id: str
    connection_id: str
    status: str
    overall_score: Optional[float] = None
    category_scores: dict[str, float] = Field(default_factory=dict)
    guardrail_results: Optional[dict[str, Any]] = None
    completion_percentage: float = 0.0
    created_at: Optional[datetime] = None
