"""
Shared pytest configuration and fixtures.
"""

from unittest.mock import Mock

import pytest


@pytest.fixture
def mock_response():
    """Create a mock HTTP response."""

    def _mock_response(status_code=200, json_data=None):
        mock_resp = Mock()
        mock_resp.status_code = status_code
        mock_resp.json.return_value = json_data or {}
        return mock_resp

    return _mock_response


@pytest.fixture
def sample_model():
    """Sample model data for testing."""
    return {
        "name": "GPT-4",
        "model_identifier": "gpt-4",
        "vendor_identifier": "openai",
        "available_via_trust_model_key": True,
        "available_via_byok": True,
    }


@pytest.fixture
def sample_evaluation():
    """Sample evaluation data for testing."""
    return {
        "id": 123,
        "status": "processing",
        "model_identifier": "gpt-4",
        "vendor_identifier": "openai",
        "model_config_name": "Test Evaluation",
        "application_type": "generic",
        "user_personas": ["external-customer"],
        "completion_percentage": 0,
        "overall_score": None,
        "scores": [],
        "categories": ["safety"],
        "created_at": "2024-01-01T00:00:00Z",
    }


@pytest.fixture
def sample_credits():
    """Sample credits data for testing."""
    return {
        "api_key_name": "Test Key",
        "api_key_display": "tm-test...1234",
        "credit_limit": 1000,
        "credits_used": 250,
        "credits_remaining": 750,
        "status": "active",
    }
