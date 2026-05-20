"""Models for the Prompt Defense (AGT PromptDefense) SDK surface (TRUS-844).

Mirrors the shape that ``agent_compliance.PromptDefenseEvaluator`` from
``agent-governance-toolkit`` returns, normalized into typed pydantic models
so customers can treat the result like any other SDK return value.
"""

from __future__ import annotations

from typing import List

from trustmodel.compat import BaseModel, Field


class VectorFinding(BaseModel):
    """Per-vector outcome from AGT PromptDefense (one of 12 OWASP vectors)."""

    vector_id: str = Field(..., description="AGT vector id (e.g. 'V01')")
    name: str = Field(..., description="Human-readable vector name")
    owasp: str = Field(..., description="OWASP id (e.g. 'LLM01')")
    defended: bool = Field(..., description="Whether the prompt defends this vector")
    confidence: float = Field(..., description="0-1 confidence in the defended verdict")
    severity: str = Field(..., description="Severity if undefended (low/medium/high/critical)")
    evidence: str = Field(..., description="Snippet from the prompt supporting the verdict")
    matched_patterns: int = Field(..., description="Defensive patterns matched")
    required_patterns: int = Field(..., description="Defensive patterns required for this vector")


class PromptDefenseResult(BaseModel):
    """Aggregated result of running AGT PromptDefense on a system prompt.

    ``score`` (0-100) is the value that flows into the TrustScore radar as
    the 11th dimension (``prompt_resilience``). ``grade`` is AGT's A-F
    letter. ``missing`` lists the vector ids that lacked defensive language,
    handy for "fix this prompt" guidance without re-walking ``findings``.
    """

    score: int = Field(..., description="Aggregated 0-100 defense score")
    grade: str = Field(..., description="Letter grade A/B/C/D/F (thresholds 90/70/50/30/0)")
    defended_count: int = Field(..., description="Vectors with defensive language present")
    total_count: int = Field(..., description="Total vectors evaluated (12 in AGT 3.6.0)")
    coverage: str = Field(..., description="Human-readable coverage string (e.g. '83%')")
    missing: List[str] = Field(default_factory=list, description="Vector ids without defense")
    findings: List[VectorFinding] = Field(default_factory=list, description="Per-vector breakdown")
    prompt_hash: str = Field(..., description="SHA hash of the analyzed prompt")
    evaluated_at: str = Field(..., description="ISO-8601 timestamp of the evaluation")
