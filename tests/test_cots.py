"""Tests for COTS endpoint."""

import json
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from trustmodel.client import TrustModelClient
from trustmodel.endpoints.cots import COTSEndpoint


@pytest.fixture
def mock_client():
    client = MagicMock(spec=TrustModelClient)
    client._api_key = "tm-test-key_12345"
    client._base_url = "https://api.trustmodel.ai"
    return client


@pytest.fixture
def cots_endpoint(mock_client):
    return COTSEndpoint(mock_client)


class TestCOTSEndpoint:
    def test_list_platforms(self, cots_endpoint, mock_client):
        mock_client.get.return_value = [
            {"name": "Workday", "slug": "workday", "connector_type": "workday"},
            {"name": "Eightfold.ai", "slug": "eightfold", "connector_type": "eightfold"},
        ]
        result = cots_endpoint.list_platforms()
        mock_client.get.assert_called_once_with("/sdk/v1/cots/platforms/")
        assert len(result) == 2
        assert result[0]["slug"] == "workday"

    def test_create_connection(self, cots_endpoint, mock_client):
        mock_client.post.return_value = {
            "id": "conn-123",
            "status": "pending",
            "connection_mode": "upload",
        }
        result = cots_endpoint.create_connection(
            platform_slug="workday",
            connection_mode="upload",
        )
        mock_client.post.assert_called_once_with(
            "/sdk/v1/cots/connections/",
            json={"platform_slug": "workday", "connection_mode": "upload"},
        )
        assert result["id"] == "conn-123"

    def test_create_connection_with_config(self, cots_endpoint, mock_client):
        mock_client.post.return_value = {"id": "conn-456", "status": "pending"}
        result = cots_endpoint.create_connection(
            platform_slug="eightfold",
            connection_mode="byok",
            connection_config={"api_key": "ef-key-123", "endpoint": "https://api.eightfold.ai"},
        )
        call_args = mock_client.post.call_args
        assert call_args[1]["json"]["connection_config"]["api_key"] == "ef-key-123"

    def test_list_connections(self, cots_endpoint, mock_client):
        mock_client.get.return_value = [{"id": "conn-1"}, {"id": "conn-2"}]
        result = cots_endpoint.list_connections()
        mock_client.get.assert_called_once_with("/sdk/v1/cots/connections/")
        assert len(result) == 2

    def test_get_connection(self, cots_endpoint, mock_client):
        mock_client.get.return_value = {"id": "conn-123", "status": "connected"}
        result = cots_endpoint.get_connection("conn-123")
        mock_client.get.assert_called_once_with("/sdk/v1/cots/connections/conn-123/")

    def test_validate_connection(self, cots_endpoint, mock_client):
        mock_client.post.return_value = {"status": "connected"}
        result = cots_endpoint.validate_connection("conn-123")
        mock_client.post.assert_called_once_with(
            "/sdk/v1/cots/connections/conn-123/validate/"
        )
        assert result["status"] == "connected"

    def test_upload_data(self, cots_endpoint, mock_client):
        mock_client.post.return_value = {"record_count": 500, "status": "completed"}
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False, mode="w") as f:
            f.write("candidate_id,decision,gender\n1,hired,M\n2,rejected,F\n")
            f.flush()
            result = cots_endpoint.upload_data(
                connection_id="conn-123",
                file_path=f.name,
                data_type="hiring_decisions",
            )
        assert mock_client.post.called
        assert result["record_count"] == 500

    def test_upload_data_file_not_found(self, cots_endpoint):
        with pytest.raises(FileNotFoundError):
            cots_endpoint.upload_data("conn-123", "/nonexistent/file.csv")

    def test_pull_data(self, cots_endpoint, mock_client):
        mock_client.post.return_value = {"pull_id": "pull-789", "status": "pending"}
        result = cots_endpoint.pull_data("conn-123", data_type="hiring_decisions")
        mock_client.post.assert_called_once_with(
            "/sdk/v1/cots/connections/conn-123/pull/",
            json={"data_type": "hiring_decisions"},
        )

    def test_evaluate(self, cots_endpoint, mock_client):
        mock_client.post.return_value = {"evaluation_id": "eval-100", "status": "running"}
        result = cots_endpoint.evaluate(
            connection_id="conn-123",
            categories=["hiring_fairness", "intersectional_fairness"],
            guardrail_set_id="gs-456",
        )
        call_args = mock_client.post.call_args
        assert call_args[1]["json"]["categories"] == ["hiring_fairness", "intersectional_fairness"]
        assert call_args[1]["json"]["guardrail_set_id"] == "gs-456"


class TestClientMountsCOTS:
    def test_client_has_cots_endpoint(self):
        with patch("trustmodel.client.requests.Session"):
            client = TrustModelClient(api_key="tm-test-key_12345")
            assert hasattr(client, "cots")
            assert isinstance(client.cots, COTSEndpoint)
