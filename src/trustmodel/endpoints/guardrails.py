"""Runtime guardrails — ``client.guardrails.decide()``.

The canonical customer integration path:

    decision = client.guardrails.decide(
        tool="email.send",
        args={"to": "user@example.com", "body": "..."},
        subject="user-123",
        agent_id="my-agent",
    )

Routes to Edge first (``POST {edge_url}/v1/decide``) and falls back to
Aurora (``POST {base_url}/api/v1/guardrails/check``) on transport
failure. The customer never sees the routing — :class:`Decision` is the
same shape from either source.

See :mod:`trustmodel.endpoints._runtime_transport` for the auth
abstraction.
"""

from __future__ import annotations

import logging
import warnings
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional

from ..exceptions import EdgeUnreachableError, ValidationError
from ..models.guardrails import Decision
from ..utils.validation import validate_slug
from ._runtime_transport import (
    AuroraTransport,
    EdgeTransport,
    RuntimeTransport,
    TransportError,
)

if TYPE_CHECKING:
    from ..client import TrustModelClient

logger = logging.getLogger(__name__)

# Edge is in-cluster — short timeout. Aurora can be cross-region — keep
# the client's default timeout (60s) on that path.
_EDGE_TIMEOUT_SECONDS = 5.0

_VALID_FAIL_MODES = ("closed", "open")

# TRUS-1556 P2 breaking-change sentinel. The old ``policy_name="default"``
# default silently routes uncovered actions through whatever the org's
# ``default`` row happens to say — historically allow-all. 3.2.2 warns
# when the caller relies on the default; 3.3 will remove it entirely
# (see docs/migrating-to-3.3.md). Sentinel object rather than the
# string ``"default"`` so we can distinguish "explicitly passed
# 'default'" from "omitted and defaulted".
_POLICY_NAME_UNSET = object()

_DEPRECATION_MSG = (
    "guardrails.decide(): omitting policy_name is deprecated and "
    "will be a hard error in trustmodel 3.3. Pass an explicit "
    'policy_name="..." (or "default" if you really want the '
    "org's default policy). See docs/migrating-to-3.3.md."
)


