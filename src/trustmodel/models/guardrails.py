"""
Pydantic models for Guardrails responses.
"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class GuardrailRule(BaseModel):
    """A single guardrail rule within a template or set."""

    id: str
    name: str
    description: str = ""
    check_type: str = ""  # threshold, boolean, statistical, pattern
    threshold: Optional[float] = None
    severity: str = "medium"  # low, medium, high, critical
    framework: Optional[str] = None  # iso_42001, eu_ai_act_hr, etc.


class GuardrailTemplate(BaseModel):
    """An industry-standard guardrail template."""

    name: str
    slug: str
    framework: str
    description: str = ""
    version: str = "1.0"
    rules: list[GuardrailRule] = Field(default_factory=list)
    is_active: bool = True


class GuardrailSet(BaseModel):
    """A customer's guardrail set (from template, custom, or both)."""

    id: str
    name: str
    source: str  # template, custom, both
    template_slug: Optional[str] = None
    version: int = 1
    is_active: bool = True
    rules: list[GuardrailRule] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class GuardrailRuleResult(BaseModel):
    """Result of evaluating a single guardrail rule."""

    rule_id: str
    rule_name: str
    status: str  # pass, fail, warning, pending
    score: Optional[float] = None
    evidence: Optional[dict[str, Any]] = None
    remediation: Optional[str] = None


class GuardrailEvaluationResult(BaseModel):
    """Result of evaluating data against a guardrail set."""

    overall_status: str  # pass, fail, warning
    results: list[GuardrailRuleResult] = Field(default_factory=list)
    pass_count: int = 0
    fail_count: int = 0
    warning_count: int = 0


class GapAnalysis(BaseModel):
    """Result of comparing guardrails against an industry template."""

    template_slug: str
    template_name: str = ""
    coverage_percentage: float = 0.0
    total_template_rules: int = 0
    covered_rules: int = 0
    gaps: list[GuardrailRule] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
