"""
Pydantic models for Galileo integration responses.
TRUS-629
"""

from typing import Any, Optional

from pydantic import BaseModel, Field


class GalileoConnectionResponse(BaseModel):
    id: str
    name: str
    project_name: str
    log_stream: str = ""
    console_url: str = "https://api.galileo.ai"
    status: str
    last_validated_at: Optional[str] = None
    last_sync_at: Optional[str] = None
    auto_sync_enabled: bool = False
    trace_pull_count: int = 0
    created_at: str
    updated_at: str


class GalileoValidationResponse(BaseModel):
    status: str  # "connected" or "failed"
    project_info: Optional[dict[str, Any]] = None
    error: Optional[str] = None


class GalileoPullResponse(BaseModel):
    status: str  # "completed"
    record_count: int = 0
    llm_interactions: int = 0
    retrieval_contexts: int = 0
    tool_calls: int = 0
    models_used: list[str] = Field(default_factory=list)
    evaluation_status: Optional[str] = None
    dimensions: Optional[list[str]] = None


class DimensionScore(BaseModel):
    score: Optional[float] = None
    status: str  # "completed", "skipped", "error"
    details: Optional[dict[str, Any]] = None
    subcategory_scores: Optional[dict[str, float]] = None
    reason: Optional[str] = None
    error: Optional[str] = None


class GalileoEvaluationResponse(BaseModel):
    trust_score: Optional[float] = None
    dimension_scores: dict[str, DimensionScore] = Field(default_factory=dict)
    dimensions_evaluated: int = 0
    dimensions_skipped: int = 0
    dimensions_failed: int = 0
    source: str = "galileo"
    source_project: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class GalileoTracePullRecord(BaseModel):
    id: str
    data_type: str
    start_time: str
    end_time: str
    record_count: int = 0
    status: str
    error_message: str = ""
    pulled_at: str


class GalileoTraceCacheRecord(BaseModel):
    id: str
    total_llm_interactions: int = 0
    total_retrieval_contexts: int = 0
    total_tool_calls: int = 0
    models_used: list[str] = Field(default_factory=list)
    created_at: str
    expires_at: str