class GuardrailsEndpoint:
    """Runtime decide-API wrapper.

    Instantiated as ``client.guardrails`` by :class:`TrustModelClient`.
    Single public method: :meth:`decide`.
    """

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client

    def bound_policy(self, *, slug: str) -> Dict[str, Any]:
        """Fetch the policy that would apply to a governed agent's calls.

        Backed by ``GET /api/v1/guardrails/agents/{slug}/policy/`` on
        aurora (TRUS-1556 S1). Returns the agent envelope + the primary
        policy body + a summary of all active policies in the org so
        callers can build a picker UI without a second request.

        Args:
            slug: The agent's slug within the caller's organization.

        Returns:
            Dict shaped as::

                {
                    "agent": {"slug": ..., "name": ..., "is_active": true},
                    "policy": {
                        "policy_name": "...",
                        "policy_yaml": "...",
                        "is_active": true,
                        "published_at": "...",
                        "updated_at": "...",
                        "rule_count": 37,
                        "default_action": "deny" | None,
                    },
                    "available_policies": [{...}, ...],
                }

        Raises:
            ValidationError before any request when ``slug`` is not a
            non-empty string of ASCII letters, digits, ``-`` and ``_``
            (TRUS-2342) — the same set the server route accepts.
            APIError with ``status_code=404`` when the agent or the org's
            policy set is missing. Distinguish by inspecting the
            response body's ``error`` key (``"agent_not_found"`` vs
            ``"no_policy_loaded"``).

        Backend flag: this endpoint is 404 when
        ``AGP_ENABLE_POLICY_READBACK=False`` on aurora. That's a rollout
        signal, not a bug — treat 404 with an empty body as "not
        rolled out to this env yet".
        """
        path = f"/api/v1/guardrails/agents/{validate_slug(slug)}/policy/"
        response = self._client.get(path)
        # ``client.get`` returns the parsed body directly (post-P4b, may be
        # a list — but this endpoint always returns a dict, so we cast to
        # dict defensively rather than assuming shape).
        if not isinstance(response, dict):
            raise ValidationError(
                f"aurora returned unexpected shape for {path!r}: {type(response).__name__}"
            )
        return response

    def _edge_transport(self) -> Optional[RuntimeTransport]:
        """Lazy edge transport.

        Returns None when the client has no edge_url configured — that
        signals "Aurora-only mode" and decide() skips the edge attempt
        entirely.

        TRUS-1270: passes the client's OAuth provider through so Edge's
        ``POST /v1/decide`` receives a Bearer token. Pre-TRUS-1270 Edge
        deployments accept the same request with no Authorization header,
        so this is backward-compatible.
        """
        edge_url = self._client.edge_url
        if not edge_url:
            return None
        return EdgeTransport(
            edge_url,
            session=self._client._session,
            auth_provider=getattr(self._client, "_auth", None),
        )

    def _aurora_transport(self) -> Optional[RuntimeTransport]:
        """Lazy aurora transport. None when no api_key AND no OAuth auth
        is configured. OAuth-authed clients (auth=OAuthClientCredentials)
        have ``_api_key=None`` but still want the Aurora fallback path —
        TRUS-840 Blockers A + B fix.

        When OAuth auth is configured, the provider is handed to
        ``AuroraTransport`` so each request gets a fresh bearer header
        without touching the static session-default header (which the
        api_key path uses).
        """
        if not (self._client._api_key or getattr(self._client, "_auth", None)):
            return None
        return AuroraTransport(
            self._client._base_url,
            session=self._client._session,
            auth_provider=getattr(self._client, "_auth", None),
        )

    def decide(
        self,
        *,
        tool: str,
        args: Optional[Mapping[str, Any]] = None,
        subject: Optional[str] = None,
        subject_attrs: Optional[Mapping[str, Any]] = None,
        agent_id: Optional[str] = None,
        policy_name: Any = _POLICY_NAME_UNSET,
    ) -> Decision:
        """Decide whether to allow / deny / redact a tool call.

        Tries the Edge sidecar first when ``edge_url`` is configured on
        the client. Falls back to Aurora ``/v1/guardrails/check`` on
        transport failure (connect error, timeout, 5xx) when an API key
        is available.

        Args:
            tool: Logical name of the action being requested
                (e.g. ``"email.send"``). Sent verbatim to Edge as
                ``tool``; translated to ``action_type`` for Aurora.
            args: Tool arguments. Sent to Edge as ``args``; translated
                to ``action_payload`` for Aurora. Defaults to ``{}``.
            subject: Subject-of-decision identifier (the end user the
                agent is acting on behalf of). Sent to Edge as
                ``subject``; translated to ``subject_id`` for Aurora.
            subject_attrs: Subject metadata (role, attributes). Sent to
                Edge verbatim; **dropped for Aurora** (Aurora doesn't
                accept it — a DEBUG log line records the drop).
            agent_id: Agent identifier. Required by Aurora — when no
                ``edge_url`` is configured and Aurora is the only path,
                a missing ``agent_id`` raises
                :class:`~trustmodel.exceptions.ValidationError`.
                Optional for Edge.
            policy_name: Aurora policy name to evaluate against
                (default ``"default"``). Aurora-only — Edge serves one
                policy per tenant and ignores this kwarg.

        Returns:
            A :class:`Decision` with the normalized verdict shape. Use
            ``decision.applied_args(args)`` to produce a tool-safe
            payload after a redact verdict.

        Raises:
            ValidationError: tool is empty / agent_id missing when
                Aurora is the only path.
            EdgeUnreachableError: no transport could produce a decision
                AND ``fail_mode == "closed"``. Since TRUS-2159 this covers
                an Aurora *availability* failure (connect, timeout, 5xx,
                unparseable body) as well as an Edge one — previously an
                Aurora failure escaped as an internal transport error and
                ``fail_mode`` never applied to it.

        Note:
            ``fail_mode`` governs availability only. A 4xx from Aurora —
            400/404/422 (bad request), 401/403 (bad credentials) or 429
            (rate limited) — always propagates, even under
            ``fail_mode="open"``. Absorbing those would turn a caller's
            bug or a misconfigured key into a silent allow. They surface
            as an internal transport error, which is not currently part
            of the public exception surface.
        """
        if not tool:
            raise ValidationError("guardrails.decide(): `tool` is required")

        # TRUS-1694 story 6 — fall back to the client-wide default agent_id so
        # one identity governs the same agent's telemetry, eval and cert.
        if agent_id is None:
            agent_id = self._client.agent_id

        # TRUS-1556 P2: warn on implicit policy_name; 3.3 will make this
        # a ValidationError. Compute the effective name here so the rest
        # of the function still sees a string.
        if policy_name is _POLICY_NAME_UNSET:
            warnings.warn(
                _DEPRECATION_MSG,
                DeprecationWarning,
                stacklevel=2,
            )
            resolved_policy_name = "default"
        elif not isinstance(policy_name, str):
            raise ValidationError("guardrails.decide(): policy_name must be a string")
        elif not policy_name.strip():
            raise ValidationError("guardrails.decide(): policy_name must not be empty")
        else:
            resolved_policy_name = policy_name

        args_dict: Dict[str, Any] = dict(args) if args is not None else {}
        edge = self._edge_transport()
        aurora = self._aurora_transport()

        if edge is None and aurora is None:
            # Should have been caught at TrustModelClient construction.
            # Re-check here so a runtime mutation of the client's url /
            # api_key still surfaces a clean error.
            raise ValidationError(
                "guardrails.decide() needs either edge_url or api_key on the client"
            )

        # ── Edge primary ────────────────────────────────────────────
        last_edge_error: Optional[BaseException] = None
        last_aurora_error: Optional[TransportError] = None
        if edge is not None:
            try:
                body = _build_edge_body(
                    tool=tool,
                    args=args_dict,
                    subject=subject,
                    subject_attrs=dict(subject_attrs) if subject_attrs else None,
                    agent_id=agent_id,
                    policy_name=resolved_policy_name,
                )
                raw = edge.post("/v1/decide", body, timeout=_EDGE_TIMEOUT_SECONDS)
                return _decision_from_edge(raw)
            except TransportError as exc:
                logger.info(
                    "trustmodel.guardrails.edge_failed",
                    extra={
                        "reason": str(exc),
                        "status_code": exc.status_code,
                        "fallback_available": aurora is not None,
                    },
                )
                last_edge_error = exc

        # ── Aurora fallback ─────────────────────────────────────────
        if aurora is not None:
            if not agent_id:
                raise ValidationError(
                    "guardrails.decide(): `agent_id` is required when calling "
                    "Aurora /v1/guardrails/check (Edge accepts it as optional)"
                )
            if subject_attrs is not None:
                logger.debug(
                    "trustmodel.guardrails.aurora_dropping_subject_attrs",
                    extra={"reason": "Aurora /v1/guardrails/check does not accept subject_attrs"},
                )
            body = _build_aurora_body(
                tool=tool,
                args=args_dict,
                subject=subject,
                agent_id=agent_id,
                policy_name=resolved_policy_name,
            )
            try:
                raw = aurora.post("/api/v1/guardrails/check", body, timeout=self._client._timeout)
            except TransportError as exc:
                # TRUS-2159: before this, the Aurora call was unguarded, so a
                # TransportError propagated and the fail_mode block below was
                # unreachable whenever Aurora was configured — which is always,
                # for a Direct HTTP agent with no edge_url. A caller who asked
                # for fail_open got an exception instead of the documented allow.
                #
                # Only availability failures are absorbed. A 4xx/401/403/429 is
                # re-raised: turning a malformed request or a bad credential into
                # an allow would be a far worse bug than the one being fixed.
                if not exc.is_availability_failure:
                    raise
                logger.info(
                    "trustmodel.guardrails.aurora_failed",
                    extra={"reason": str(exc), "status_code": exc.status_code},
                )
                last_aurora_error = exc
            else:
                return _decision_from_aurora(raw)

        # ── Neither succeeded: fail_mode decides ────────────────────
        # TRUS-2159: reachable now for an Aurora availability failure too, not
        # only when Aurora was never configured.
        last_error = last_aurora_error or last_edge_error
        # Which transport we got furthest with — the fail-open Decision reports
        # it so a ``stale=True`` allow stays diagnosable.
        attempted = "aurora" if last_aurora_error is not None else "edge"
        if last_edge_error is not None and last_aurora_error is not None:
            unreachable = "Edge and Aurora unreachable"
        elif last_aurora_error is not None:
            unreachable = "Aurora unreachable"
        elif aurora is None:
            # Preserved wording: pinned by test_fail_closed_edge_down_no_aurora_raises.
            unreachable = "Edge unreachable and no Aurora fallback configured"
        else:
            unreachable = "Edge unreachable"

        if self._client.fail_mode == "open":
            logger.warning(
                "trustmodel.guardrails.fail_open",
                extra={
                    "last_error": str(last_error) if last_error else None,
                    "transport": attempted,
                },
            )
            return Decision(
                verdict="allow",
                rule_id="fail_open",
                reason=(
                    f"{unreachable} and fail_mode=open" + (f": {last_error}" if last_error else "")
                ),
                source=attempted,
                stale=True,
            )
        raise EdgeUnreachableError(
            (f"{unreachable} (fail_mode=closed)" + (f": {last_error}" if last_error else "")),
            last_error=last_error if isinstance(last_error, Exception) else None,
        )


