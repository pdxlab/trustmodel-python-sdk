"""Tests for Guardrails endpoint."""

from unittest.mock import MagicMock, patch

import pytest

from trustmodel.client import TrustModelClient
from trustmodel.endpoints.guardrails import GuardrailsEndpoint


@pytest.fixture
def mock_client():
    client = MagicMock(spec=TrustModelClient)
    client._api_key = "tm-test-key_12345"
    client._base_url = "https://api.trustmodel.ai"
    return client


@pytest.fixture
def guardrails_endpoint(mock_client):
    return GuardrailsEndpoint(mock_client)


class TestGuardrailsEndpoint:
    def test_list_templates(self, guardrails_endpoint, mock_client):
        mock_client.get.return_value = [
            {"name": "NYC LL144", "slug": "nyc_ll144", "framework": "nyc_ll144"},
            {"name": "EU AI Act HR", "slug": "eu_ai_act_hr", "framework": "eu_ai_act_hr"},
        ]
        result = guardrails_endpoint.list_templates()
        mock_client.get.assert_called_once_with("/sdk/v1/guardrails/templates/")
        assert len(result) == 2

    def test_get_template(self, guardrails_endpoint, mock_client):
        mock_client.get.return_value = {
            "slug": "nyc_ll144",
            "rules": [{"id": "ll144_1", "name": "Disparate impact test"}],
        }
        result = guardrails_endpoint.get_template("nyc_ll144")
        mock_client.get.assert_called_once_with("/sdk/v1/guardrails/templates/nyc_ll144/")

    def test_create_set_from_template(self, guardrails_endpoint, mock_client):
        mock_client.post.return_value = {"id": "gs-123", "name": "Q1 Audit", "source": "template"}
        result = guardrails_endpoint.create_set(
            name="Q1 Audit",
            source="template",
            template_slug="nyc_ll144",
        )
        call_args = mock_client.post.call_args
        assert call_args[1]["json"]["template_slug"] == "nyc_ll144"
        assert result["id"] == "gs-123"

    def test_create_set_custom(self, guardrails_endpoint, mock_client):
        custom_rules = {"rules": [{"id": "custom_1", "name": "Max 20% disparity"}]}
        mock_client.post.return_value = {"id": "gs-456", "source": "custom"}
        result = guardrails_endpoint.create_set(
            name="Our Policy",
            source="custom",
            custom_rules=custom_rules,
        )
        call_args = mock_client.post.call_args
        assert call_args[1]["json"]["custom_rules"] == custom_rules

    def test_list_sets(self, guardrails_endpoint, mock_client):
        mock_client.get.return_value = [{"id": "gs-1"}, {"id": "gs-2"}]
        result = guardrails_endpoint.list_sets()
        mock_client.get.assert_called_once_with("/sdk/v1/guardrails/")

    def test_get_set(self, guardrails_endpoint, mock_client):
        mock_client.get.return_value = {"id": "gs-123", "name": "Q1 Audit"}
        result = guardrails_endpoint.get_set("gs-123")
        mock_client.get.assert_called_once_with("/sdk/v1/guardrails/gs-123/")

    def test_update_set(self, guardrails_endpoint, mock_client):
        mock_client.patch.return_value = {"id": "gs-123", "is_active": False}
        result = guardrails_endpoint.update_set("gs-123", is_active=False)
        mock_client.patch.assert_called_once_with(
            "/sdk/v1/guardrails/gs-123/",
            json={"is_active": False},
        )

    def test_gap_analysis(self, guardrails_endpoint, mock_client):
        mock_client.post.return_value = {
            "coverage_percentage": 75.0,
            "gaps": [{"id": "missing_1", "name": "Intersectional testing"}],
        }
        result = guardrails_endpoint.gap_analysis("gs-123", "nyc_ll144")
        call_args = mock_client.post.call_args
        assert call_args[1]["json"]["template_slug"] == "nyc_ll144"
        assert result["coverage_percentage"] == 75.0

    def test_evaluate(self, guardrails_endpoint, mock_client):
        mock_client.post.return_value = {
            "overall_status": "fail",
            "results": [
                {"rule_id": "r1", "status": "pass"},
                {"rule_id": "r2", "status": "fail"},
            ],
        }
        result = guardrails_endpoint.evaluate(
            guardrail_set_id="gs-123",
            evaluation_data={"decisions": [{"id": 1, "outcome": "rejected"}]},
        )
        assert result["overall_status"] == "fail"
        assert len(result["results"]) == 2


class TestClientMountsGuardrails:
    def test_client_has_guardrails_endpoint(self):
        with patch("trustmodel.client.requests.Session"):
            client = TrustModelClient(api_key="tm-test-key_12345")
            assert hasattr(client, "guardrails")
            assert isinstance(client.guardrails, GuardrailsEndpoint)
