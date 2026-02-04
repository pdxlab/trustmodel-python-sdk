"""
Tests for the main TrustModelClient class.
"""

from unittest.mock import Mock, patch

import pytest

import trustmodel
from trustmodel.exceptions import (
    APIError,
    AuthenticationError,
    ConnectionValidationError,
    InsufficientCreditsError,
    ValidationError,
)


class TestTrustModelClient:
    """Test the main TrustModelClient class."""

    def test_client_initialization(self):
        """Test client initializes correctly with valid API key."""
        client = trustmodel.TrustModelClient(api_key="tm-test-key_12345")
        assert client._api_key == "tm-test-key_12345"
        assert client._base_url == "https://api.trustmodel.ai"
        assert client._timeout == 60

    def test_client_initialization_custom_params(self):
        """Test client with custom parameters."""
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key",
            base_url="https://staging.trustmodel.ai",
            timeout=120,
            max_retries=5,
        )
        assert client._base_url == "https://staging.trustmodel.ai"
        assert client._timeout == 120

    def test_client_invalid_api_key(self):
        """Test client raises ValidationError for invalid API key."""
        with pytest.raises(ValidationError):
            trustmodel.TrustModelClient(api_key="invalid_key")

        with pytest.raises(ValidationError):
            trustmodel.TrustModelClient(api_key="")

    def test_client_has_endpoint_handlers(self):
        """Test client has all endpoint handlers."""
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert hasattr(client, "models")
        assert hasattr(client, "evaluations")
        assert hasattr(client, "credits")
        assert hasattr(client, "config")

    def test_context_manager(self):
        """Test client works as context manager."""
        with trustmodel.TrustModelClient(api_key="tm-test-key") as client:
            assert client._api_key == "tm-test-key"
        # Should not raise any errors when exiting context

    @patch("trustmodel.client.requests.Session.request")
    def test_successful_request(self, mock_request):
        """Test successful API request."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"test": "data"}
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        result = client.get("/test")

        assert result == {"test": "data"}
        mock_request.assert_called_once()

    @patch("trustmodel.client.requests.Session.request")
    def test_authentication_error(self, mock_request):
        """Test authentication error handling."""
        mock_response = Mock()
        mock_response.status_code = 401
        mock_response.json.return_value = {"detail": "Invalid API key"}
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")

        with pytest.raises(AuthenticationError) as exc_info:
            client.get("/test")

        assert "Invalid API key" in str(exc_info.value)

    @patch("trustmodel.client.requests.Session.request")
    def test_insufficient_credits_error(self, mock_request):
        """Test insufficient credits error handling."""
        mock_response = Mock()
        mock_response.status_code = 402
        mock_response.json.return_value = {
            "detail": "Insufficient credits",
            "code": "insufficient_credits",
            "credits_required": 5,
            "credits_remaining": 2,
        }
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")

        with pytest.raises(InsufficientCreditsError) as exc_info:
            client.post("/test")

        error = exc_info.value
        assert error.credits_required == 5
        assert error.credits_remaining == 2
        assert error.status_code == 402

    @patch("trustmodel.client.requests.Session.request")
    def test_connection_validation_error(self, mock_request):
        """Test connection validation error handling for BYOK/custom endpoints."""
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.json.return_value = {
            "detail": "Connection validation failed: Authentication failed. Please check your API key.",
            "code": "connection_validation_failed",
            "validation_details": {
                "is_valid": False,
                "message": "Authentication failed. Please check your API key.",
                "details": {
                    "status_code": 401,
                    "vendor": "OpenAI",
                    "model": "gpt-4o",
                },
            },
        }
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")

        with pytest.raises(ConnectionValidationError) as exc_info:
            client.post("/sdk/v1/evaluate/")

        error = exc_info.value
        assert error.status_code == 400
        assert error.error_code == "connection_validation_failed"
        assert error.validation_details["is_valid"] is False
        assert error.validation_details["details"]["vendor"] == "OpenAI"
        assert error.validation_details["details"]["status_code"] == 401

    @patch("trustmodel.client.requests.Session.request")
    def test_api_error(self, mock_request):
        """Test general API error handling."""
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.json.return_value = {"detail": "Bad request", "code": "validation_error"}
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")

        with pytest.raises(APIError) as exc_info:
            client.post("/test")

        error = exc_info.value
        assert error.status_code == 400
        assert error.error_code == "validation_error"

    @patch("trustmodel.client.requests.Session.request")
    def test_server_error(self, mock_request):
        """Test server error handling."""
        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.json.return_value = {"detail": "Internal server error"}
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")

        with pytest.raises(APIError) as exc_info:
            client.get("/test")

        error = exc_info.value
        assert error.status_code == 500
        assert "Server error" in error.message

    def test_session_headers(self):
        """Test that session has correct headers."""
        client = trustmodel.TrustModelClient(api_key="tm-test-key")

        headers = client._session.headers
        assert headers["Authorization"] == "Bearer tm-test-key"
        assert headers["Content-Type"] == "application/json"
        assert headers["Accept"] == "application/json"
        assert "trustmodel-python-sdk" in headers["User-Agent"]