# ── body builders ─────────────────────────────────────────────────────


def _build_edge_body(
    *,
    tool: str,
    args: Dict[str, Any],
    subject: Optional[str],
    subject_attrs: Optional[Dict[str, Any]],
    agent_id: Optional[str],
    policy_name: str,
) -> Dict[str, Any]:
    # TRUS-1715 — ``policy_name`` was missing from the Edge body pre-3.4.1.
    # ``decide()`` validated the kwarg at the entry point and then silently
    # discarded the value here, so Edge resolved against its fallback policy
    # (``default``) regardless of what the caller asked for. Aurora carried
    # it correctly on the parallel builder, so cross-transport parity was
    # broken. Reported by Praga @ xspan against SDK 3.3.x.
    body: Dict[str, Any] = {"tool": tool, "args": args, "policy_name": policy_name}
    if subject is not None:
        body["subject"] = subject
    if subject_attrs is not None:
        body["subject_attrs"] = subject_attrs
    if agent_id is not None:
        body["agent_id"] = agent_id
    return body


def _build_aurora_body(
    *,
    tool: str,
    args: Dict[str, Any],
    subject: Optional[str],
    agent_id: str,
    policy_name: str,
) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "agent_id": agent_id,
        "action_type": tool,
        "action_payload": args,
        "policy_name": policy_name,
    }
    if subject is not None:
        body["subject_id"] = subject
    return body


