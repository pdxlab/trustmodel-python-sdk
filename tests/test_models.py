"""
Tests for the models endpoint wrapper.
"""

from unittest.mock import Mock, patch

import pytest

import trustmodel
from trustmodel.exceptions import ModelNotFoundError


class TestModelsEndpoint:
    """Test the ModelsEndpoint class."""

    @pytest.fixture
    def client(self):
        """Create a test client."""
        return trustmodel.TrustModelClient(api_key="tm_test_key")

    @pytest.fixture
    def mock_models_response(self):
        """Mock response for models list endpoint."""
        return {
            "models": [
                {
                    "name": "GPT-4",
                    "model_identifier": "gpt-4",
                    "vendor_identifier": "openai",
                    "available_via_trust_model_key": True,
                    "available_via_byok": True,
                },
                {
                    "name": "Claude 3 Sonnet",
                    "model_identifier": "claude-3-sonnet-20240229",
                    "vendor_identifier": "anthropic",
                    "available_via_trust_model_key": True,
                    "available_via_byok": False,
                },
            ],
            "api_key_sources": {
                "trust_model_key_available": True,
                "byok_vendors": ["openai"],
                "total_byok_vendors": 1,
            },
        }

    def test_list_models(self, client, mock_models_response):
        """Test listing available models."""
        with patch.object(client, "get", return_value=mock_models_response) as mock_get:
            models, api_sources = client.models.list()

            mock_get.assert_called_once_with("/sdk/v1/models/")

            # Check models
            assert len(models) == 2
            assert models[0].name == "GPT-4"
            assert models[0].model_identifier == "gpt-4"
            assert models[0].vendor_identifier == "openai"
            assert models[0].available_via_trust_model_key is True
            assert models[0].available_via_byok is True

            assert models[1].name == "Claude 3 Sonnet"
            assert models[1].available_via_byok is False

            # Check API sources
            assert api_sources.trust_model_key_available is True
            assert api_sources.byok_vendors == ["openai"]
            assert api_sources.total_byok_vendors == 1

    def test_get_model_found(self, client, mock_models_response):
        """Test getting a specific model that exists."""
        from trustmodel.models.models import Model

        mock_model = Model(
            name="GPT-4",
            model_identifier="gpt-4",
            vendor_identifier="openai",
            available_via_trust_model_key=True,
            available_via_byok=True,
        )

        with patch.object(
            client.models,
            "list",
            return_value=(
                [
                    mock_model,
                    Model(
                        name="Claude 3",
                        model_identifier="claude-3",
                        vendor_identifier="anthropic",
                        available_via_trust_model_key=True,
                        available_via_byok=False,
                    ),
                ],
                Mock(),
            ),
        ):
            model = client.models.get("openai", "gpt-4")
            assert model.name == "GPT-4"

    def test_get_model_not_found(self, client):
        """Test getting a model that doesn't exist."""
        with patch.object(client.models, "list", return_value=([], Mock())):
            with pytest.raises(ModelNotFoundError) as exc_info:
                client.models.get("nonexistent", "model")

            assert "Model not found: nonexistent/model" in str(exc_info.value)
            assert exc_info.value.status_code == 404
