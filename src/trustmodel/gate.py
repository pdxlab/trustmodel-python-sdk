"""AgentCert verification gate (TRUS-1582) + policy (TRUS-1589).

The demand-side primitive: given an agent's reputation, decide **allow /
challenge / block** before granting access. Used by ``client.agentcert.gate()``
so an MCP server (or any relying party) can refuse revoked / unrated /
below-threshold agents in one call. The same policy shape backs the CDN/web
rail (TRUS-1592), so a trust decision is consistent everywhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from .models.reputation import AgentReputation

ALLOW = "allow"
CHALLENGE = "challenge"
BLOCK = "block"


@dataclass
class GatePolicy:
    """What a relying party requires of a calling agent.

    Defaults: allow at TrustScore >= 70, block below 40, challenge in between,
    always block a revoked cert, challenge (not block) unknown agents.
    """

    min_score: float = 70.0
    block_below: float = 40.0
    allowed_tiers: Optional[List[str]] = None  # e.g. ["OV", "EV"]; None = any tier
    block_on_revoked: bool = True
    block_unknown: bool = False  # unknown agent -> block (True) or challenge (False)


@dataclass
class GateDecision:
    """The gate's verdict."""

    action: str  # allow | challenge | block
    allowed: bool
    reason: str
    reputation: AgentReputation


def evaluate(reputation: AgentReputation, policy: Optional[GatePolicy] = None) -> GateDecision:
    """Apply ``policy`` to ``reputation`` and return an allow/challenge/block decision."""
    policy = policy or GatePolicy()

    if not reputation.found:
        action = BLOCK if policy.block_unknown else CHALLENGE
        return GateDecision(action, action == ALLOW, "unknown_agent", reputation)

    if policy.block_on_revoked and reputation.revoked:
        return GateDecision(BLOCK, False, "revoked", reputation)

    if policy.allowed_tiers and (reputation.validation_level not in policy.allowed_tiers):
        return GateDecision(CHALLENGE, False, "tier_not_allowed", reputation)

    score = reputation.trust_score if reputation.trust_score is not None else 0.0
    if score < policy.block_below:
        return GateDecision(BLOCK, False, "low_trust_score", reputation)
    if score < policy.min_score:
        return GateDecision(CHALLENGE, False, "medium_trust_score", reputation)

    return GateDecision(ALLOW, True, "ok", reputation)
