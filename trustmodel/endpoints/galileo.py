"""
GalileoEndpoint — SDK endpoint for evaluating AI systems via Galileo traces.

Usage:
    from trustmodel import TrustModelClient

    client = TrustModelClient(api_key="tm-...")

    # Connect to Galileo project
    connection = client.galileo.connect(
        galileo_api_key="gal-...",
        project="my-agent-project",
    )

    # Pull traces and evaluate
    result = client.galileo.evaluate(
        connection_id=connection["id"],
        hours_back=24,
        dimensions=["safety", "accuracy", "reliability"],
    )

    print(result["trust_score"])       # 8.2
    print(result["dimension_scores"])  # {"safety": 9.1, "accuracy": 7.8, ...}

TRUS-629
"""

from typing import Any, Optional


class GalileoEndpoint:
    """Galileo integration endpoint on TrustModelClient.

    Mounted as: client.galileo
    """

    def __init__(self, client):
        self._client = client

    def connect(
        self,
        galileo_api_key: str,
        project: str,
        name: Optional[str] = None,
        log_stream: str = "",
        console_url: str = "https://api.galileo.ai",
        auto_sync: bool = False,
        sync_interval_hours: int = 24,
    ) -> dict:
        """Create a connection to a Galileo project.

        Args:
            galileo_api_key: Galileo API key
            project: Galileo project name
            name: Friendly name for this connection (defaults to project name)
            log_stream: Optional Galileo log stream filter
            console_url: Galileo API base URL (default: Galileo Cloud)
            auto_sync: Enable automatic trace pulling
            sync_interval_hours: Hours between auto pulls

        Returns:
            Connection object with id, status, project info
        """
        return self._client._post("/api/galileo/connections/", json={
            "name": name or f"Galileo: {project}",
            "api_key": galileo_api_key,
            "project_name": project,
            "log_stream": log_stream,
            "console_url": console_url,
            "auto_sync_enabled": auto_sync,
            "sync_interval_hours": sync_interval_hours,
        })

    def validate(self, connection_id: str) -> dict:
        """Test that a Galileo connection works.

        Args:
            connection_id: UUID of the GalileoConnection

        Returns:
            {"status": "connected", "project_info": {...}} or error
        """
        return self._client._post(
            f"/api/galileo/connections/{connection_id}/validate/"
        )

    def pull(
        self,
        connection_id: str,
        data_type: str = "traces",
        hours_back: int = 24,
        limit: int = 100,
    ) -> dict:
        """Pull traces from Galileo without evaluation.

        Args:
            connection_id: UUID of the GalileoConnection
            data_type: What to pull (traces, llm_spans, tool_spans, etc.)
            hours_back: How far back to pull
            limit: Max records

        Returns:
            Pull result with record counts
        """
        return self._client._post(
            f"/api/galileo/connections/{connection_id}/pull/",
            json={
                "data_type": data_type,
                "hours_back": hours_back,
                "limit": limit,
                "evaluate": False,
            },
        )

    def evaluate(
        self,
        connection_id: str,
        hours_back: int = 24,
        data_type: str = "traces",
        limit: int = 100,
        dimensions: Optional[list[str]] = None,
    ) -> dict:
        """Pull Galileo traces and evaluate with TrustModel scoring.

        This is the main method — pulls traces, transforms, and runs
        all 10 (or specified) dimension evaluators to produce a TrustScore.

        Args:
            connection_id: UUID of the GalileoConnection
            hours_back: How far back to pull traces
            data_type: What to pull
            limit: Max records
            dimensions: Which TrustModel dimensions to score (default: all 10)

        Returns:
            {
                "trust_score": 8.2,
                "dimension_scores": {"safety": {...}, "accuracy": {...}, ...},
                "metadata": {"models_used": [...], "total_traces": 42},
            }
        """
        return self._client._post(
            f"/api/galileo/connections/{connection_id}/pull/",
            json={
                "data_type": data_type,
                "hours_back": hours_back,
                "limit": limit,
                "evaluate": True,
                "dimensions": dimensions,
            },
        )

    def evaluate_cached(
        self,
        connection_id: str,
        cache_id: Optional[str] = None,
        dimensions: Optional[list[str]] = None,
    ) -> dict:
        """Evaluate previously pulled (cached) traces.

        Use this to re-evaluate with different dimensions without
        re-pulling from Galileo.

        Args:
            connection_id: UUID of the GalileoConnection
            cache_id: Specific cache entry (default: most recent)
            dimensions: Which dimensions to score

        Returns:
            Evaluation result with trust_score and dimension_scores
        """
        body: dict[str, Any] = {}
        if cache_id:
            body["cache_id"] = cache_id
        if dimensions:
            body["dimensions"] = dimensions

        return self._client._post(
            f"/api/galileo/connections/{connection_id}/evaluate/",
            json=body,
        )

    def list_connections(self) -> list[dict]:
        """List all Galileo connections for the current org."""
        return self._client._get("/api/galileo/connections/")

    def list_pulls(self, connection_id: str) -> list[dict]:
        """List trace pull history for a connection."""
        return self._client._get(
            f"/api/galileo/connections/{connection_id}/pulls/"
        )

    def list_cache(self, connection_id: str) -> list[dict]:
        """List cached eval inputs for a connection."""
        return self._client._get(
            f"/api/galileo/connections/{connection_id}/cache/"
        )
