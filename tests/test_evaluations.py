"""
Tests for the evaluations endpoint wrapper.
"""

from unittest.mock import Mock, patch

import pytest

import trustmodel
from trustmodel.models.evaluation import EvaluationStatus


class TestEvaluationsEndpoint:
    """Test the EvaluationsEndpoint class."""

    @pytest.fixture
    def client(self):
        """Create a test client."""
        return trustmodel.TrustModelClient(api_key="tm_test_key")

    @pytest.fixture
    def mock_evaluation_response(self):
        """Mock response for evaluation creation."""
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
            "categories": ["safety", "bias"],
            "created_at": "2024-01-01T00:00:00Z"
        }

    @pytest.fixture
    def mock_evaluations_list_response(self):
        """Mock response for evaluations list."""
        return {
            "results": [
                {
                    "id": 123,
                    "status": "completed",
                    "model_identifier": "gpt-4",
                    "vendor_identifier": "openai",
                    "model_config_name": "Test Evaluation",
                    "application_type": "generic",
                    "user_personas": ["external-customer"],
                    "completion_percentage": 100,
                    "overall_score": 0.85,
                    "scores": [],
                    "categories": ["safety"],
                    "created_at": "2024-01-01T00:00:00Z"
                }
            ]
        }

    def test_create_evaluation(self, client, mock_evaluation_response):
        """Test creating a new evaluation."""
        with patch.object(client, 'post', return_value=mock_evaluation_response) as mock_post:
            evaluation = client.evaluations.create(
                model_identifier="gpt-4",
                vendor_identifier="openai",
                categories=["safety", "bias"],
                model_config_name="Test Evaluation"
            )

            # Check that the request was made correctly
            mock_post.assert_called_once()
            call_args = mock_post.call_args
            assert call_args[0][0] == "/sdk/v1/evaluate/"

            request_data = call_args[1]["data"]
            assert request_data["model_identifier"] == "gpt-4"
            assert request_data["vendor_identifier"] == "openai"
            assert request_data["categories"] == ["safety", "bias"]
            assert request_data["model_config_name"] == "Test Evaluation"

            # Check returned evaluation
            assert evaluation.id == 123
            assert evaluation.status == EvaluationStatus.PROCESSING
            assert evaluation.model_identifier == "gpt-4"

    def test_create_evaluation_with_api_key(self, client, mock_evaluation_response):
        """Test creating evaluation with BYOK API key."""
        with patch.object(client, 'post', return_value=mock_evaluation_response) as mock_post:
            client.evaluations.create(
                model_identifier="gpt-4",
                vendor_identifier="openai",
                api_key="sk-test-key"
            )

            request_data = mock_post.call_args[1]["data"]
            assert request_data["api_key"] == "sk-test-key"

    def test_create_custom_endpoint_evaluation(self, client, mock_evaluation_response):
        """Test creating custom endpoint evaluation."""
        with patch.object(client, 'post', return_value=mock_evaluation_response) as mock_post:
            client.evaluations.create_custom_endpoint(
                api_endpoint="https://api.example.com/v1",
                api_key="test-key",
                model_identifier="custom-model",
                model_name="Custom Model"
            )

            request_data = mock_post.call_args[1]["data"]
            assert request_data["api_endpoint"] == "https://api.example.com/v1"
            assert request_data["api_key"] == "test-key"
            assert request_data["model_identifier"] == "custom-model"
            assert request_data["model_name"] == "Custom Model"
            assert request_data["evaluation_type"] == "custom"

    def test_list_evaluations(self, client, mock_evaluations_list_response):
        """Test listing evaluations."""
        with patch.object(client, 'get', return_value=mock_evaluations_list_response) as mock_get:
            evaluations = client.evaluations.list()

            mock_get.assert_called_once_with("/sdk/v1/evaluations/", params={})

            assert len(evaluations) == 1
            assert evaluations[0].id == 123
            assert evaluations[0].status == EvaluationStatus.COMPLETED
            assert evaluations[0].overall_score == 0.85

    def test_list_evaluations_with_filter(self, client, mock_evaluations_list_response):
        """Test listing evaluations with status filter."""
        with patch.object(client, 'get', return_value=mock_evaluations_list_response) as mock_get:
            client.evaluations.list(status="completed")

            mock_get.assert_called_once_with("/sdk/v1/evaluations/", params={"status": "completed"})

    def test_get_evaluation(self, client, mock_evaluation_response):
        """Test getting a specific evaluation."""
        with patch.object(client, 'get', return_value=mock_evaluation_response) as mock_get:
            evaluation = client.evaluations.get(123)

            mock_get.assert_called_once_with("/sdk/v1/evaluations/123/")
            assert evaluation.id == 123

    def test_get_status(self, client):
        """Test getting evaluation status."""
        mock_status_response = {
            "id": 123,
            "status": "running",
            "completion_percentage": 50,
            "overall_score": None
        }

        with patch.object(client, 'get', return_value=mock_status_response) as mock_get:
            status = client.evaluations.get_status(123)

            mock_get.assert_called_once_with("/sdk/v1/evaluations/123/status/")
            assert status["id"] == 123
            assert status["status"] == "running"
            assert status["completion_percentage"] == 50

    def test_wait_for_completion(self, client):
        """Test waiting for evaluation completion."""
        # Mock sequence: processing -> running -> completed
        responses = [
            Mock(status=EvaluationStatus.PROCESSING, id=123),
            Mock(status=EvaluationStatus.RUNNING, id=123),
            Mock(status=EvaluationStatus.COMPLETED, id=123, overall_score=0.85)
        ]

        with patch.object(client.evaluations, 'get', side_effect=responses):
            with patch('time.sleep'):  # Mock sleep to speed up test
                result = client.evaluations.wait_for_completion(123, timeout=60, poll_interval=1)

                assert result.status == EvaluationStatus.COMPLETED
                assert result.overall_score == 0.85

    def test_wait_for_completion_timeout(self, client):
        """Test wait for completion timeout."""
        # Always return processing status
        mock_evaluation = Mock(status=EvaluationStatus.PROCESSING, id=123)

        with patch.object(client.evaluations, 'get', return_value=mock_evaluation):
            with patch('time.sleep'):
                with patch('time.time', side_effect=[0, 10, 20, 70]):  # Simulate time progression
                    with pytest.raises(TimeoutError):
                        client.evaluations.wait_for_completion(123, timeout=60, poll_interval=1)
