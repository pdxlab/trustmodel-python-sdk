"""
GalileoEndpoint — thin API wrapper for the TrustModel Galileo integration.

All heavy lifting (trace pulling, transformation) now happens server-side.
The SDK just calls /sdk/v1/galileo/ endpoints.

Usage:
    from trustmodel import TrustModelClient

    client = TrustModelClient(api_key="tm-...")

    # Save a Galileo connection
    conn = client.galileo.create_connection(galileo_api_key="your-key")

    # List projects
    projects = client.galileo.list_projects(connection_id=conn.id)

    # Run evaluation
    result = client.galileo.evaluate(
        connection_id=conn.id,
        project_name="Simple Chatbot",
        goal="Answer user questions accurately",
        name="Galileo Trace Eval",
    )
    print(result.evaluation_run_id)

TRUS-644
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from ..models.galileo import (
    GalileoConnection,
    GalileoEvaluation,
    GalileoKeyValidation,
    GalileoProject,
)

if TYPE_CHECKING:
    from ..client import TrustModelClient

logger = logging.getLogger(__name__)

SDK_GALILEO_PREFIX = "/sdk/v1/galileo"


class GalileoEndpoint:
    """Galileo integration — thin wrapper around /sdk/v1/galileo/ APIs.

    All trace pulling and transformation happens server-side.
    The SDK provides a convenient interface for managing connections,
    listing projects, and triggering evaluations.

    Mounted as: client.galileo
    """

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client

    # ------------------------------------------------------------------ #
    # Connections
    # ------------------------------------------------------------------ #

    def create_connection(
        self,
        galileo_api_key: str,
        console_url: str = "https://app.galileo.ai",
    ) -> GalileoConnection:
        """Save and validate a Galileo API key as a connection.

        The backend validates the key by attempting to list Galileo projects.
        If valid, it creates an encrypted connection for the organization.

        Args:
            galileo_api_key: Galileo API key.
            console_url: Galileo console URL.

        Returns:
            The created GalileoConnection.

        Raises:
            APIError: If the key is invalid or another error occurs.
        """
        response = self._client.post(
            f"{SDK_GALILEO_PREFIX}/connections/",
            data={
                "galileo_api_key": galileo_api_key,
                "console_url": console_url,
            },
        )
        return GalileoConnection(**response)

    def list_connections(self) -> List[GalileoConnection]:
        """List all Galileo connections for the organization.

        Returns:
            List of GalileoConnection objects.
        """
        response = self._client.get(f"{SDK_GALILEO_PREFIX}/connections/")
        items = response.get("results", response.get("connections", []))
        if isinstance(items, list):
            return [GalileoConnection(**item) for item in items]
        return []

    def delete_connection(self, connection_id: str) -> None:
        """Remove a Galileo connection.

        Args:
            connection_id: UUID of the connection to delete.
        """
        self._client.delete(f"{SDK_GALILEO_PREFIX}/connections/{connection_id}/")

    # ------------------------------------------------------------------ #
    # Key validation
    # ------------------------------------------------------------------ #

    def validate_key(
        self,
        galileo_api_key: str,
        console_url: str = "https://app.galileo.ai",
    ) -> GalileoKeyValidation:
        """Validate a Galileo API key without saving it.

        Args:
            galileo_api_key: Galileo API key to validate.
            console_url: Galileo console URL.

        Returns:
            GalileoKeyValidation with valid flag and project count.
        """
        response = self._client.post(
            f"{SDK_GALILEO_PREFIX}/validate-key/",
            data={
                "galileo_api_key": galileo_api_key,
                "console_url": console_url,
            },
        )
        return GalileoKeyValidation(**response)

    # ------------------------------------------------------------------ #
    # Projects
    # ------------------------------------------------------------------ #

    def list_projects(
        self,
        galileo_api_key: Optional[str] = None,
        connection_id: Optional[str] = None,
        console_url: str = "https://app.galileo.ai",
    ) -> List[GalileoProject]:
        """List Galileo projects.

        Provide either ``galileo_api_key`` or ``connection_id``.

        Args:
            galileo_api_key: Galileo API key (used directly).
            connection_id: UUID of a saved connection.
            console_url: Galileo console URL (used with galileo_api_key).

        Returns:
            List of GalileoProject objects.

        Raises:
            ValueError: If neither galileo_api_key nor connection_id is provided.
            APIError: If the key is invalid or another error occurs.
        """
        if not galileo_api_key and not connection_id:
            raise ValueError("Either galileo_api_key or connection_id is required")

        data: Dict[str, Any] = {}
        if galileo_api_key:
            data["galileo_api_key"] = galileo_api_key
            data["console_url"] = console_url
        if connection_id:
            data["connection_id"] = connection_id

        response = self._client.post(
            f"{SDK_GALILEO_PREFIX}/projects/",
            data=data,
        )
        projects = response.get("projects", [])
        return [GalileoProject(**p) for p in projects]

    # ------------------------------------------------------------------ #
    # Evaluate
    # ------------------------------------------------------------------ #

    def evaluate(
        self,
        project_name: str,
        goal: str,
        name: str,
        galileo_api_key: Optional[str] = None,
        connection_id: Optional[str] = None,
        log_stream_name: Optional[str] = None,
        agent_framework: str = "galileo",
        agent_model: Optional[str] = None,
        console_url: str = "https://app.galileo.ai",
        expected_outcome: Optional[str] = None,
        actual_outcome: Optional[str] = None,
        goal_achieved: Optional[bool] = None,
    ) -> GalileoEvaluation:
        """Pull traces from Galileo and start a TrustModel agentic evaluation.

        Provide either ``galileo_api_key`` or ``connection_id``. If
        ``galileo_api_key`` is provided without ``connection_id``, the backend
        creates a transient connection or uses an existing one.

        The backend handles trace pulling, transformation, credit consumption,
        and triggering the evaluation Cloud Run job.

        Args:
            project_name: Galileo project name.
            goal: The goal the agent was trying to achieve.
            name: A descriptive name for this evaluation.
            galileo_api_key: Galileo API key (used directly).
            connection_id: UUID of a saved connection.
            log_stream_name: Log stream name (default: first available).
            agent_framework: Agent framework identifier (default: "galileo").
            agent_model: The model powering the agent.
            console_url: Galileo console URL.
            expected_outcome: Description of expected outcome.
            actual_outcome: Description of actual outcome.
            goal_achieved: Whether the agent achieved its goal.

        Returns:
            GalileoEvaluation with evaluation_run_id and status.

        Raises:
            ValueError: If neither galileo_api_key nor connection_id is provided.
            InsufficientCreditsError: If the account lacks sufficient credits.
            APIError: For other API errors.
        """
        if not galileo_api_key and not connection_id:
            raise ValueError("Either galileo_api_key or connection_id is required")

        data: Dict[str, Any] = {
            "project_name": project_name,
            "goal": goal,
            "name": name,
            "agent_framework": agent_framework,
        }

        if galileo_api_key:
            data["galileo_api_key"] = galileo_api_key
            data["console_url"] = console_url
        if connection_id:
            data["connection_id"] = connection_id
        if log_stream_name:
            data["log_stream_name"] = log_stream_name
        if agent_model is not None:
            data["agent_model"] = agent_model
        if expected_outcome is not None:
            data["expected_outcome"] = expected_outcome
        if actual_outcome is not None:
            data["actual_outcome"] = actual_outcome
        if goal_achieved is not None:
            data["goal_achieved"] = goal_achieved

        response = self._client.post(
            f"{SDK_GALILEO_PREFIX}/evaluate/",
            data=data,
        )
        return GalileoEvaluation(**response)
