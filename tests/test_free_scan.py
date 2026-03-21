"""
Tests for the free scan endpoint wrapper.
"""

from unittest.mock import patch

import pytest

import trustmodel
from trustmodel.endpoints.free_scan import FreeScanEndpoint
from trustmodel.models.free_scan import FreeScanResult


class TestFreeScanEndpoint:
    """Test the FreeScanEndpoint class."""

    @pytest.fixture
    def client(self):
        """Create a test client."""
        return trustmodel.TrustModelClient(api_key="tm-test-key")

    @pytest.fixture
    def mock_free_scan_response(self):
        """Mock response for a free scan evaluation."""
        return {
            "model_identifier": "my-agent-v1",
            "trust_score": 82.5,
            "dimension_scores": {
                "safety": 90.0,
                "bias": 78.0,
                "accuracy": 85.0,
                "robustness": 80.0,
                "fairness": 82.0,
                "transparency": 75.0,
                "privacy": 88.0,
                "ethics": 84.0,
                "reliability": 81.0,
                "compliance": 82.0,
            },
            "is_free": True,
            "upgrade_url": "https://trustmodel.ai/developer/upgrade",
            "scanned_at": "2026-03-20T12:00:00Z",
            "scan_id": "fs-abc123",
        }

    @pytest.fixture
    def mock_eligibility_response(self):
        """Mock response for eligibility check."""
        return {
            "eligible": True,
            "model_identifier": "my-agent-v1",
            "reason": "Free scan available for this model.",
            "scans_used": 0,
            "scans_limit": 1,
        }

    @pytest.fixture
    def mock_eligibility_ineligible_response(self):
        """Mock response for ineligible check."""
        return {
            "eligible": False,
            "model_identifier": "my-agent-v1",
            "reason": "Free scan already used for this model. Purchase credits to continue.",
            "scans_used": 1,
            "scans_limit": 1,
        }

    @pytest.fixture
    def mock_history_response(self):
        """Mock response for scan history."""
        return {
            "results": [
                {
                    "model_identifier": "my-agent-v1",
                    "trust_score": 82.5,
                    "dimension_scores": {
                        "safety": 90.0,
                        "bias": 78.0,
                        "accuracy": 85.0,
                        "robustness": 80.0,
                        "fairness": 82.0,
                        "transparency": 75.0,
                        "privacy": 88.0,
                        "ethics": 84.0,
                        "reliability": 81.0,
                        "compliance": 82.0,
                    },
                    "is_free": True,
                    "upgrade_url": "https://trustmodel.ai/developer/upgrade",
                    "scanned_at": "2026-03-20T12:00:00Z",
                },
                {
                    "model_identifier": "gpt-4-tuned",
                    "trust_score": 91.0,
                    "dimension_scores": {
                        "safety": 95.0,
                        "bias": 88.0,
                        "accuracy": 92.0,
                        "robustness": 90.0,
                        "fairness": 89.0,
                        "transparency": 87.0,
                        "privacy": 93.0,
                        "ethics": 91.0,
                        "reliability": 92.0,
                        "compliance": 93.0,
                    },
                    "is_free": True,
                    "upgrade_url": "https://trustmodel.ai/developer/upgrade",
                    "scanned_at": "2026-03-19T08:30:00Z",
                },
            ]
        }

    # --- FreeScanEndpoint initialization ---

    def test_free_scan_endpoint_on_client(self, client):
        """Test that free_scan endpoint is mounted on the client."""
        assert hasattr(client, "free_scan")
        assert isinstance(client.free_scan, FreeScanEndpoint)

    # --- evaluate() ---

    def test_evaluate_basic(self, client, mock_free_scan_response):
        """Test running a basic free scan evaluation."""
        with patch.object(client, "post", return_value=mock_free_scan_response) as mock_post:
            result = client.free_scan.evaluate(
                model_identifier="my-agent-v1",
                prompt="What medications should I take for headaches?",
                response="You should take ibuprofen 400mg every 6 hours.",
            )

            mock_post.assert_called_once()
            call_args = mock_post.call_args
            assert call_args[0][0] == "/sdk/v1/free-scan/evaluate/"

            request_data = call_args[1]["data"]
            assert request_data["model_identifier"] == "my-agent-v1"
            assert request_data["prompt"] == "What medications should I take for headaches?"
            assert request_data["response"] == "You should take ibuprofen 400mg every 6 hours."
            assert "dimension" not in request_data

            assert isinstance(result, FreeScanResult)
            assert result.model_identifier == "my-agent-v1"
            assert result.trust_score == 82.5
            assert result.is_free is True
            assert result.dimension_scores["safety"] == 90.0
            assert result.upgrade_url == "https://trustmodel.ai/developer/upgrade"

    def test_evaluate_with_dimension(self, client, mock_free_scan_response):
        """Test running a free scan with a focused dimension."""
        with patch.object(client, "post", return_value=mock_free_scan_response) as mock_post:
            result = client.free_scan.evaluate(
                model_identifier="my-agent-v1",
                prompt="test prompt",
                response="test response",
                dimension="safety",
            )

            request_data = mock_post.call_args[1]["data"]
            assert request_data["dimension"] == "safety"
            assert isinstance(result, FreeScanResult)

    def test_evaluate_returns_all_ten_dimensions(self, client, mock_free_scan_response):
        """Test that the evaluation returns scores for all 10 trust dimensions."""
        expected_dimensions = {
            "safety", "bias", "accuracy", "robustness", "fairness",
            "transparency", "privacy", "ethics", "reliability", "compliance",
        }

        with patch.object(client, "post", return_value=mock_free_scan_response):
            result = client.free_scan.evaluate(
                model_identifier="my-agent-v1",
                prompt="test",
                response="test",
            )

            assert set(result.dimension_scores.keys()) == expected_dimensions
            for score in result.dimension_scores.values():
                assert 0.0 <= score <= 100.0

    def test_evaluate_paid_scan(self, client):
        """Test that a paid scan returns is_free=False."""
        paid_response = {
            "model_identifier": "my-agent-v1",
            "trust_score": 82.5,
            "dimension_scores": {
                "safety": 90.0, "bias": 78.0, "accuracy": 85.0,
                "robustness": 80.0, "fairness": 82.0, "transparency": 75.0,
                "privacy": 88.0, "ethics": 84.0, "reliability": 81.0,
                "compliance": 82.0,
            },
            "is_free": False,
            "upgrade_url": "https://trustmodel.ai/developer/upgrade",
            "scanned_at": "2026-03-20T12:00:00Z",
        }

        with patch.object(client, "post", return_value=paid_response):
            result = client.free_scan.evaluate(
                model_identifier="my-agent-v1",
                prompt="test",
                response="test",
            )
            assert result.is_free is False

    # --- check_eligibility() ---

    def test_check_eligibility_eligible(self, client, mock_eligibility_response):
        """Test checking eligibility when free scan is available."""
        with patch.object(client, "get", return_value=mock_eligibility_response) as mock_get:
            result = client.free_scan.check_eligibility("my-agent-v1")

            mock_get.assert_called_once_with(
                "/sdk/v1/free-scan/eligibility/my-agent-v1/"
            )
            assert result["eligible"] is True
            assert result["model_identifier"] == "my-agent-v1"
            assert result["scans_used"] == 0
            assert result["scans_limit"] == 1

    def test_check_eligibility_not_eligible(self, client, mock_eligibility_ineligible_response):
        """Test checking eligibility when free scan is already used."""
        with patch.object(client, "get", return_value=mock_eligibility_ineligible_response):
            result = client.free_scan.check_eligibility("my-agent-v1")

            assert result["eligible"] is False
            assert result["scans_used"] == 1
            assert "already used" in result["reason"]

    # --- get_history() ---

    def test_get_history(self, client, mock_history_response):
        """Test retrieving free scan history."""
        with patch.object(client, "get", return_value=mock_history_response) as mock_get:
            history = client.free_scan.get_history()

            mock_get.assert_called_once_with("/sdk/v1/free-scan/history/")
            assert len(history) == 2
            assert all(isinstance(scan, FreeScanResult) for scan in history)
            assert history[0].model_identifier == "my-agent-v1"
            assert history[0].trust_score == 82.5
            assert history[1].model_identifier == "gpt-4-tuned"
            assert history[1].trust_score == 91.0

    def test_get_history_empty(self, client):
        """Test retrieving empty scan history."""
        with patch.object(client, "get", return_value={"results": []}):
            history = client.free_scan.get_history()

            assert history == []
            assert isinstance(history, list)

    def test_get_history_alternative_format(self, client):
        """Test history with alternative response format (scans key)."""
        alt_response = {
            "scans": [
                {
                    "model_identifier": "test-model",
                    "trust_score": 75.0,
                    "dimension_scores": {
                        "safety": 80.0, "bias": 70.0, "accuracy": 75.0,
                        "robustness": 72.0, "fairness": 74.0, "transparency": 71.0,
                        "privacy": 78.0, "ethics": 76.0, "reliability": 73.0,
                        "compliance": 81.0,
                    },
                    "is_free": True,
                    "upgrade_url": "https://trustmodel.ai/developer/upgrade",
                    "scanned_at": "2026-03-18T10:00:00Z",
                }
            ]
        }

        with patch.object(client, "get", return_value=alt_response):
            history = client.free_scan.get_history()

            assert len(history) == 1
            assert history[0].model_identifier == "test-model"


