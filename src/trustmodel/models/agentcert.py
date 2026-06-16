"""
AgentCert data models.

Request/response models for the AgentCert endpoints that bind an agent's
identity + behavior + liveness into a cryptographically verifiable, and
continuously-revalidated, certificate.

AgentCert is SKU 4 — the Certificate Authority + Assurance layer for AI
agents ("the padlock for the agentic web"). A cert is minted off an
evaluation / TrustScore and verified via ``/v1/verify/<agent>``, which
returns the signature check, revocation status, and the agent's current
(live) TrustScore.

TRUS-1248 (parent EPIC TRUS-1241)
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from trustmodel.compat import BaseModel, Field


class AgentCertificate(BaseModel):
    """A verifiable certificate issued for an AI agent.

    Returned by ``client.agentcert.issue()`` / ``.certify()``. Binds the
    agent identity (and, where present, its ANS name + owning org) to the
    TrustScore the cert was minted against, in a signed, verifiable form.
    """

    cert_id: str = Field(..., description="Certificate identifier (CA serial)")
    agent: str = Field(..., description="Agent identifier the cert is bound to (e.g. ANS name)")
    trust_score: Optional[float] = Field(
        default=None, description="TrustScore (0-100) the cert was minted against"
    )
    status: str = Field(..., description="Cert status (active, revoked, expired)")
    format: str = Field(
        default="w3c-vc",
        description="Credential format: 'w3c-vc' (W3C Verifiable Credential, primary) or 'x509'",
    )
    evaluation_id: Optional[str] = Field(
        default=None, description="Evaluation/free-scan id the cert was issued off"
    )
    org_id: Optional[str] = Field(default=None, description="Owning organization id")
    issued_at: Optional[str] = Field(default=None, description="ISO 8601 issuance timestamp")
    expires_at: Optional[str] = Field(default=None, description="ISO 8601 expiry timestamp")
    issuer: Optional[str] = Field(default=None, description="Issuing CA (root/intermediate)")
    credential: Optional[Dict[str, Any]] = Field(
        default=None,
        description="The signed credential document (W3C VC JSON or X.509 PEM/stub)",
    )
    transparency_log_url: Optional[str] = Field(
        default=None, description="Append-only transparency log entry URL"
    )


class AgentCertVerification(BaseModel):
    """Result of verifying an agent's certificate via ``/v1/verify/<agent>``.

    Continuous certification: verification checks the signature and
    revocation status **and** re-reads the agent's current TrustScore so a
    cert that has drifted below threshold (or been auto-revoked on
    telemetry drift) fails verification even if the signature is intact.
    """

    agent: str = Field(..., description="Agent identifier that was verified")
    verified: bool = Field(..., description="Whether the cert is currently valid")
    cert_id: Optional[str] = Field(default=None, description="Certificate identifier, if found")
    status: Optional[str] = Field(
        default=None, description="Cert status (active, revoked, expired)"
    )
    signature_valid: Optional[bool] = Field(
        default=None, description="Whether the cryptographic signature verifies"
    )
    revoked: Optional[bool] = Field(default=None, description="Whether the cert has been revoked")
    trust_score: Optional[float] = Field(
        default=None, description="The agent's current (live) TrustScore at verification time"
    )
    reasons: List[str] = Field(
        default_factory=list,
        description="Human-readable reasons when verification fails",
    )
    checked_at: Optional[str] = Field(
        default=None, description="ISO 8601 timestamp of the verification"
    )
