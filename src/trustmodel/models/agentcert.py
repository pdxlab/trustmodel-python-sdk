"""AgentCert data models.

Request/response models for the AgentCert Certificate Authority — the
"padlock for the agentic web". A cert is minted off a completed evaluation
run and verified via ``/v1/verify/<agent>/``, which returns the signature
check, revocation status, and the agent's current (live) TrustScore.

Field names mirror the deployed gateway serializers exactly
(``AgentCertSerializer`` + the verify view). See agentcert/docs/api-v0.md.

TRUS-1228 (parent EPIC TRUS-1219)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from trustmodel.compat import BaseModel, Field


class AgentCertificate(BaseModel):
    """A verifiable certificate issued for an AI agent.

    Returned by ``client.agentcert.issue()`` / ``.certify()``. Mirrors the
    gateway ``AgentCertSerializer``. The cryptographic envelope is carried in
    two separate fields: ``vc_jsonld`` (W3C Verifiable Credential, primary)
    and ``x509_pem`` (X.509, for legacy PKI consumers).
    """

    id: str = Field(..., description="Certificate UUID (primary key)")
    serial: Optional[str] = Field(default=None, description="Human-readable PKI serial")
    subject_agent_id: Optional[str] = Field(
        default=None, description="Caller-supplied agent identifier"
    )
    ans_name: Optional[str] = Field(default=None, description="Agent Naming Service binding")
    organization: Optional[str] = Field(
        default=None, description="Issuer's TrustModel org id (UUID)"
    )
    issuer_name: Optional[str] = Field(default=None, description="Name of the issuing CertIssuer")
    trust_score_snapshot: Optional[float] = Field(
        default=None,
        description="TrustScore at issuance — 0–100 (same scale as ReportEvaluationRun.overall_score)",
    )
    dimension_scores: Dict[str, float] = Field(
        default_factory=dict, description="Per-dimension TrustScore breakdown (0–100 each)"
    )
    status: Optional[str] = Field(default=None, description="active | revoked | expired")
    validation_level: Optional[str] = Field(
        default=None, description="DV (domain) | OV (org) | EV (extended); v0 mints DV"
    )
    issued_at: Optional[str] = Field(default=None, description="ISO 8601 issuance timestamp")
    expires_at: Optional[str] = Field(default=None, description="ISO 8601 expiry timestamp")
    revoked_at: Optional[str] = Field(default=None, description="ISO 8601 revocation timestamp")
    revocation_reason: Optional[str] = Field(
        default=None, description="manual | drift | expired | key_compromise | ..."
    )
    vc_jsonld: Optional[Dict[str, Any]] = Field(
        default=None, description="Full W3C Verifiable Credential payload + proof"
    )
    x509_pem: Optional[str] = Field(default=None, description="PEM-encoded X.509 certificate")


class AgentCertLiveness(BaseModel):
    """Liveness sub-object on a verification result."""

    is_live: Optional[bool] = None
    fresh: Optional[bool] = None
    last_seen_at: Optional[str] = None
    freshness_window_hours: Optional[int] = None


class AgentCertVerification(BaseModel):
    """Result of verifying an agent's cert via ``GET /v1/verify/<agent>/``.

    Public, continuous verification: checks the signature and revocation
    status **and** re-reads the agent's current TrustScore, so a cert whose
    live score has drifted (or which was auto-revoked) verifies as
    ``verified=False`` even with an intact signature.

    Note: a revoked cert returns HTTP 200 with ``verified=False,
    status="revoked"``; a missing cert returns ``found=False`` (the SDK maps
    the 404 to this shape rather than raising).
    """

    found: bool = Field(..., description="Whether a cert exists for the agent")
    verified: bool = Field(..., description="Whether the cert is currently valid")
    status: Optional[str] = Field(default=None, description="active | revoked | expired")
    validation_level: Optional[str] = Field(
        default=None, description="DV | OV | EV — surfaced for badge UIs"
    )
    signature_valid: Optional[bool] = Field(
        default=None, description="Whether the cryptographic signature verifies"
    )
    serial: Optional[str] = Field(default=None, description="PKI serial of the cert")
    agent: Optional[str] = Field(default=None, description="Agent identifier that was verified")
    ans_name: Optional[str] = Field(default=None, description="Resolved ANS name")
    subject_agent_id: Optional[str] = Field(default=None, description="Resolved subject agent id")
    trust_score: Optional[float] = Field(
        default=None, description="Current (live) TrustScore at verification time (0–100)"
    )
    trust_score_snapshot: Optional[float] = Field(
        default=None, description="TrustScore at issuance (0–100)"
    )
    dimension_scores: Dict[str, float] = Field(
        default_factory=dict, description="Per-dimension breakdown (0–100 each)"
    )
    issued_at: Optional[str] = Field(default=None, description="ISO 8601 issuance timestamp")
    expires_at: Optional[str] = Field(default=None, description="ISO 8601 expiry timestamp")
    revocation_reason: Optional[str] = Field(default=None, description="Reason when revoked")
    liveness: Optional[AgentCertLiveness] = Field(
        default=None, description="Liveness / freshness sub-object"
    )
    continuous: Optional[bool] = Field(
        default=None, description="Whether continuous revalidation is active"
    )
    reason: Optional[str] = Field(
        default=None, description="Failure reason when not found (e.g. 'no_certificate')"
    )
    # Offline verification (TRUS-1575) — populated by client-side chain checks.
    transparency_url: Optional[str] = Field(
        default=None, description="Transparency-log URL read from the cert (offline verify)"
    )
    chain_verified: Optional[bool] = Field(
        default=None, description="Offline: leaf chains to the TrustModel Agent Trust Root"
    )
    offline: Optional[bool] = Field(
        default=None, description="True when produced by offline SDK verification (no server call)"
    )