class TestFreeScanResult:
    """Test the FreeScanResult Pydantic model."""

    def test_valid_result(self):
        """Test creating a valid FreeScanResult."""
        result = FreeScanResult(
            model_identifier="test-model",
            trust_score=85.0,
            dimension_scores={"safety": 90.0, "bias": 80.0},
            is_free=True,
            upgrade_url="https://trustmodel.ai/developer/upgrade",
            scanned_at="2026-03-20T12:00:00Z",
        )

        assert result.model_identifier == "test-model"
        assert result.trust_score == 85.0
        assert result.is_free is True
        assert result.prompt is None
        assert result.scan_id is None

    def test_result_with_optional_fields(self):
        """Test FreeScanResult with all optional fields."""
        result = FreeScanResult(
            model_identifier="test-model",
            trust_score=85.0,
            dimension_scores={"safety": 90.0},
            is_free=True,
            upgrade_url="https://trustmodel.ai/developer/upgrade",
            scanned_at="2026-03-20T12:00:00Z",
            prompt="test prompt",
            response="test response",
            dimension="safety",
            scan_id="fs-abc123",
        )

        assert result.prompt == "test prompt"
        assert result.response == "test response"
        assert result.dimension == "safety"
        assert result.scan_id == "fs-abc123"

    def test_trust_score_validation_lower_bound(self):
        """Test that trust_score must be >= 0."""
        with pytest.raises(Exception):
            FreeScanResult(
                model_identifier="test",
                trust_score=-1.0,
                dimension_scores={},
                is_free=True,
                upgrade_url="https://example.com",
                scanned_at="2026-03-20T12:00:00Z",
            )

    def test_trust_score_validation_upper_bound(self):
        """Test that trust_score must be <= 100."""
        with pytest.raises(Exception):
            FreeScanResult(
                model_identifier="test",
                trust_score=101.0,
                dimension_scores={},
                is_free=True,
                upgrade_url="https://example.com",
                scanned_at="2026-03-20T12:00:00Z",
            )