# ── response normalizers ──────────────────────────────────────────────


# TRUS-2158: an ``audit`` rule permits the call and records it. Edge sends it
# as ``verdict: "audit"``; Aurora sends ``decision: "allow"`` plus
# ``policy_action: "audit"`` (older Aurora: only ``evidence.rails_action``).
# Both normalize to ``verdict="allow", policy_action="audit"`` so ``verdict``
# stays in its documented allow/deny/redact vocabulary.
_AUDIT = "audit"


def _decision_from_edge(raw: Dict[str, Any]) -> Decision:
    redactions = raw.get("redactions") or []
    if not isinstance(redactions, list):
        redactions = []
    framework_tags = raw.get("matched_framework_tags") or []
    if not isinstance(framework_tags, list):
        framework_tags = []
    verdict = str(raw.get("verdict", ""))
    policy_action = verdict
    if verdict == _AUDIT:
        verdict = "allow"
    return Decision(
        verdict=verdict,
        policy_action=policy_action,
        rule_id=str(raw.get("rule_id", "") or ""),
        reason=str(raw.get("reason", "") or ""),
        redactions=[str(p) for p in redactions],
        matched_framework_tags=[str(t) for t in framework_tags],
        latency_ms=float(raw.get("latency_ms", 0.0) or 0.0),
        policy_id=raw.get("policy_id") or None,
        policy_version=raw.get("policy_version") or None,
        trust_score=None,
        stale=bool(raw.get("stale", False)),
        source="edge",
    )


def _decision_from_aurora(raw: Dict[str, Any]) -> Decision:
    evidence = raw.get("evidence") or {}
    if not isinstance(evidence, dict):
        evidence = {}
    redactions_raw = evidence.get("redactions") or []
    redactions: List[str] = (
        [str(p) for p in redactions_raw] if isinstance(redactions_raw, list) else []
    )
    policy_id = raw.get("policy_id") or None
    if isinstance(policy_id, str) and policy_id.strip() == "":
        policy_id = None
    trust_score = raw.get("trust_score")
    trust_score_int = int(trust_score) if isinstance(trust_score, (int, float)) else None
    verdict = str(raw.get("decision", ""))
    policy_action = str(raw.get("policy_action", "") or "")
    if not policy_action:
        audited = verdict == "allow" and evidence.get("rails_action") == _AUDIT
        policy_action = _AUDIT if audited else verdict
    return Decision(
        verdict=verdict,
        policy_action=policy_action,
        rule_id=str(evidence.get("rule_id", "") or ""),
        reason=str(raw.get("reason", "") or ""),
        redactions=redactions,
        matched_framework_tags=[],
        latency_ms=float(raw.get("latency_ms", 0.0) or 0.0),
        policy_id=policy_id,
        policy_version=None,
        trust_score=trust_score_int,
        stale=False,
        source="aurora",
    )
