"""
OAuth 2.1 scope taxonomy for the TrustModel Connected Apps provider.

These mirror the scopes accepted by the aurora-gateway OAuth provider
(``/mcp/oauth/*``). Use them instead of raw strings so editors can
autocomplete and so typos surface at author time rather than as an
``invalid_scope`` error from the token endpoint.

Scopes are grouped by SKU tier:

* **Core** — always available: ``trustscore:read``, ``reports:read``.
* **SKU 1 (Evaluate)** — model/agent evaluation: ``evaluate:run``,
  ``score:read``, ``redteam:run``.
* **SKU 2 (Observe)** — telemetry + data scanning: ``telemetry:write``,
  ``telemetry:read``, ``datascan:run``.
* **SKU 3 (Govern)** — agent governance / Edge: ``govern:enforce``,
  ``agent:read``, ``edge:enroll``.

Example:
    >>> from trustmodel.oauth import Scopes
    >>> scopes = [Scopes.TRUSTSCORE_READ, Scopes.EVALUATE_RUN]
    >>> Scopes.as_string(scopes)
    'trustscore:read evaluate:run'

TRUS-1187
"""

from __future__ import annotations

from typing import Iterable, List


class Scopes:
    """OAuth 2.1 scope constants for the TrustModel API.

    The class is a namespace of string constants — it is not meant to be
    instantiated. Values are the exact scope names accepted by the
    aurora-gateway Connected Apps provider.
    """

    # ------------------------------------------------------------------ #
    # Core (always available)
    # ------------------------------------------------------------------ #
    TRUSTSCORE_READ = "trustscore:read"
    REPORTS_READ = "reports:read"

    # ------------------------------------------------------------------ #
    # SKU 1 — Evaluate
    # ------------------------------------------------------------------ #
    EVALUATE_RUN = "evaluate:run"
    SCORE_READ = "score:read"
    REDTEAM_RUN = "redteam:run"

    # ------------------------------------------------------------------ #
    # SKU 2 — Observe
    # ------------------------------------------------------------------ #
    TELEMETRY_WRITE = "telemetry:write"
    TELEMETRY_READ = "telemetry:read"
    DATASCAN_RUN = "datascan:run"

    # ------------------------------------------------------------------ #
    # SKU 3 — Govern
    # ------------------------------------------------------------------ #
    GOVERN_ENFORCE = "govern:enforce"
    AGENT_READ = "agent:read"
    EDGE_ENROLL = "edge:enroll"

    # ------------------------------------------------------------------ #
    # Convenience groupings
    # ------------------------------------------------------------------ #
    CORE: List[str] = [TRUSTSCORE_READ, REPORTS_READ]
    SKU1: List[str] = [EVALUATE_RUN, SCORE_READ, REDTEAM_RUN]
    SKU2: List[str] = [TELEMETRY_WRITE, TELEMETRY_READ, DATASCAN_RUN]
    SKU3: List[str] = [GOVERN_ENFORCE, AGENT_READ, EDGE_ENROLL]

    @classmethod
    def all(cls) -> List[str]:
        """Return every valid scope name as a flat list."""
        return [*cls.CORE, *cls.SKU1, *cls.SKU2, *cls.SKU3]

    @staticmethod
    def as_string(scopes: Iterable[str]) -> str:
        """Join an iterable of scopes into the OAuth space-delimited form.

        Args:
            scopes: Iterable of scope strings.

        Returns:
            A single space-separated scope string (empty if ``scopes`` is empty).
        """
        return " ".join(scopes)


__all__ = ["Scopes"]
