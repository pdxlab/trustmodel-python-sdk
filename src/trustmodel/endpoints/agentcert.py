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

from typing import TYPE_CHECKING, Any, Optional, Tuple

from ..exceptions import (
    AgentCertInvalidRunTypeError,
    AgentCertRunNotCompletedError,
    APIError,
    EvaluationNotFoundError,
)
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

# TRUS-1643 — mint 400 error codes → typed exception class. Two body
# shapes exist in the wild:
#   1. Legacy handler-emitted: ``{"error": "...", "code": "issuance_failed"}``
#      (from ``AgentCertView`` catching ``IssuanceError``).
#   2. DRF ValidationError-emitted (TRUS-1643): field-level shape —
#      ``{"evaluation_run_id": ["..."], "code": ["invalid_run_type_for_agentcert"]}``.
# The gateway ``code`` is either a plain string or a single-element list;
# ``_extract_error_code`` normalises to a plain string so callers get a
# stable typed exception either way.
_MINT_ERROR_CODE_TO_EXC = {
    "invalid_run_type_for_agentcert": AgentCertInvalidRunTypeError,
    "run_not_completed_for_agentcert": AgentCertRunNotCompletedError,
    "evaluation_run_not_found": EvaluationNotFoundError,
}


def _extract_error_code(exc: APIError) -> Optional[str]:
    """Return the machine-parseable ``code`` from a mint 400 body, or None.

    Handles both the legacy flat ``code`` string and the DRF-serializer
    flattened ``code`` list. Falls back to ``exc.response`` when the
    client-level ``exc.error_code`` didn't preserve the list shape.

    Edge cases that intentionally return ``None`` (caller must fall
    through to raising the plain ``APIError``):
      * empty string ``""`` — degenerate legacy body
      * ``[""]`` — degenerate DRF body
      * ``[]`` / non-string first element — malformed body
    None of the ``_MINT_ERROR_CODE_TO_EXC`` keys are empty, so a ``""``
    lookup misses the routing table and falls through anyway.
    """
    # ``raw`` is typed ``Any`` because the two source shapes disagree:
    # ``APIError.error_code`` is declared ``Optional[str]`` (legacy handler
    # shape), but the DRF ValidationError body arrives with ``code`` as a
    # single-element list. Both survive here — the isinstance checks below
    # narrow at runtime.
    raw: Any = exc.error_code
    if raw is None and isinstance(exc.response, dict):
        raw = exc.response.get("code")
    if isinstance(raw, str) and raw:
        return raw
    if isinstance(raw, list) and raw and isinstance(raw[0], str):
        return raw[0]
    return None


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
        validation_level: Optional[str] = None,
    ) -> AgentCertificate:
        """Mint a new AgentCert from a completed evaluation run.

        Calls ``POST /sdk/v1/agentcert/issue/`` (the API-key-authed wrapper).
        The org is derived from the API key server-side.

        **Eligible run types (TRUS-1643):** the eval run must be an
        ``agent-evaluation-run`` or ``agentic-trace-run`` in ``completed``
        status. Standard model evals, leaderboard runs, data-scan runs, and
        RAG corpus runs are rejected with a stable 400 error code so callers
        can route the user back to picking a compatible run.

        **Validation tiers (TRUS-1673):** ``validation_level="DV"`` (default,
        free) or ``"OV"`` (paid — requires the org to have OV entitlement in
        the Marketplace plan AND the ``ans_name`` to be organization-validated
        (``assurance_tier=OV``) in the ANS registry). Callers who omit the
        kwarg get DV — byte-identical to pre-1673 behaviour. OV rejection
        surfaces as one of three stable error codes that map to typed
        exceptions (see ``Raises``).

        Args:
            ans_name: Agent Naming Service binding (e.g. ``helpbot.cisco.com``).
            evaluation_run_id: Source eval run id (must belong to the org).
            subject_agent_id: Optional agent identifier; derived from the eval
                when omitted.
            auditor_slug: Optional auditor to link the cert to.
            validity_days: Optional cert lifetime (1–825); backend picks a
                per-tier default when omitted (DV=90, OV=365).
            validation_level: Optional cert tier — ``"DV"`` (default) or
                ``"OV"``. Omit for DV. See TRUS-1673.

        Returns:
            The minted :class:`AgentCertificate`.

        Raises:
            ValueError: ``ans_name`` or ``evaluation_run_id`` missing.
            AgentCertInvalidRunTypeError: run's ``run_type`` isn't eligible
                (TRUS-1643 — see the note above). Subclass of :class:`APIError`.
            AgentCertRunNotCompletedError: run exists but hasn't reached
                ``status=completed`` yet. Subclass of :class:`APIError`.
            EvaluationNotFoundError: run id isn't visible in the caller's
                org (or doesn't exist). Subclass of :class:`APIError`.
            APIError: any other non-2xx. TRUS-1673 introduces three new stable
                codes for OV rejection surfaced on ``exc.error_code``:
                ``unentitled_for_ov`` (403 — org's plan doesn't include OV),
                ``validation_required`` (403 — ans_name isn't
                ``assurance_tier=OV``), ``assurance_lookup_failed`` (502 —
                ans-registry unreachable, retriable). Also
                ``cannot_downgrade_active_cert`` (400) when re-minting at DV
                over an existing active OV cert.
        """
        if not ans_name:
            raise ValueError("agentcert.issue(): `ans_name` is required")
        if evaluation_run_id is None:
            raise ValueError("agentcert.issue(): `evaluation_run_id` is required")

        # TRUS-1694 story 6 — fall back to the client-wide default agent_id.
        if subject_agent_id is None:
            subject_agent_id = self._client.agent_id

        data: dict = {"evaluation_run_id": evaluation_run_id, "ans_name": ans_name}
        if subject_agent_id:
            data["subject_agent_id"] = subject_agent_id
        if auditor_slug:
            data["auditor_slug"] = auditor_slug
        if validity_days is not None:
            data["validity_days"] = validity_days
        # TRUS-1673 — send ``validation_level`` on the wire only when the
        # caller opts in. Omitting matches pre-1673 wire body byte-for-byte,
        # so the BE default (DV) applies and existing callers see no change.
        if validation_level is not None:
            data["validation_level"] = validation_level

        try:
            response = self._client.post(_ISSUE_PATH, data=data)
        except APIError as exc:
            code = _extract_error_code(exc)
            # ``exc_class`` (was ``typed`` — shadowed the ``typing`` module
            # name and read poorly at a glance). None-safe: unknown / empty
            # codes miss the routing table and fall through to ``raise``.
            exc_class = _MINT_ERROR_CODE_TO_EXC.get(code or "")
            if exc_class is not None:
                raise exc_class(
                    exc.message,
                    status_code=exc.status_code,
                    response=exc.response,
                    error_code=code,
                ) from exc
            raise
        return AgentCertificate(**response)

    def verify(self, agent: Optional[str] = None) -> AgentCertVerification:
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
        # TRUS-1694 story 6 — fall back to the client-wide default agent_id.
        if not agent:
            agent = self._client.agent_id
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
