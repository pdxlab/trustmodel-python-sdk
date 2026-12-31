"""Guardrails runtime decision models.

The canonical normalized shape returned by ``client.guardrails.decide()``.
Independent of whether Edge or Aurora answered — callers branch on
``decision.verdict``, never on ``decision.source``.
"""

from __future__ import annotations

import copy
import logging
from dataclasses import dataclass, field
from typing import Any, Mapping

from ..exceptions import ValidationError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Decision:
    """Normalized runtime decision.

    Returned by ``client.guardrails.decide(...)`` regardless of the
    underlying transport (Edge sidecar primary, Aurora SaaS fallback).

    Customer code reads ``verdict``; ``source`` is informational.

    Attributes:
        verdict: ``"allow"``, ``"deny"``, or ``"redact"``.
        rule_id: Rule that matched, or ``""`` if the response didn't
            surface a specific rule (e.g. fallback verdicts).
        reason: Human-readable reason. Empty string if not surfaced.
        redactions: List of dotted JSON paths to redact when
            ``verdict == "redact"``. Use :meth:`applied_args` to
            produce a tool-safe payload.
        matched_framework_tags: Compliance framework tags matched by
            the rule. Empty list from Aurora (Aurora doesn't return it).
        latency_ms: Server-reported evaluation latency. Always a float,
            even when Aurora returns an integer.
        policy_id: Policy that produced the verdict, or ``None`` when
            not surfaced (Aurora returns a blank string that is
            normalized to ``None``).
        policy_version: Versioned policy id from Edge. ``None`` from
            Aurora (no version concept on that side).
        trust_score: Per-agent trust score from Aurora. ``None`` from
            Edge (Edge doesn't carry it).
        stale: ``True`` only when Edge returned a stale-policy fallback
            verdict (Aurora is always ``False``).
        source: ``"edge"`` or ``"aurora"`` — which transport answered.
        policy_action: The governance action the matched rule asked for:
            ``"allow"``, ``"deny"``, ``"redact"``, or ``"audit"``. Equal to
            ``verdict`` except for an ``audit`` rule, where ``verdict`` is
            ``"allow"`` (the call is permitted) and ``policy_action`` is
            ``"audit"`` (it was recorded as a governance event). Enforce on
            ``verdict``; read this to know the call was audited. Defaults
            to ``verdict`` when not supplied.
        enforcement_mode: ``"monitor"`` when Aurora evaluated the policy
            without enforcing it (TRUS-1903): ``verdict`` is then the
            applied ``"allow"``. ``None`` when the reply doesn't say, which
            includes every Edge reply, so ``None`` does not mean "enforced".
            For reporting only; enforce on ``verdict``.
        would_be_decision: Monitor mode only: the verdict the policy would
            have enforced. ``None`` otherwise. For reporting only.
    """

    verdict: str
    rule_id: str = ""
    reason: str = ""
    redactions: list[str] = field(default_factory=list)
    matched_framework_tags: list[str] = field(default_factory=list)
    latency_ms: float = 0.0
    policy_id: str | None = None
    policy_version: str | None = None
    trust_score: int | None = None
    stale: bool = False
    source: str = "edge"
    policy_action: str = ""
    enforcement_mode: str | None = None
    would_be_decision: str | None = None

    def __post_init__(self) -> None:
        if not self.policy_action:
            object.__setattr__(self, "policy_action", self.verdict)

    def applied_args(self, args: Mapping[str, Any]) -> dict[str, Any]:
        """Return a deep copy of ``args`` with redacted JSON paths nulled.

        Paths use dotted notation (``"recipient.email"``) and traverse
        nested mappings, not lists.

        A path that is not in ``args`` is never skipped silently (TRUS-2922):

        * From Edge (or a decision whose ``source`` is not ``"aurora"``) it
          raises :class:`~trustmodel.exceptions.ValidationError` and returns
          nothing. Edge only names arguments that are present, so a miss
          means the field could not be redacted. Do not run the tool.
        * From Aurora it logs one warning per call on the
          ``trustmodel.models.guardrails`` logger and returns the copy. A
          policy's redact path is sent even when the call has no such
          field, so a miss can be normal.

        The error and the warning name the paths, never argument values.

        The original ``args`` is not mutated. The returned object is a
        deep copy that is safe to pass to a tool wrapper.

        Example:
            decision.redactions == ["recipient.email", "body"]
            args = {"recipient": {"email": "x@y.z", "name": "Z"},
                    "body": "secret"}
            decision.applied_args(args)
            # {"recipient": {"email": None, "name": "Z"}, "body": None}
        """
        out: dict[str, Any] = copy.deepcopy(dict(args))
        paths = [p for p in self.redactions if p]
        # Checked before anything is nulled, so ``["a", "a.b"]`` is not a miss.
        missed = [p for p in paths if not _path_exists(out, p.split("."))]
        if missed:
            names = ", ".join(repr(p) for p in missed)
            if self.source != "aurora":
                raise ValidationError(
                    f"applied_args(): {len(missed)} redaction path(s) are not in the "
                    f"tool arguments, so they could not be redacted: {names}. "
                    "Do not run the tool."
                )
            logger.warning(
                "applied_args(): %d redaction path(s) from Aurora matched nothing in "
                "the tool arguments, so nothing was redacted for them: %s. Check the "
                "policy's redact paths.",
                len(missed),
                names,
            )
        for path in paths:
            _redact_path(out, path.split("."))
        return out


def _path_exists(node: Any, segments: list[str]) -> bool:
    """Whether ``segments`` walks through dicts to a key that is present."""
    for segment in segments:
        if not isinstance(node, dict) or segment not in node:
            return False
        node = node[segment]
    return True


def _redact_path(node: Any, segments: list[str]) -> None:
    """Walk ``segments`` into ``node`` and null the leaf.

    No-ops when an intermediate segment is missing or isn't a dict;
    ``applied_args`` has already raised or warned for those paths.
    """
    if not segments:
        return
    head, *rest = segments
    if not isinstance(node, dict):
        return
    if not rest:
        if head in node:
            node[head] = None
        return
    if head in node:
        _redact_path(node[head], rest)
