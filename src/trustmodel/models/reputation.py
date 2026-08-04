"""Agent reputation model (TRUS-1593 / gate TRUS-1582).

Mirrors the gateway reputation endpoint ``GET /v1/reputation/<agent>/`` — the
one trust signal a verifier reads to decide allow / challenge / block.
"""

from __future__ import annotations

from typing import Optional

from trustmodel.compat import BaseModel, Field


class AgentReputation(BaseModel):
    """Reputation for an agent: TrustScore + cert status + a recommended action."""

    found: bool = Field(..., description="Whether the agent is known to the Trust Index")
    ans_name: Optional[str] = Field(default=None, description="Resolved ANS name")
    ans_id: Optional[str] = Field(default=None, description="Registration handle, e.g. ANS-00000042")
    trust_score: Optional[float] = Field(default=None, description="0–100 TrustScore (None if unknown)")
    cert_tier: Optional[str] = Field(default=None, description="preliminary | attested | verified | monitored")
    validation_level: Optional[str] = Field(default=None, description="DV | OV | EV | IV")
    verified: Optional[bool] = Field(default=None, description="Has an active verified AgentCert")
    revoked: Optional[bool] = Field(default=None, description="Cert is revoked")
    recommended_action: Optional[str] = Field(
        default=None, description="allow | challenge | block (a default the caller may override)"
    )
    reason: Optional[str] = Field(default=None, description="Why that action, e.g. 'low_trust_score'")
