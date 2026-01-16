"""
Configuration and validation endpoints for the TrustModel SDK.
"""

from typing import Dict, Any, TYPE_CHECKING

from ..models.evaluation import EvaluationConfig

if TYPE_CHECKING:
    from ..client import TrustModelClient


class ConfigEndpoint:
    """
    Interface for configuration and validation endpoints.

    Provides methods to discover available options and validate connections.
    """

    def __init__(self, client: "TrustModelClient") -> None:
        self._client = client

    def get(self) -> EvaluationConfig:
        """
        Get SDK configuration options.

        Returns all available configuration options including application types,
        user personas, categories, and default values.

        Returns:
            Configuration options

        Example:
            >>> config = client.config.get()
            >>> print("Available application types:")
            >>> for app_type in config.application_types:
            ...     print(f"  {app_type['id']}: {app_type['name']}")
            >>> print(f"Credits per category: {config.credits_per_category}")
        """
        response = self._client.get("/sdk/v1/config/")
        return EvaluationConfig(**response)

    def validate_connection(
        self,
        api_endpoint: str,
        api_key: str,
        model_identifier: str,
    ) -> Dict[str, Any]:
        """
        Validate a custom OpenAI-compatible API endpoint.

        Tests whether the provided endpoint, API key, and model identifier
        work correctly before creating an evaluation.

        Args:
            api_endpoint: OpenAI-compatible API endpoint URL
            api_key: API key for the endpoint
            model_identifier: Model identifier to test

        Returns:
            Validation result with status and details

        Example:
            >>> result = client.config.validate_connection(
            ...     api_endpoint="https://api.yourcompany.com/v1",
            ...     api_key="your-api-key",
            ...     model_identifier="custom-model-v1"
            ... )
            >>> if result["is_valid"]:
            ...     print("Connection successful!")
            ... else:
            ...     print(f"Connection failed: {result['message']}")
        """
        request_data = {
            "api_endpoint": api_endpoint,
            "api_key": api_key,
            "model_identifier": model_identifier,
        }

        return self._client.post("/sdk/v1/validate-connection/", data=request_data)