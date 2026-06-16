"""AgentCert endpoint — cert + assurance layer for AI agents.

AgentCert is TrustModel SKU 4: a Certificate Authority for AI agents that
binds identity + behavior + liveness into a cryptographically verifiable,
continuously-revalidated certificate.

This wrapper exposes two operations as ``client.agentcert.*``:

* :meth:`issue` — mint a cert for an agent off an evaluation id / TrustScore.
* :meth:`verify` — verify an agent's cert via ``/v1/verify/<agent>``
  (signature + revocation + live score).

:meth:`certify` is a convenience flow that issues a cert and immediately
verifies it, returning both.

Usage:
    from trustmodel import TrustModelClient

    client = TrustModelClient(api_key="tm-...")

    # Mint a cert off a completed evaluation:
    cert = client.agentcert.issue(
        agent="acme.support-bot.ans",
        evaluation_id="eval-123",
    )
    print(cert.cert_id, cert.status)

    # Verify an agent's cert (anyone can verify — signature + live score):
    result = client.agentcert.verify("acme.support-bot.ans")
    if result.verified:
        print("trusted:", result.trust_score)

TRUS-1248 (parent EPIC TRUS-1241)
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, Optional, Tuple

from ..models.agentcert import AgentCertificate, AgentCertVerification

if TYPE_CHECKING:
    from ..client import TrustModelClient

logger = logging.getLogger(__name__)

SDK_AGENTCERT_PREFIX = "/sdk/v1/agentcert"

# Default credential format. W3C Verifiable Credential is primary; "x509"
# is the X.509 stub format (see EPIC TRUS-1241 sub-ticket 3).
DEFAULT_CERT_FORMAT = "w3c-vc"


class AgentCertEndpoint:
    """AgentCert integration — thin wrapper around the AgentCert CA APIs.

    Issuance binds an agent's identity (and, where present, its ANS name +
    owning org) to the TrustScore the cert is minted against. Verification
    is continuous: it re-checks signature, revocation, and the agent's
    current live TrustScore.

    Mounted as: client.agentcert
    """

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client

    # ------------------------------------------------------------------ #
    # Issue
    # ------------------------------------------------------------------ #

    def issue(
        self,
        agent: str,
        evaluation_id: Optional[str] = None,
        trust_score: Optional[float] = None,
        org_id: Optional[str] = None,
        cert_format: str = DEFAULT_CERT_FORMAT,
        expires_in_days: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> AgentCertificate:
        """Mint a verifiable certificate for an agent.

        Provide either ``evaluation_id`` (mint off a completed evaluation /
        free-scan — the recommended path) or ``trust_score`` (mint off a
        score directly). At least one is required.

        Args:
            agent: Agent identifier the cert binds to (e.g. an ANS name).
            evaluation_id: Evaluation/free-scan id to mint the cert off.
            trust_score: TrustScore (0-100) to mint off, when no evaluation
                id is available.
            org_id: Owning organization id to bind into the cert.
            cert_format: Credential format — ``"w3c-vc"`` (default, W3C
                Verifiable Credential) or ``"x509"``.
            expires_in_days: Optional validity window; backend default if omitted.
            metadata: Free-form caller metadata stored on the cert.

        Returns:
            The issued :class:`AgentCertificate`.

        Raises:
            ValueError: If neither evaluation_id nor trust_score is provided.
            InsufficientCreditsError: If the account lacks sufficient credits.
            APIError: For other API errors.
        """
        if evaluation_id is None and trust_score is None:
            raise ValueError("Either evaluation_id or trust_score is required")

        data: Dict[str, Any] = {
            "agent": agent,
            "format": cert_format,
        }
        if evaluation_id is not None:
            data["evaluation_id"] = evaluation_id
        if trust_score is not None:
            data["trust_score"] = trust_score
        if org_id is not None:
            data["org_id"] = org_id
        if expires_in_days is not None:
            data["expires_in_days"] = expires_in_days
        if metadata is not None:
            data["metadata"] = metadata

        response = self._client.post(f"{SDK_AGENTCERT_PREFIX}/issue/", data=data)
        return AgentCertificate(**response)

    # ------------------------------------------------------------------ #
    # Verify
    # ------------------------------------------------------------------ #

    def verify(self, agent: str) -> AgentCertVerification:
        """Verify an agent's certificate.

        Calls ``/v1/verify/<agent>`` — the public verification endpoint —
        which checks the cryptographic signature, revocation status, and
        the agent's current (live) TrustScore. A cert whose signature is
        intact but whose live score has drifted below threshold (or which
        was auto-revoked on telemetry drift) verifies as ``verified=False``.

        Args:
            agent: Agent identifier to verify (e.g. an ANS name).

        Returns:
            An :class:`AgentCertVerification` with the verification verdict.

        Raises:
            APIError: For API errors.
        """
        response = self._client.get(f"/v1/verify/{agent}")
        return AgentCertVerification(**response)

    # ------------------------------------------------------------------ #
    # Certify (convenience)
    # ------------------------------------------------------------------ #

    def certify(
        self,
        agent: str,
        evaluation_id: Optional[str] = None,
        trust_score: Optional[float] = None,
        org_id: Optional[str] = None,
        cert_format: str = DEFAULT_CERT_FORMAT,
        expires_in_days: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Tuple[AgentCertificate, AgentCertVerification]:
        """Issue a cert for an agent and immediately verify it.

        Convenience flow over :meth:`issue` + :meth:`verify`. Mints the
        cert off the given evaluation / score, then runs a verification
        pass so callers get a single round-trip-ish "certify this agent and
        prove it's valid" operation. This is the flow the ``trustmodel
        certify`` CLI command drives.

        Args:
            agent: Agent identifier to certify.
            evaluation_id: Evaluation/free-scan id to mint the cert off.
            trust_score: TrustScore (0-100) to mint off, when no evaluation
                id is available.
            org_id: Owning organization id to bind into the cert.
            cert_format: Credential format (``"w3c-vc"`` default or ``"x509"``).
            expires_in_days: Optional validity window.
            metadata: Free-form caller metadata stored on the cert.

        Returns:
            A ``(certificate, verification)`` tuple.
        """
        cert = self.issue(
            agent=agent,
            evaluation_id=evaluation_id,
            trust_score=trust_score,
            org_id=org_id,
            cert_format=cert_format,
            expires_in_days=expires_in_days,
            metadata=metadata,
        )
        verification = self.verify(agent)
        return cert, verification
