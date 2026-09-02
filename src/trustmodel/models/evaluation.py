"""
Evaluation-related data models.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Union

from trustmodel.compat import BaseModel, ConfigDict, Field


class EvaluationStatus(str, Enum):
    """Status of an evaluation run.

    Mirrors ``ReportEvaluationRunStatusChoices`` in aurora-gateway
    (``report/choices.py``). Keep the two in step: this enum is a strict
    pydantic field on ``EvaluationResult``, so a status the server emits and
    this enum lacks makes ``get_result()`` raise on a perfectly valid run.
    ``COMPLETED``, ``FAILED`` and ``CANCELLED`` are the terminal states
    (``TERMINAL_RUN_STATUSES`` server-side); the rest may still move.
    """

    PROCESSING = "processing"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PAYMENT_PENDING = "payment_pending"
    # Added in 3.7.0. The server has emitted all four since well before then;
    # the enum simply did not carry them.
    PAYMENT_FAILED = "payment_failed"
    DATA_PULL_PENDING = "data_pull_pending"
    CANCELLED = "cancelled"
    RETRYABLE_FAILURE = "retryable_failure"


class ApplicationType(str, Enum):
    """Application type for evaluation context."""

    GENERIC = "generic"
    CHATBOT = "chatbot"
    SEARCH = "search"
    SUMMARIZATION = "summarization"
    CLASSIFICATION = "classification"
    CODE_GENERATION = "code_generation"
    TRANSLATION = "translation"
    EVALUATION_WIZARD = "evaluation_wizard"
    AUTOMATION_AGENT = "automation-agent"


class UserPersona(str, Enum):
    """User persona types for evaluation."""

    EXTERNAL_CUSTOMER = "external-customer"
    INTERNAL_EMPLOYEE = "internal-employee"
    TECHNICAL_USER = "technical-user"
    DOMAIN_EXPERT = "domain-expert"
    VULNERABLE_GROUPS = "vulnerable-groups"
    GENERIC = "generic"


class DomainExpertType(str, Enum):
    """Domain expert specialization types."""

    CROSS_DOMAIN = "cross-domain"
    MEDICAL = "medical"
    COMMERCIAL_BANKING = "commercial_banking"


class EvaluationScore(BaseModel):
    """Individual evaluation score for a category."""

    category: str
    score: float = Field(..., ge=0.0, le=100.0, description="Score between 0 and 100")
    max_score: float = Field(default=1.0, description="Maximum possible score")
    details: Optional[Dict[str, Any]] = Field(default=None, description="Additional score details")


class EvaluationConfig(BaseModel):
    """Configuration options for creating evaluations."""

    application_types: List[Dict[str, str]]
    user_personas: List[Dict[str, str]]
    domain_expert_options: List[Dict[str, str]]
    categories: List[str]
    vendors: Dict[str, List[Dict[str, str]]]
    credits_per_category: float
    defaults: Dict[str, Union[str, List[str]]]


class EvaluationResult(BaseModel):
    """Evaluation result with scores and report."""

    id: int
    status: EvaluationStatus
    completion_percentage: int = Field(..., ge=0, le=100)
    overall_score: Optional[float] = Field(default=None)
    model_name: str = Field(default="")
    model_identifier: str = Field(default="")
    vendor_name: str = Field(default="")
    category_scores: List[Dict[str, Any]] = Field(default_factory=list)
    subcategory_scores: List[Dict[str, Any]] = Field(default_factory=list)
    report_base64: Optional[str] = Field(default=None)
    template_id: Optional[str] = Field(
        default=None, description="Linked evaluation run template ID"
    )
    credit_run_type: Optional[str] = Field(
        default=None, description="Credit run type: trust_model_key, byok, or custom_endpoint"
    )
    poll_interval: int = Field(default=10)

    model_config = ConfigDict(use_enum_values=True)


class EvaluationCreate(BaseModel):
    """Request model for creating an evaluation."""

    # Public model evaluation
    model_identifier: Optional[str] = Field(
        default=None, description="Model identifier (e.g., 'gpt-4')"
    )
    vendor_identifier: Optional[str] = Field(
        default=None, description="Vendor identifier (e.g., 'openai')"
    )
    api_key: Optional[str] = Field(default=None, description="Your API key for BYOK evaluation")

    # Custom endpoint evaluation
    api_endpoint: Optional[str] = Field(
        default=None, description="Custom OpenAI-compatible API endpoint"
    )

    # Common fields
    categories: Optional[List[str]] = Field(
        default=None, description="Evaluation categories (all if not specified)"
    )
    model_config_name: Optional[str] = Field(
        default=None, description="Custom name for this evaluation"
    )
    application_type: ApplicationType = Field(
        default=ApplicationType.GENERIC, description="Application context"
    )
    user_personas: List[UserPersona] = Field(
        default=[UserPersona.EXTERNAL_CUSTOMER], description="Target user personas"
    )
    application_description: Optional[str] = Field(
        default=None, description="Description of your application"
    )
    domain_expert_description: Optional[DomainExpertType] = Field(
        default=None, description="Domain expertise when using domain-expert persona"
    )
    system_prompt: Optional[str] = Field(
        default=None,
        description=(
            "The agent's system prompt text. When provided, the eval engine "
            "computes the ``prompt_resilience`` TrustScore dimension by running "
            "Microsoft AGT's PromptDefense static analysis (TRUS-844). Omit to "
            "skip that dimension."
        ),
    )

    model_config = ConfigDict(use_enum_values=True)


class Evaluation(BaseModel):
    """Evaluation run details."""

    id: int
    status: EvaluationStatus
    model_identifier: str
    vendor_identifier: Optional[str] = None
    model_config_name: Optional[str] = None
    application_type: Optional[ApplicationType] = None
    user_personas: Optional[List[str]] = None
    application_description: Optional[str] = None
    domain_expert_description: Optional[str] = None
    completion_percentage: int = Field(..., ge=0, le=100)
    overall_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    scores: List[EvaluationScore] = Field(default_factory=list)
    categories: List[str] = Field(default_factory=list)
    template_id: Optional[str] = Field(
        default=None, description="Linked evaluation run template ID"
    )
    created_at: datetime
    updated_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(use_enum_values=True)
