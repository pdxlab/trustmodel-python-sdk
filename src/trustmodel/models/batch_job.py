"""
Batch job-related data models for the TrustModel SDK.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ModelSpecification(BaseModel):
    """Specification for a model to evaluate in a batch job."""

    vendor_identifier: str = Field(
        ...,
        description="Vendor identifier (e.g., 'openai', 'anthropic')"
    )
    model_identifier: str = Field(
        ...,
        description="Model identifier (e.g., 'gpt-4', 'claude-3-opus')"
    )

    model_config = ConfigDict(use_enum_values=True)


class BatchJobType(str, Enum):
    """Type of batch job."""

    MODEL_EVALUATION = "model_evaluation"
    MODEL_SCORE_COMPARISON = "model_score_comparison"


class BatchJobStatus(str, Enum):
    """Status of a batch job."""

    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    PARTIALLY_COMPLETED = "partially_completed"
    FAILED = "failed"


class ModelRunStatus(str, Enum):
    """Status of an individual model run within a batch job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ModelRun(BaseModel):
    """Individual model run within a batch job."""

    id: Optional[UUID] = None
    model_id: Optional[str] = None
    model_name: str
    vendor_name: str
    status: ModelRunStatus
    overall_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    scores: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    error_code: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(use_enum_values=True)


class CrossModelSummary(BaseModel):
    """Summary comparing scores across all models in a batch."""

    top_model: Optional[dict[str, Any]] = None
    bottom_model: Optional[dict[str, Any]] = None
    average_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    score_range: Optional[dict[str, float]] = None
    all_scores_sorted: list[dict[str, Any]] = Field(default_factory=list)


class BatchJobCreate(BaseModel):
    """Request model for creating a batch job."""

    batch_type: BatchJobType = Field(
        default=BatchJobType.MODEL_EVALUATION,
        description="Type of batch job"
    )
    name: str = Field(
        ...,
        max_length=255,
        description="Human-readable name for the batch"
    )
    description: Optional[str] = Field(
        default=None,
        description="Optional description of the batch"
    )
    models: list[ModelSpecification] = Field(
        ...,
        min_length=1,
        description="List of models to evaluate with vendor and model identifiers"
    )
    evaluation_config: dict[str, Any] = Field(
        ...,
        description="Configuration for evaluations"
    )
    categories: Optional[list[str]] = Field(
        default=None,
        description="Assessment categories to evaluate"
    )
    test_set_id: Optional[str] = Field(
        default=None,
        description="Optional test set ID"
    )
    api_key: Optional[str] = Field(
        default=None,
        description="Optional custom API key for BYOK (Bring Your Own Key) connections"
    )

    model_config = ConfigDict(use_enum_values=True)


class BatchJob(BaseModel):
    """Batch job details and status."""

    id: UUID
    batch_type: BatchJobType
    name: str
    description: str
    status: BatchJobStatus
    total_models: int
    completed_models: int
    failed_models: int
    completion_percentage: int = Field(..., ge=0, le=100)
    per_model_results: Optional[dict[str, Any]] = Field(default=None)
    cross_model_summary: Optional[CrossModelSummary] = None
    model_runs: list[ModelRun] = Field(default_factory=list)
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(use_enum_values=True)


class BatchJobList(BaseModel):
    """Paginated list of batch jobs."""

    count: int
    results: list[BatchJob]
    next: bool
    previous: bool

    model_config = ConfigDict(use_enum_values=True)
