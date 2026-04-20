"""
Tests for the Galileo integration endpoint.

All tests mock HTTP calls to /sdk/v1/galileo/ endpoints.
"""

from unittest.mock import patch

import pytest

import trustmodel
from trustmodel.endpoints.galileo import GalileoEndpoint
from trustmodel.models.galileo import (
    GalileoConnection,
    GalileoEvaluation,
    GalileoKeyValidation,
    GalileoProject,
)


class TestGalileoEndpoint:
    """Test the GalileoEndpoint class."""

    @pytest.fixture
    def client(self):
        """Create a test client."""
        return trustmodel.TrustModelClient(api_key="tm-test-key")

    @pytest.fixture
    def mock_connection_response(self):
        return {
            "id": "conn-uuid-123",
            "status": "active",
            "console_url": "https://app.galileo.ai",
            "created_at": "2026-04-20T12:00:00Z",
        }

    @pytest.fixture
    def mock_evaluate_response(self):
        return {
            "evaluation_run_id": 42,
            "status": "processing",
            "message": "Galileo traces are being pulled and evaluation will start automatically.",
            "trace_pull_id": "pull-uuid-456",
        }

    @pytest.fixture
    def mock_projects_response(self):
        return {
            "projects": [
                {"id": "proj-1", "name": "Simple Chatbot"},
                {"id": "proj-2", "name": "RAG Agent"},
            ]
        }

    @pytest.fixture
    def mock_validate_response(self):
        return {
            "valid": True,
            "project_count": 5,
        }

    # ------------------------------------------------------------------ #
    # Client integration
    # ------------------------------------------------------------------ #

    def test_galileo_endpoint_on_client(self, client):
        """Test that the galileo endpoint is properly initialized on the client."""
        assert hasattr(client, "galileo")
        assert isinstance(client.galileo, GalileoEndpoint)

    # ------------------------------------------------------------------ #
    # create_connection()
    # ------------------------------------------------------------------ #

    def test_create_connection(self, client, mock_connection_response):
        """Test creating a Galileo connection."""
        with patch.object(client, "post", return_value=mock_connection_response) as mock_post:
            conn = client.galileo.create_connection(galileo_api_key="gal-key-123")

            mock_post.assert_called_once_with(
                "/sdk/v1/galileo/connections/",
                data={
                    "galileo_api_key": "gal-key-123",
                    "console_url": "https://app.galileo.ai",
                },
            )
            assert isinstance(conn, GalileoConnection)
            assert conn.id == "conn-uuid-123"
            assert conn.status == "active"
            assert conn.console_url == "https://app.galileo.ai"

    def test_create_connection_custom_url(self, client, mock_connection_response):
        """Test creating a connection with a custom console URL."""
        with patch.object(client, "post", return_value=mock_connection_response) as mock_post:
            client.galileo.create_connection(
                galileo_api_key="gal-key-123",
                console_url="https://custom.galileo.ai",
            )

            call_data = mock_post.call_args[1]["data"]
            assert call_data["console_url"] == "https://custom.galileo.ai"

    # ------------------------------------------------------------------ #
    # list_connections()
    # ------------------------------------------------------------------ #

    def test_list_connections(self, client, mock_connection_response):
        """Test listing connections."""
        with patch.object(
            client, "get", return_value={"results": [mock_connection_response]}
        ) as mock_get:
            connections = client.galileo.list_connections()

            mock_get.assert_called_once_with("/sdk/v1/galileo/connections/")
            assert len(connections) == 1
            assert isinstance(connections[0], GalileoConnection)
            assert connections[0].id == "conn-uuid-123"

    def test_list_connections_empty(self, client):
        """Test listing when no connections exist."""
        with patch.object(client, "get", return_value={"results": []}):
            connections = client.galileo.list_connections()
            assert connections == []

    # ------------------------------------------------------------------ #
    # delete_connection()
    # ------------------------------------------------------------------ #

    def test_delete_connection(self, client):
        """Test deleting a connection."""
        with patch.object(client, "delete", return_value={}) as mock_delete:
            client.galileo.delete_connection("conn-uuid-123")

            mock_delete.assert_called_once_with("/sdk/v1/galileo/connections/conn-uuid-123/")

    # ------------------------------------------------------------------ #
    # validate_key()
    # ------------------------------------------------------------------ #

    def test_validate_key_valid(self, client, mock_validate_response):
        """Test validating a valid Galileo API key."""
        with patch.object(client, "post", return_value=mock_validate_response) as mock_post:
            result = client.galileo.validate_key(galileo_api_key="gal-key-123")

            mock_post.assert_called_once_with(
                "/sdk/v1/galileo/validate-key/",
                data={
                    "galileo_api_key": "gal-key-123",
                    "console_url": "https://app.galileo.ai",
                },
            )
            assert isinstance(result, GalileoKeyValidation)
            assert result.valid is True
            assert result.project_count == 5

    def test_validate_key_invalid(self, client):
        """Test validating an invalid Galileo API key."""
        with patch.object(
            client, "post", return_value={"valid": False, "error": "Invalid API key"}
        ):
            result = client.galileo.validate_key(galileo_api_key="bad-key")

            assert result.valid is False
            assert result.error == "Invalid API key"

    # ------------------------------------------------------------------ #
    # list_projects()
    # ------------------------------------------------------------------ #

    def test_list_projects_with_api_key(self, client, mock_projects_response):
        """Test listing projects with a Galileo API key."""
        with patch.object(client, "post", return_value=mock_projects_response) as mock_post:
            projects = client.galileo.list_projects(galileo_api_key="gal-key-123")

            mock_post.assert_called_once_with(
                "/sdk/v1/galileo/projects/",
                data={
                    "galileo_api_key": "gal-key-123",
                    "console_url": "https://app.galileo.ai",
                },
            )
            assert len(projects) == 2
            assert isinstance(projects[0], GalileoProject)
            assert projects[0].name == "Simple Chatbot"
            assert projects[1].name == "RAG Agent"

    def test_list_projects_with_connection_id(self, client, mock_projects_response):
        """Test listing projects with a connection ID."""
        with patch.object(client, "post", return_value=mock_projects_response) as mock_post:
            projects = client.galileo.list_projects(connection_id="conn-uuid-123")

            call_data = mock_post.call_args[1]["data"]
            assert call_data["connection_id"] == "conn-uuid-123"
            assert "galileo_api_key" not in call_data
            assert len(projects) == 2

    def test_list_projects_no_credentials(self, client):
        """Test that ValueError is raised when no credentials provided."""
        with pytest.raises(ValueError, match="Either galileo_api_key or connection_id"):
            client.galileo.list_projects()

    # ------------------------------------------------------------------ #
    # evaluate()
    # ------------------------------------------------------------------ #

    def test_evaluate_with_connection_id(self, client, mock_evaluate_response):
        """Test starting an evaluation with a connection ID."""
        with patch.object(client, "post", return_value=mock_evaluate_response) as mock_post:
            result = client.galileo.evaluate(
                connection_id="conn-uuid-123",
                project_name="Simple Chatbot",
                goal="Answer user questions accurately",
                name="Galileo Trace Eval",
            )

            mock_post.assert_called_once_with(
                "/sdk/v1/galileo/evaluate/",
                data={
                    "connection_id": "conn-uuid-123",
                    "project_name": "Simple Chatbot",
                    "goal": "Answer user questions accurately",
                    "name": "Galileo Trace Eval",
                    "agent_framework": "galileo",
                },
            )
            assert isinstance(result, GalileoEvaluation)
            assert result.evaluation_run_id == 42
            assert result.status == "processing"
            assert result.trace_pull_id == "pull-uuid-456"

    def test_evaluate_with_api_key(self, client, mock_evaluate_response):
        """Test starting an evaluation with a direct API key."""
        with patch.object(client, "post", return_value=mock_evaluate_response) as mock_post:
            result = client.galileo.evaluate(
                galileo_api_key="gal-key-123",
                project_name="Simple Chatbot",
                goal="Answer user questions accurately",
                name="Galileo Trace Eval",
            )

            call_data = mock_post.call_args[1]["data"]
            assert call_data["galileo_api_key"] == "gal-key-123"
            assert call_data["console_url"] == "https://app.galileo.ai"
            assert result.evaluation_run_id == 42

    def test_evaluate_with_all_params(self, client, mock_evaluate_response):
        """Test evaluate with all optional parameters."""
        with patch.object(client, "post", return_value=mock_evaluate_response) as mock_post:
            result = client.galileo.evaluate(
                connection_id="conn-uuid-123",
                project_name="Simple Chatbot",
                goal="Answer user questions accurately",
                name="Galileo Trace Eval",
                log_stream_name="production",
                agent_framework="galileo",
                agent_model="gpt-4",
                console_url="https://custom.galileo.ai",
                expected_outcome="Accurate answers",
                actual_outcome="Mostly accurate",
                goal_achieved=True,
            )

            call_data = mock_post.call_args[1]["data"]
            assert call_data["connection_id"] == "conn-uuid-123"
            assert call_data["project_name"] == "Simple Chatbot"
            assert call_data["log_stream_name"] == "production"
            assert call_data["agent_model"] == "gpt-4"
            assert call_data["expected_outcome"] == "Accurate answers"
            assert call_data["actual_outcome"] == "Mostly accurate"
            assert call_data["goal_achieved"] is True
            assert result.evaluation_run_id == 42

    def test_evaluate_minimal_params(self, client, mock_evaluate_response):
        """Test evaluate with only required parameters."""
        with patch.object(client, "post", return_value=mock_evaluate_response) as mock_post:
            result = client.galileo.evaluate(
                galileo_api_key="gal-key-123",
                project_name="Simple Chatbot",
                goal="test goal",
                name="test eval",
            )

            call_data = mock_post.call_args[1]["data"]
            assert "agent_model" not in call_data
            assert "expected_outcome" not in call_data
            assert "actual_outcome" not in call_data
            assert "goal_achieved" not in call_data
            assert "log_stream_name" not in call_data
            assert result.evaluation_run_id == 42

    def test_evaluate_no_credentials(self, client):
        """Test that ValueError is raised when no credentials provided."""
        with pytest.raises(ValueError, match="Either galileo_api_key or connection_id"):
            client.galileo.evaluate(
                project_name="Simple Chatbot",
                goal="test",
                name="test",
            )
