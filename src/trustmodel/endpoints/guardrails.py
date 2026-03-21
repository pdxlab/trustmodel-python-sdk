"""
Guardrails management and evaluation endpoints.
"""

from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from ..client import TrustModelClient


class GuardrailsEndpoint:
    """
    Interface for guardrail management and evaluation.

    Provides methods to create guardrail sets from industry templates
    (ISO 42001, EU AI Act, NYC LL144, EEOC, NIST) or custom rules,
    and evaluate COTS AI outputs against them.
    """

    def __init__(self, client: "TrustModelClient") -> None:
        self._client = client

    def list_templates(self) -> list[dict[str, Any]]:
        """
        List available industry-standard guardrail templates.

        Returns:
            List of guardrail templates with framework details and rule counts.

        Example:
            >>> templates = client.guardrails.list_templates()
            >>> for t in templates:
            ...     print(f"{t['name']} ({t['framework']}): {len(t['rules'])} rules")
        """
        response = self._client.get("/sdk/v1/guardrails/templates/")
        return response

    def get_template(self, template_slug: str) -> dict[str, Any]:
        """
        Get a specific guardrail template with full rules.

        Args:
            template_slug: Template identifier (e.g., "nyc_ll144", "eu_ai_act_hr").

        Returns:
            Template details including all guardrail rules.
        """
        response = self._client.get(f"/sdk/v1/guardrails/templates/{template_slug}/")
        return response

    def create_set(
        self,
        name: str,
        source: str = "template",
        template_slug: Optional[str] = None,
        custom_rules: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Create a guardrail set.

        A guardrail set can be created from an industry template, custom rules,
        or both (custom rules + template for gap analysis).

        Args:
            name: Name for this guardrail set.
            source: Source type — "template", "custom", or "both".
            template_slug: Template to use (required if source is "template" or "both").
                Options: "iso_42001", "eu_ai_act_hr", "nyc_ll144", "eeoc", "nist_ai_rmf"
            custom_rules: Custom guardrail rules (required if source is "custom" or "both").
                Format: {"rules": [{"id": "...", "name": "...", "check_type": "...", ...}]}
            **kwargs: Additional parameters.

        Returns:
            Created guardrail set with merged rules.

        Example:
            >>> gs = client.guardrails.create_set(
            ...     name="Q1 2026 Hiring Audit",
            ...     source="template",
            ...     template_slug="nyc_ll144",
            ... )
            >>> print(f"Guardrail set {gs['id']} created with {len(gs['rules'])} rules")
        """
        payload: dict[str, Any] = {"name": name, "source": source}
        if template_slug is not None:
            payload["template_slug"] = template_slug
        if custom_rules is not None:
            payload["custom_rules"] = custom_rules
        payload.update(kwargs)

        response = self._client.post("/sdk/v1/guardrails/", json=payload)
        return response

    def list_sets(self) -> list[dict[str, Any]]:
        """
        List all guardrail sets for the current organization.

        Returns:
            List of guardrail sets.
        """
        response = self._client.get("/sdk/v1/guardrails/")
        return response

    def get_set(self, guardrail_set_id: str) -> dict[str, Any]:
        """
        Get a guardrail set by ID.

        Args:
            guardrail_set_id: Guardrail set UUID.

        Returns:
            Guardrail set details including all rules.
        """
        response = self._client.get(f"/sdk/v1/guardrails/{guardrail_set_id}/")
        return response

    def update_set(
        self,
        guardrail_set_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Update a guardrail set.

        Args:
            guardrail_set_id: Guardrail set UUID.
            **kwargs: Fields to update (name, custom_rules, is_active, etc.)

        Returns:
            Updated guardrail set.
        """
        response = self._client.patch(
            f"/sdk/v1/guardrails/{guardrail_set_id}/",
            json=kwargs,
        )
        return response

    def gap_analysis(
        self,
        guardrail_set_id: str,
        template_slug: str,
    ) -> dict[str, Any]:
        """
        Compare a guardrail set against an industry-standard template.

        Identifies gaps where the customer's guardrails fall short of
        regulatory requirements.

        Args:
            guardrail_set_id: Guardrail set to analyze.
            template_slug: Industry template to compare against.

        Returns:
            Gap analysis with coverage percentage, missing rules, and recommendations.

        Example:
            >>> gaps = client.guardrails.gap_analysis(
            ...     guardrail_set_id="gs-123",
            ...     template_slug="eu_ai_act_hr",
            ... )
            >>> print(f"Coverage: {gaps['coverage_percentage']}%")
            >>> for gap in gaps['gaps']:
            ...     print(f"  Missing: {gap['rule_name']}")
        """
        payload = {
            "guardrail_set_id": guardrail_set_id,
            "template_slug": template_slug,
        }
        response = self._client.post("/sdk/v1/guardrails/gap-analysis/", json=payload)
        return response

    def evaluate(
        self,
        guardrail_set_id: str,
        evaluation_data: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Evaluate data against a guardrail set.

        Runs all guardrail rules against the provided data and returns
        per-rule pass/fail results with evidence.

        Args:
            guardrail_set_id: Guardrail set to evaluate against.
            evaluation_data: Data to evaluate (hiring decisions, scores, etc.)
            **kwargs: Additional evaluation parameters.

        Returns:
            Evaluation result with overall_status, per-rule results, and evidence.

        Example:
            >>> result = client.guardrails.evaluate(
            ...     guardrail_set_id="gs-123",
            ...     evaluation_data={"decisions": [...], "demographics": [...]}
            ... )
            >>> print(f"Overall: {result['overall_status']}")
            >>> for r in result['results']:
            ...     print(f"  {r['rule_name']}: {r['status']}")
        """
        payload: dict[str, Any] = {
            "guardrail_set_id": guardrail_set_id,
            "evaluation_data": evaluation_data,
        }
        payload.update(kwargs)

        response = self._client.post("/sdk/v1/guardrails/evaluate/", json=payload)
        return response
