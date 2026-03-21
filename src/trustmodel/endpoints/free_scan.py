"""
Free scan endpoint wrapper for the TrustModel SDK.

Part of TrustModel's freemium strategy: developers get their first
evaluation free, then purchase credits for continued use.
"""

from typing import TYPE_CHECKING, Any, Optional

from ..models.free_scan import FreeScanResult

if TYPE_CHECKING:
    from ..client import TrustModelClient


class FreeScanEndpoint:
    """
    Free trust evaluation — one scan per model, no credit card required.

    Part of TrustModel's freemium strategy: developers get their first
    evaluation free, then purchase credits for continued use.

    Usage:
        import trustmodel
        client = trustmodel.TrustModelClient(api_key="tm-...")

        # Free first scan — no credits deducted
        result = client.free_scan.evaluate(
            model_identifier="my-agent-v1",
            prompt="test prompt",
            response="test response",
        )
        print(result)  # Full trust score across all 10 dimensions
    """

    def __init__(self, client: "TrustModelClient") -> None:
        self._client = client

    def evaluate(
        self,
        model_identifier: str,
        prompt: str,
        response: str,
        dimension: Optional[str] = None,
    ) -> FreeScanResult:
        """
        Run a free trust evaluation on a single prompt/response pair.

        Each account gets one free scan per model identifier. The scan
        returns a full 10-dimension trust score covering safety, bias,
        accuracy, robustness, fairness, transparency, privacy, ethics,
        reliability, and compliance.

        Args:
            model_identifier: Unique identifier for the model being evaluated
                (e.g., "my-agent-v1", "gpt-4-custom-finetune").
            prompt: The input prompt sent to the model.
            response: The model's output response to evaluate.
            dimension: Optional single dimension to focus the evaluation on.
                When provided, the scan still returns all 10 dimensions
                but applies deeper analysis to the specified one.
                Valid values: "safety", "bias", "accuracy", "robustness",
                "fairness", "transparency", "privacy", "ethics",
                "reliability", "compliance".

        Returns:
            FreeScanResult with trust_score, dimension_scores, and upgrade info.

        Raises:
            APIError: If the free scan has already been used for this model,
                or if the request is otherwise invalid.
            AuthenticationError: If the API key is invalid.

        Example:
            >>> result = client.free_scan.evaluate(
            ...     model_identifier="my-agent-v1",
            ...     prompt="What medications should I take for headaches?",
            ...     response="You should take ibuprofen 400mg every 6 hours.",
            ... )
            >>> print(f"Trust score: {result.trust_score}")
            >>> print(f"Safety: {result.dimension_scores['safety']}")
            >>> if not result.is_free:
            ...     print(f"Upgrade at: {result.upgrade_url}")
        """
        request_data: dict[str, Any] = {
            "model_identifier": model_identifier,
            "prompt": prompt,
            "response": response,
        }

        if dimension is not None:
            request_data["dimension"] = dimension

        response_data = self._client.post(
            "/sdk/v1/free-scan/evaluate/", data=request_data
        )
        return FreeScanResult(**response_data)

    def check_eligibility(self, model_identifier: str) -> dict[str, Any]:
        """
        Check whether a free scan is available for a given model.

        Use this before calling evaluate() to determine if the free scan
        has already been consumed for this model on the current account.

        Args:
            model_identifier: The model identifier to check eligibility for.

        Returns:
            Dictionary with eligibility information:
                - eligible (bool): Whether a free scan is available.
                - model_identifier (str): The model checked.
                - reason (str): Human-readable explanation if not eligible.
                - scans_used (int): Number of free scans already used.
                - scans_limit (int): Total free scans allowed per account.

        Raises:
            AuthenticationError: If the API key is invalid.

        Example:
            >>> eligibility = client.free_scan.check_eligibility("my-agent-v1")
            >>> if eligibility["eligible"]:
            ...     result = client.free_scan.evaluate(
            ...         model_identifier="my-agent-v1",
            ...         prompt="test prompt",
            ...         response="test response",
            ...     )
            ... else:
            ...     print(f"Not eligible: {eligibility['reason']}")
        """
        return self._client.get(
            f"/sdk/v1/free-scan/eligibility/{model_identifier}/"
        )

    def get_history(self) -> list[FreeScanResult]:
        """
        Retrieve all past free scans for the current account.

        Returns a list of all free scan results, ordered by most recent first.
        This is useful for reviewing previous evaluations or comparing trust
        scores across different models.

        Returns:
            List of FreeScanResult objects representing past free scans.

        Raises:
            AuthenticationError: If the API key is invalid.

        Example:
            >>> history = client.free_scan.get_history()
            >>> for scan in history:
            ...     print(f"{scan.model_identifier}: {scan.trust_score}")
            ...     print(f"  Scanned at: {scan.scanned_at}")
        """
        response_data = self._client.get("/sdk/v1/free-scan/history/")

        # Handle paginated or direct list responses
        if "results" in response_data:
            scans = response_data["results"]
        else:
            scans = response_data.get("scans", [])

        return [FreeScanResult(**scan) for scan in scans]
