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


class ComplianceFrameworkResult(BaseModel):
    """Per-framework compliance roll-up for an agentic evaluation."""

    id: str = Field(..., description="ComplianceFramework ID (UUID string)")
    slug: str = Field(..., description="Framework slug (e.g., 'owasp-asi', 'nist-ai-rmf')")
    name: str = Field(..., description="Human-readable framework name")
    compliance_percentage: Optional[float] = Field(
        default=None, description="Percentage of controls passed (0-100)"
    )
    overall_status: Optional[str] = Field(
        default=None, description="Overall compliance status (e.g., 'pass', 'fail', 'pending')"
    )
    passed_controls: int = Field(default=0, description="Number of controls that passed")
    failed_controls: int = Field(default=0, description="Number of controls that failed")
    pending_review_controls: int = Field(
        default=0, description="Number of controls pending manual review"
    )
    not_evaluated_controls: int = Field(
        default=0, description="Number of controls not yet evaluated"
    )
    law_key: Optional[str] = Field(
        default=None,
        description="Canonical law key (e.g. 'FCRA'), or None when the framework has none (TRUS-2780)",
    )

    model_config = ConfigDict(use_enum_values=True)


class ComplianceScope(BaseModel):
    """What a compliance result was checked against (TRUS-2780)."""

    frameworks: List[str] = Field(
        default_factory=list,
        description="Canonical law keys (e.g. 'EU_AI_Act_2024'); empty means general regulatory patterns",
    )
    jurisdiction: Optional[str] = Field(
        default=None, description="Declared jurisdiction (e.g. 'EU'), or None when not declared"
    )
    party_role: Optional[str] = Field(
        default=None, description="Declared role (e.g. 'deployer'), or None when not declared"
    )
    assessed_by: str = Field(
        ..., description="Who assessed it; 'trustmodel' for TrustModel scoring"
    )
    as_of: str = Field(..., description="ISO 8601 date the result was assessed")
    assessment_status: Optional[str] = Field(
        default=None,
        description=(
            "'scored', or 'not_assessed' when no control could be measured; "
            "frameworks then lists the laws that were attempted. None from "
            "servers that don't send it"
        ),
    )


class AgenticEvaluationListItem(BaseModel):
    """Summary of an agentic trace evaluation for list views."""

    evaluation_run_id: int = Field(..., description="Evaluation run ID")
    status: str = Field(..., description="Current evaluation status")
    overall_score: Optional[float] = Field(
        default=None, description="Overall evaluation score (0-100)"
    )
    completion_percentage: int = Field(default=0, ge=0, le=100, description="Completion percentage")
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
    completion_percentage: int = Field(default=0, ge=0, le=100, description="Completion percentage")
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
    compliance_frameworks: List[ComplianceFrameworkResult] = Field(
        default_factory=list,
        description="Per-framework compliance roll-ups (empty when no frameworks selected)",
    )
    compliance_scope: Optional[ComplianceScope] = Field(
        default=None,
        description="What the compliance result was checked against; None only when the run has no compliance result. When nothing could be measured it is still present, with assessment_status 'not_assessed' (TRUS-2780)",
    )
    compliance_report_url: Optional[str] = Field(
        default=None,
        description="Signed URL to the generated compliance report, if available",
    )

    model_config = ConfigDict(use_enum_values=True)
