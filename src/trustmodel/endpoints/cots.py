"""
COTS (Commercial Off-The-Shelf) platform connection and data management endpoints.
"""

import os
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:
    from ..client import TrustModelClient


class COTSEndpoint:
    """
    Interface for COTS platform evaluation endpoints.

    Provides methods to connect HR AI platforms (Workday, Eightfold, etc.),
    upload hiring data, and trigger bias evaluations.
    """

    def __init__(self, client: "TrustModelClient") -> None:
        self._client = client

    def list_platforms(self) -> list[dict[str, Any]]:
        """
        List available COTS platforms.

        Returns:
            List of supported COTS platforms with connection details.

        Example:
            >>> platforms = client.cots.list_platforms()
            >>> for p in platforms:
            ...     print(f"{p['name']} ({p['connector_type']})")
        """
        response = self._client.get("/sdk/v1/cots/platforms/")
        return response

    def create_connection(
        self,
        platform_slug: str,
        connection_mode: str,
        connection_config: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Create a new COTS platform connection.

        Args:
            platform_slug: Platform identifier (e.g., "workday", "eightfold")
            connection_mode: How to connect — "upload", "webhook", "byok", "redteam", or "mcp"
            connection_config: Mode-specific configuration (API keys, endpoints, etc.)
            **kwargs: Additional connection parameters

        Returns:
            Created connection details including connection ID and status.

        Example:
            >>> conn = client.cots.create_connection(
            ...     platform_slug="workday",
            ...     connection_mode="webhook",
            ... )
            >>> print(conn['id'], conn['status'])
        """
        payload: dict[str, Any] = {
            "platform_slug": platform_slug,
            "connection_mode": connection_mode,
        }
        if connection_config is not None:
            payload["connection_config"] = connection_config
        payload.update(kwargs)

        response = self._client.post("/sdk/v1/cots/connections/", json=payload)
        return response

    def list_connections(self) -> list[dict[str, Any]]:
        """
        List all COTS connections for the current organization.

        Returns:
            List of COTS connections with status and configuration.
        """
        response = self._client.get("/sdk/v1/cots/connections/")
        return response

    def get_connection(self, connection_id: str) -> dict[str, Any]:
        """
        Get details of a specific COTS connection.

        Args:
            connection_id: Connection UUID.

        Returns:
            Connection details.
        """
        response = self._client.get(f"/sdk/v1/cots/connections/{connection_id}/")
        return response

    def validate_connection(self, connection_id: str) -> dict[str, Any]:
        """
        Test a COTS connection to verify credentials and data access.

        Args:
            connection_id: Connection UUID to validate.

        Returns:
            Validation result with status and any error details.

        Example:
            >>> result = client.cots.validate_connection("conn-123")
            >>> if result['status'] == 'connected':
            ...     print("Connection verified!")
        """
        response = self._client.post(
            f"/sdk/v1/cots/connections/{connection_id}/validate/"
        )
        return response

    def upload_data(
        self,
        connection_id: str,
        file_path: str,
        data_type: str = "hiring_decisions",
        column_mapping: Optional[dict[str, str]] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Upload COTS data file (CSV/JSON/Excel) for evaluation.

        Args:
            connection_id: Connection UUID.
            file_path: Path to the data file (CSV, JSON, or XLSX).
            data_type: Type of data — "hiring_decisions", "match_scores",
                "promotions", "terminations", "compensation", or "all".
            column_mapping: Optional mapping of file columns to TrustModel schema.
                Example: {"applicant_id": "candidate_id", "outcome": "decision"}
            **kwargs: Additional parameters.

        Returns:
            Upload result with record count and data pull ID.

        Example:
            >>> result = client.cots.upload_data(
            ...     connection_id="conn-123",
            ...     file_path="hiring_data_2025.csv",
            ...     data_type="hiring_decisions",
            ...     column_mapping={"applicant_id": "candidate_id"}
            ... )
            >>> print(f"Uploaded {result['record_count']} records")
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"Data file not found: {file_path}")

        with open(file_path, "rb") as f:
            files = {"file": (os.path.basename(file_path), f)}
            data: dict[str, Any] = {"data_type": data_type}
            if column_mapping is not None:
                data["column_mapping"] = str(column_mapping)
            data.update(kwargs)

            response = self._client.post(
                f"/sdk/v1/cots/connections/{connection_id}/upload/",
                files=files,
                data=data,
            )
        return response

    def pull_data(
        self,
        connection_id: str,
        data_type: str = "all",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Trigger a data pull from a connected COTS platform.

        Only works for connections with mode "byok" (API credentials provided).

        Args:
            connection_id: Connection UUID.
            data_type: Type of data to pull.
            **kwargs: Additional pull parameters (date range, filters, etc.)

        Returns:
            Data pull status and job ID.
        """
        payload: dict[str, Any] = {"data_type": data_type}
        payload.update(kwargs)

        response = self._client.post(
            f"/sdk/v1/cots/connections/{connection_id}/pull/",
            json=payload,
        )
        return response

    def evaluate(
        self,
        connection_id: str,
        categories: Optional[list[str]] = None,
        guardrail_set_id: Optional[str] = None,
        data_pull_id: Optional[str] = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Trigger a COTS bias evaluation.

        Args:
            connection_id: Connection UUID.
            categories: Bias categories to evaluate. Defaults to all.
                Options: "hiring_fairness", "promotion_equity",
                "termination_fairness", "compensation_equity",
                "data_scope_compliance", "decision_explainability",
                "intersectional_fairness", "human_oversight_adequacy"
            guardrail_set_id: Optional guardrail set to evaluate against.
            data_pull_id: Optional specific data pull to evaluate. Defaults to latest.
            **kwargs: Additional evaluation parameters.

        Returns:
            Evaluation run details including ID and status.

        Example:
            >>> eval_run = client.cots.evaluate(
            ...     connection_id="conn-123",
            ...     categories=["hiring_fairness", "intersectional_fairness"],
            ...     guardrail_set_id="gs-456",
            ... )
            >>> print(f"Evaluation {eval_run['id']} started")
        """
        payload: dict[str, Any] = {"connection_id": connection_id}
        if categories is not None:
            payload["categories"] = categories
        if guardrail_set_id is not None:
            payload["guardrail_set_id"] = guardrail_set_id
        if data_pull_id is not None:
            payload["data_pull_id"] = data_pull_id
        payload.update(kwargs)

        response = self._client.post("/sdk/v1/evaluate/cots/", json=payload)
        return response
