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

    # ─── TRUS-1556 P4a: X-Organization-ID header ──────────────────────────

    def test_organization_id_header_from_ctor(self):
        """Explicit ``organization_id=`` sets the session header (P4a)."""
        org_id = "8f0e579b-1234-5678-9abc-def012345678"
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key",
            organization_id=org_id,
        )
        assert client._session.headers["X-Organization-ID"] == org_id
        assert client._organization_id == org_id

    def test_organization_id_header_from_env(self, monkeypatch):
        """``TRUSTMODEL_ORGANIZATION_ID`` env var sets the header when ctor arg absent (P4a)."""
        org_id = "62246e88-abcd-1234-5678-9abcdef01234"
        monkeypatch.setenv("TRUSTMODEL_ORGANIZATION_ID", org_id)
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert client._session.headers["X-Organization-ID"] == org_id

    def test_organization_id_ctor_wins_over_env(self, monkeypatch):
        """Explicit ctor arg beats env var (P4a — explicit config always wins)."""
        monkeypatch.setenv("TRUSTMODEL_ORGANIZATION_ID", "env-org-id")
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key",
            organization_id="ctor-org-id",
        )
        assert client._session.headers["X-Organization-ID"] == "ctor-org-id"

    def test_no_org_id_no_header(self):
        """No org id supplied → no header set (backwards-compat for non-org callers)."""
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert "X-Organization-ID" not in client._session.headers
        assert client._organization_id is None

    # ─── TRUS-1556 P4b: array-response handling in _handle_response ───────

    @patch("trustmodel.client.requests.Session.request")
    def test_array_response_returns_list(self, mock_request):
        """Array-returning endpoints (like /frameworks/) yield a ``list`` — not ``dict()``-coerced.

        Regression test for P4b: previously ``return dict(response_data)`` raised
        ``ValueError`` on any list body because ``dict([...])`` expects 2-tuples.
        """
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = [
            {"slug": "hipaa", "name": "HIPAA"},
            {"slug": "onc-health-it", "name": "ONC Health IT"},
        ]
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        result = client.get("/api/agent-evaluation/frameworks/")

        assert isinstance(result, list)
        assert len(result) == 2
        assert result[0]["slug"] == "hipaa"

    @patch("trustmodel.client.requests.Session.request")
    def test_dict_response_still_returns_dict(self, mock_request):
        """Dict-returning endpoints unchanged after P4b fix."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"agent_id": "abc", "score": 81}
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        result = client.get("/api/agents/abc/")

        assert isinstance(result, dict)
        assert result["agent_id"] == "abc"

    @patch("trustmodel.client.requests.Session.request")
    def test_primitive_response_wrapped(self, mock_request):
        """Bare JSON primitives get wrapped in ``{"data": ...}`` for stable ``.get()`` access."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = True
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        result = client.get("/api/health/")

        assert result == {"data": True}

    @patch("trustmodel.client.requests.Session.request")
    def test_error_with_list_body_still_raises(self, mock_request):
        """A non-dict error body (edge case — server contract says dict, but be robust)
        should still raise APIError, not AttributeError from ``.get()`` on a list."""
        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.json.return_value = ["some", "list", "response"]
        mock_request.return_value = mock_response

        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.raises(APIError):
            client.get("/api/broken/")
