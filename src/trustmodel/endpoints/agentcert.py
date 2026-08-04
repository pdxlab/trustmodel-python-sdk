"""AgentCert endpoint — ``client.agentcert.issue() / .verify() / .certify()``.

AgentCert is TrustModel's Certificate Authority for AI agents — it binds an
agent's identity + behavior + liveness into a cryptographically verifiable,
continuously-revalidated certificate.

* :meth:`issue`  — mint a cert from a completed evaluation run via the
  API-key-authed wrapper ``POST /sdk/v1/agentcert/issue/``.
* :meth:`verify` — public lookup of an agent's current validity + live score.
* :meth:`certify` — convenience: issue then immediately verify; this is the
  flow the ``trustmodel certify`` CLI drives.

The public verify endpoint has a mock mirror under ``/v0-mock/v1/verify/...``
(reachable by setting the client ``base_url`` to the ``/v0-mock`` prefix).

Contract: agentcert/docs/api-v0.md. Ticket: TRUS-1228 (EPIC TRUS-1219).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional, Tuple

from ..exceptions import APIError
from ..models.agentcert import AgentCertificate, AgentCertVerification
from ..models.reputation import AgentReputation

if TYPE_CHECKING:
    from ..client import TrustModelClient
    from ..gate import GateDecision, GatePolicy

# SDK / CLI clients issue via the API-key-authed wrapper under
# /sdk/v1/agentcert/ (same service layer as the session-authed
# /api/v1/agentcert/certs/, but accepts a TrustModel API key). The verify
# endpoint is public under /v1/.
_ISSUE_PATH = "/sdk/v1/agentcert/issue/"
_VERIFY_PATH = "/v1/verify/{agent}/"
_REPUTATION_PATH = "/v1/reputation/{agent}/"

# verify returns 404 (with a JSON body) when no cert exists for the agent —
# a legitimate "not found" answer, surfaced as a result, not an exception.
_NOT_FOUND_STATUS = 404


class AgentCertEndpoint:
    """Issue, verify, and certify AgentCerts. Mounted as ``client.agentcert``."""

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client

    def issue(
        self,
        *,
        ans_name: str,
        evaluation_run_id: int,
        subject_agent_id: Optional[str] = None,
        auditor_slug: Optional[str] = None,
        validity_days: Optional[int] = None,
    ) -> AgentCertificate:
        """Mint a new AgentCert from a completed evaluation run.

        Calls ``POST /sdk/v1/agentcert/issue/`` (the API-key-authed wrapper).
        The org is derived from the API key server-side.

        Args:
            ans_name: Agent Naming Service binding (e.g. ``helpbot.cisco.com``).
            evaluation_run_id: Source eval run id (must belong to the org).
            subject_agent_id: Optional agent identifier; derived from the eval
                when omitted.
            auditor_slug: Optional auditor to link the cert to.
            validity_days: Optional cert lifetime (1–825); backend default 90.

        Returns:
            The minted :class:`AgentCertificate`.

        Raises:
            ValueError: ``ans_name`` or ``evaluation_run_id`` missing.
            APIError: e.g. 400 issuance failed, 404 eval run not found/owned.
        """
        if not ans_name:
            raise ValueError("agentcert.issue(): `ans_name` is required")
        if evaluation_run_id is None:
            raise ValueError("agentcert.issue(): `evaluation_run_id` is required")

        data: dict = {"evaluation_run_id": evaluation_run_id, "ans_name": ans_name}
        if subject_agent_id:
            data["subject_agent_id"] = subject_agent_id
        if auditor_slug:
            data["auditor_slug"] = auditor_slug
        if validity_days is not None:
            data["validity_days"] = validity_days

        response = self._client.post(_ISSUE_PATH, data=data)
        return AgentCertificate(**response)

    def verify(self, agent: str) -> AgentCertVerification:
        """Verify an agent's cert (public; accepts an ans_name or agent id).

        Calls the public ``GET /v1/verify/<agent>/``. A **revoked** cert
        returns HTTP 200 with ``verified=False, status="revoked"``; a
        **missing** cert returns HTTP 404, which this method maps to a
        normal ``AgentCertVerification`` with ``found=False`` rather than
        raising — so "no cert" is a value check, not an exception path.

        Args:
            agent: Agent identifier to verify (ans_name or subject_agent_id).

        Returns:
            An :class:`AgentCertVerification`.

        Raises:
            ValueError: ``agent`` is empty.
            APIError: Non-404 errors (e.g. 429 rate limited).
        """
        if not agent:
            raise ValueError("agentcert.verify(): an agent identifier is required")

        try:
            response = self._client.get(_VERIFY_PATH.format(agent=agent))
        except APIError as exc:
            if exc.status_code == _NOT_FOUND_STATUS and isinstance(exc.response, dict):
                return AgentCertVerification(**exc.response)
            raise

        return AgentCertVerification(**response)

    def certify(
        self,
        *,
        ans_name: str,
        evaluation_run_id: int,
        subject_agent_id: Optional[str] = None,
        auditor_slug: Optional[str] = None,
        validity_days: Optional[int] = None,
    ) -> Tuple[AgentCertificate, AgentCertVerification]:
        """Issue a cert and immediately verify it.

        Convenience over :meth:`issue` + :meth:`verify` — mints the cert,
        then runs a verification pass so callers get a single "certify this
        agent and prove it's valid" operation. Verification is done by
        ``subject_agent_id`` when present, else ``ans_name``.

        Returns:
            A ``(certificate, verification)`` tuple.
        """
        cert = self.issue(
            ans_name=ans_name,
            evaluation_run_id=evaluation_run_id,
            subject_agent_id=subject_agent_id,
            auditor_slug=auditor_slug,
            validity_days=validity_days,
        )
        verification = self.verify(cert.subject_agent_id or cert.ans_name or ans_name)
        return cert, verification

    def reputation(self, agent: str) -> AgentReputation:
        """Look up an agent's reputation (public ``GET /v1/reputation/<agent>/``).

        Returns the TrustScore, cert status, and a recommended action
        (allow / challenge / block). Returns ``found=False`` for an unknown
        agent (the endpoint answers 200 with a "challenge" action) rather than
        raising.

        Args:
            agent: Agent identifier — its ANS name.

        Returns:
            An :class:`~trustmodel.models.reputation.AgentReputation`.
        """
        if not agent:
            raise ValueError("agentcert.reputation(): an agent identifier is required")
        response = self._client.get(_REPUTATION_PATH.format(agent=agent))
        return AgentReputation(**response)

    def gate(self, agent: str, *, policy: "GatePolicy" = None) -> "GateDecision":
        """Decide allow / challenge / block for a calling agent (TRUS-1582).

        The demand-side primitive an MCP server (or any relying party) calls
        before granting access: fetch the agent's reputation and apply
        ``policy`` (default: allow at TrustScore >= 70, block below 40, block a
        revoked cert). Reuse the same :class:`~trustmodel.gate.GatePolicy`
        across MCP and the web rail so trust decisions are consistent.

        Args:
            agent: Agent identifier — its ANS name.
            policy: A :class:`~trustmodel.gate.GatePolicy`; defaults applied when
                omitted.

        Returns:
            A :class:`~trustmodel.gate.GateDecision` (action + allowed + reason).
        """
        from ..gate import evaluate

        return evaluate(self.reputation(agent), policy)
