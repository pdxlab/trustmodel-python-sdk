"""
Frameworks endpoint wrapper for the TrustModel SDK.

Lets users discover available compliance frameworks and domains
for use with `auto_init(domain=..., frameworks=[...])`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, List, Optional

from ..models.frameworks import Framework

if TYPE_CHECKING:
    from ..client import TrustModelClient


# Hardcoded list mirrors EvaluationSubTypeChoices on the backend.
# Update if backend adds new domains.
_KNOWN_DOMAINS = [
    "fair_lending",
    "hr_bias",
    "healthcare",
    "general_ai",
]


class FrameworksEndpoint:
    """
    Interface for compliance framework discovery.

    Frameworks are organized by domain (framework_type). Use these methods
    to discover what's available before calling auto_init().

    Example:
        >>> client = TrustModelClient(api_key="tm-...")
        >>> domains = client.frameworks.list_domains()
        >>> # ['fair_lending', 'hr_bias', 'healthcare', 'general_ai']
        >>> frameworks = client.frameworks.list(domain="fair_lending")
        >>> for f in frameworks:
        ...     print(f"{f.slug}: {f.name}")
    """

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client

    def list_domains(self) -> List[str]:
        """
        Get list of available domain identifiers.

        Returns:
            List of domain strings. Pass any of these as `domain` to
            `auto_init()` or as the `?framework_type=...` query parameter.

        Example:
            >>> client.frameworks.list_domains()
            ['fair_lending', 'hr_bias', 'healthcare', 'general_ai']
        """
        return list(_KNOWN_DOMAINS)

    def list(self, domain: Optional[str] = None) -> List[Framework]:
        """
        List available compliance frameworks.

        Args:
            domain: Optional domain filter (e.g., 'fair_lending'). If omitted,
                    returns all active frameworks across all domains.

        Returns:
            List of Framework objects. Use the `slug` field as the framework
            identifier when calling auto_init(frameworks=[...]).

        Example:
            >>> frameworks = client.frameworks.list(domain="fair_lending")
            >>> auto_init(
            ...     api_key="tm-...",
            ...     agent_id="my-agent",
            ...     domain="fair_lending",
            ...     frameworks=[f.slug for f in frameworks[:2]],
            ... )
        """
        params = {}
        if domain:
            params["framework_type"] = domain

        response: Any = self._client.get("/api/agent-evaluation/frameworks/", params=params)

        # API may return a list or a paginated object {results: [...]}
        if isinstance(response, list):
            items = response
        else:
            items = response.get("results", [])

        return [Framework(**item) for item in items]

    def scope_options(self) -> Dict[str, List[str]]:
        """
        Allowed ``jurisdiction`` and ``party_role`` values (TRUS-2780).

        Pass one of each to ``client.agentic.evaluate(...)`` to record where
        the agent is used and your role under the law. Both are optional.

        Returns:
            ``{"jurisdictions": [...], "party_roles": [...]}``

        Example:
            >>> options = client.frameworks.scope_options()
            >>> options["jurisdictions"]
            ['EU', 'US', 'US-CA', 'US-NY']
        """
        response: Any = self._client.get("/api/agent-evaluation/compliance-scope-options/")
        return {
            "jurisdictions": list(response.get("jurisdictions", [])),
            "party_roles": list(response.get("party_roles", [])),
        }
