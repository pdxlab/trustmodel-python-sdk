"""
Agentic trace evaluation data models.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from trustmodel.compat import BaseModel, ConfigDict, Field


class AgenticPricing(BaseModel):
    """Pricing information for agentic trace evaluations."""

    credits_required: float = Field(..., description="Credits required per evaluation")
    amount: int = Field(..., description="Price amount in cents")
    display_amount: str = Field(..., description="Human-readable price (e.g., '$1000.00')")
    currency: str = Field(..., description="Currency code (e.g., 'USD')")
    product_name: str = Field(..., description="Product display name")


class AgenticEvaluation(BaseModel):
    """Response from creating an agentic trace evaluation."""

    evaluation_run_id: int = Field(..., description="ID of the created evaluation run")
    status: str = Field(..., description="Current evaluation status")
    message: str = Field(..., description="Human-readable status message")


class AgenticEvaluationListItem(BaseModel):
    """Summary of an agentic trace evaluation for list views."""

    evaluation_run_id: int = Field(..., description="Evaluation run ID")
    status: str = Field(..., description="Current evaluation status")
    overall_score: Optional[float] = Field(
        default=None, description="Overall evaluation score (0-100)"
    )
    completion_percentage: int = Field(
        default=0, ge=0, le=100, description="Completion percentage"
    )
    name: str = Field(..., description="Evaluation name")
    goal: str = Field(..., description="Agent goal that was evaluated")
    agent_framework: str = Field(..., description="Agent framework used")
    agent_model: Optional[str] = Field(default=None, description="Agent model used")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")

    model_config = ConfigDict(use_enum_values=True)


class AgenticEvaluationDetail(BaseModel):
    """Detailed agentic trace evaluation result with scores."""

    id: int = Field(..., description="Evaluation run ID")
    status: str = Field(..., description="Current evaluation status")
    overall_score: Optional[float] = Field(
        default=None, description="Overall evaluation score (0-100)"
    )
    completion_percentage: int = Field(
        default=0, ge=0, le=100, description="Completion percentage"
    )
    grade: Optional[str] = Field(default=None, description="Letter grade (A, B, C, etc.)")
    created_at: str = Field(..., description="ISO 8601 creation timestamp")
    updated_at: str = Field(..., description="ISO 8601 last update timestamp")
    evaluation_config: Dict[str, Any] = Field(
        default_factory=dict, description="Original evaluation configuration"
    )
    scores: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Per-category scores with findings",
    )
    summary: Dict[str, Any] = Field(
        default_factory=dict,
        description="Evaluation summary with overall score and grade",
    )
    cost_breakdown: Dict[str, Any] = Field(
        default_factory=dict,
        description="Credit cost breakdown",
    )

    model_config = ConfigDict(use_enum_values=True)
