"""
Tests for the agentic trace evaluation endpoint.
"""

import json
from unittest.mock import MagicMock, Mock, patch

import pytest

import trustmodel
from trustmodel.endpoints.agentic import MAX_TRACE_FILE_SIZE, AgenticEndpoint
from trustmodel.exceptions import InsufficientCreditsError, ValidationError
from trustmodel.models.agentic import (
    AgenticEvaluation,
    AgenticEvaluationDetail,
    AgenticEvaluationListItem,
    AgenticPricing,
)


class TestAgenticEndpoint:
    """Test the AgenticEndpoint class."""

    @pytest.fixture
    def client(self):
        """Create a test client."""
        return trustmodel.TrustModelClient(api_key="tm-test-key")

    @pytest.fixture
    def valid_json_file(self, tmp_path):
        """Create a valid JSON trace file."""
        trace = {"steps": [{"action": "search", "result": "found"}]}
        file_path = tmp_path / "trace.json"
        file_path.write_text(json.dumps(trace))
        return str(file_path)

    @pytest.fixture
    def valid_jsonl_file(self, tmp_path):
        """Create a valid JSONL trace file."""
        lines = [
            json.dumps({"step": 1, "action": "search"}),
            json.dumps({"step": 2, "action": "click"}),
        ]
        file_path = tmp_path / "trace.jsonl"
        file_path.write_text("\n".join(lines))
        return str(file_path)

    @pytest.fixture
    def mock_pricing_response(self):
        """Mock pricing API response."""
        return {
            "credits_required": 10.0,
            "amount": 100000,
            "display_amount": "$1000.00",
            "currency": "USD",
            "product_name": "Agentic Trace Evaluation",
        }

    @pytest.fixture
    def mock_credits_response(self):
        """Mock credits API response."""
        return {
            "api_key_name": "Test Key",
            "api_key_display": "tm-test...1234",
            "credit_limit": 1000,
            "credits_used": 100,
            "credits_remaining": 900,
            "status": "active",
            "addon_credits_remaining": 0.0,
            "total_credits_available": 900.0,
            "is_developer_plan": False,
        }

    @pytest.fixture
    def mock_upload_url_response(self):
        """Mock upload URL API response."""
        return {
            "url": "https://storage.example.com/upload?token=abc",
            "file_path": "agent-traces/org-123/1234_5678.json",
            "expires_in": 900,
            "max_file_size": 52428800,
        }

    @pytest.fixture
    def mock_evaluate_response(self):
        """Mock evaluate API response."""
        return {
            "evaluation_run_id": 42,
            "status": "processing",
            "message": "Agent trace evaluation started.",
        }

    @pytest.fixture
    def mock_evaluation_list_response(self):
        """Mock evaluation list API response."""
        return {
            "results": [
                {
                    "evaluation_run_id": 1,
                    "status": "completed",
                    "overall_score": 87.5,
                    "completion_percentage": 100,
                    "name": "Flight Booking Test",
                    "goal": "Book a flight",
                    "agent_framework": "langchain",
                    "agent_model": "gpt-4",
                    "created_at": "2024-06-01T12:00:00Z",
                }
            ]
        }

    @pytest.fixture
    def mock_evaluation_detail_response(self):
        """Mock evaluation detail API response."""
        return {
            "id": 1,
            "status": "completed",
            "overall_score": 87.5,
            "completion_percentage": 100,
            "grade": "B",
            "created_at": "2024-06-01T12:00:00Z",
            "updated_at": "2024-06-01T12:05:00Z",
            "evaluation_config": {
                "goal": "Book a flight",
                "name": "Flight Booking Test",
                "agent_framework": "langchain",
                "agent_model": "gpt-4",
            },
            "scores": [
                {
                    "category": "tool_use_accuracy",
                    "category_display_name": "Tool Use Accuracy",
                    "score": 90.0,
                    "findings": "Agent used tools correctly in most cases.",
                }
            ],
            "summary": {
                "overall_score": 87.5,
                "categories_evaluated": 4,
                "grade": "B",
            },
            "cost_breakdown": {
                "agentic_trace": 10.0,
            },
            "compliance_report_url": "https://storage.example.com/reports/compliance-1.pdf",
            "compliance_frameworks": [
                {
                    "id": "550e8400-e29b-41d4-a716-446655440007",
                    "slug": "owasp-asi",
                    "name": "OWASP Agentic Security Initiative",
                    "compliance_percentage": 75.0,
                    "overall_status": "fail",
                    "passed_controls": 6,
                    "failed_controls": 2,
                    "pending_review_controls": 0,
                    "not_evaluated_controls": 0,
                }
            ],
        }

    # ------------------------------------------------------------------ #
    # File validation tests
    # ------------------------------------------------------------------ #

    def test_evaluate_file_not_found(self, client):
        """Test that ValidationError is raised when file does not exist."""
        with pytest.raises(ValidationError, match="File not found"):
            client.agentic.evaluate(
                file_path="/nonexistent/path/trace.json",
                goal="test",
                name="test",
                agent_framework="langchain",
            )

    def test_evaluate_invalid_extension(self, client, tmp_path):
        """Test that ValidationError is raised for wrong file extension."""
        bad_file = tmp_path / "trace.txt"
        bad_file.write_text("hello")

        with pytest.raises(ValidationError, match="File must be .json or .jsonl"):
            client.agentic.evaluate(
                file_path=str(bad_file),
                goal="test",
                name="test",
                agent_framework="langchain",
            )

    def test_evaluate_file_too_large(self, client, tmp_path):
        """Test that ValidationError is raised when file exceeds size limit."""
        big_file = tmp_path / "trace.json"
        # Create a file just over 50 MB by writing the path and mocking size
        big_file.write_text("{}")

        with patch("os.path.getsize", return_value=MAX_TRACE_FILE_SIZE + 1):
            with pytest.raises(ValidationError, match="exceeds 50 MB limit"):
                client.agentic.evaluate(
                    file_path=str(big_file),
                    goal="test",
                    name="test",
                    agent_framework="langchain",
                )

    def test_evaluate_invalid_json(self, client, tmp_path):
        """Test that ValidationError is raised for invalid JSON."""
        bad_json = tmp_path / "trace.json"
        bad_json.write_text("{invalid json content")

        with pytest.raises(ValidationError, match="File is not valid JSON"):
            client.agentic.evaluate(
                file_path=str(bad_json),
                goal="test",
                name="test",
                agent_framework="langchain",
            )

    def test_evaluate_invalid_jsonl(self, client, tmp_path):
        """Test that ValidationError is raised for invalid JSONL."""
        bad_jsonl = tmp_path / "trace.jsonl"
        bad_jsonl.write_text('{"valid": true}\nnot json\n{"also": "valid"}')

        with pytest.raises(ValidationError, match="line 2 is not valid JSON"):
            client.agentic.evaluate(
                file_path=str(bad_jsonl),
                goal="test",
                name="test",
                agent_framework="langchain",
            )

    def test_evaluate_jsonl_blank_lines_skipped(self, client, tmp_path):
        """Test that blank lines in JSONL files are skipped during validation."""
        jsonl_file = tmp_path / "trace.jsonl"
        jsonl_file.write_text('{"step": 1}\n\n{"step": 2}\n')

        # Should not raise for blank lines; will proceed to credit check
        # which we mock to avoid network calls
        with patch.object(client.agentic, "get_pricing") as mock_pricing:
            mock_pricing.return_value = AgenticPricing(
                credits_required=10,
                amount=100000,
                display_amount="$1000.00",
                currency="USD",
                product_name="Agentic Trace Evaluation",
            )
            with patch.object(client, "credits") as mock_credits:
                mock_credits.get_balance.return_value = Mock(total_credits_available=0)
                with pytest.raises(InsufficientCreditsError):
                    client.agentic.evaluate(
                        file_path=str(jsonl_file),
                        goal="test",
                        name="test",
                        agent_framework="langchain",
                    )

    # ------------------------------------------------------------------ #
    # Credit check tests
    # ------------------------------------------------------------------ #

    def test_evaluate_insufficient_credits(self, client, valid_json_file):
        """Test that InsufficientCreditsError is raised when credits are low."""
        with patch.object(client, "get") as mock_get:
            # First call: pricing, Second call: credits
            mock_get.side_effect = [
                {
                    "credits_required": 10.0,
                    "amount": 100000,
                    "display_amount": "$1000.00",
                    "currency": "USD",
                    "product_name": "Agentic Trace Evaluation",
                },
                {
                    "api_key_name": "Test Key",
                    "api_key_display": "tm-test...1234",
                    "credit_limit": 100,
                    "credits_used": 95,
                    "credits_remaining": 5,
                    "status": "active",
                    "addon_credits_remaining": 0.0,
                    "total_credits_available": 5.0,
                    "is_developer_plan": False,
                },
            ]

            with pytest.raises(InsufficientCreditsError) as exc_info:
                client.agentic.evaluate(
                    file_path=valid_json_file,
                    goal="test",
                    name="test",
                    agent_framework="langchain",
                )

            assert exc_info.value.credits_required == 10
            assert exc_info.value.credits_remaining == 5

    # ------------------------------------------------------------------ #
    # Full success flow test
    # ------------------------------------------------------------------ #

    def test_evaluate_success(
        self,
        client,
        valid_json_file,
        mock_pricing_response,
        mock_credits_response,
        mock_upload_url_response,
        mock_evaluate_response,
    ):
        """Test the full evaluate flow with all API calls mocked."""
        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            # Mock GET calls: pricing, then credits
            mock_get.side_effect = [mock_pricing_response, mock_credits_response]

            # Mock POST calls: upload-url, then evaluate
            mock_post.side_effect = [mock_upload_url_response, mock_evaluate_response]

            # Mock the upload PUT request
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response

            # Mock tqdm progress bar
            mock_progress = MagicMock()
            mock_tqdm.return_value = mock_progress

            result = client.agentic.evaluate(
                file_path=valid_json_file,
                goal="Book a flight",
                name="Flight Test",
                agent_framework="langchain",
                agent_model="gpt-4",
                expected_outcome="Flight booked",
                actual_outcome="Flight booked for $350",
                goal_achieved=True,
            )

            # Verify result
            assert isinstance(result, AgenticEvaluation)
            assert result.evaluation_run_id == 42
            assert result.status == "processing"
            assert result.message == "Agent trace evaluation started."

            # Verify pricing was checked
            mock_get.assert_any_call("/sdk/v1/agentic/pricing/")

            # Verify credits were checked
            mock_get.assert_any_call("/sdk/v1/credits/")

            # Verify upload URL was requested
            first_post_call = mock_post.call_args_list[0]
            assert first_post_call[0][0] == "/sdk/v1/agentic/upload-url/"
            upload_data = first_post_call[1]["data"]
            assert upload_data["file_type"] == "json"
            assert "file_size" in upload_data

            # Verify evaluation was created
            second_post_call = mock_post.call_args_list[1]
            assert second_post_call[0][0] == "/sdk/v1/agentic/evaluate/"
            eval_data = second_post_call[1]["data"]
            assert eval_data["file_path"] == "agent-traces/org-123/1234_5678.json"
            assert eval_data["goal"] == "Book a flight"
            assert eval_data["name"] == "Flight Test"
            assert eval_data["agent_framework"] == "langchain"
            assert eval_data["agent_model"] == "gpt-4"
            assert eval_data["expected_outcome"] == "Flight booked"
            assert eval_data["actual_outcome"] == "Flight booked for $350"
            assert eval_data["goal_achieved"] is True

            # Verify upload used raw requests.put (not client.post)
            mock_put.assert_called_once()
            put_call = mock_put.call_args
            assert put_call[0][0] == "https://storage.example.com/upload?token=abc"
            assert put_call[1]["headers"]["Content-Type"] == "application/json"

    def test_evaluate_success_minimal_params(
        self,
        client,
        valid_json_file,
        mock_pricing_response,
        mock_credits_response,
        mock_upload_url_response,
        mock_evaluate_response,
    ):
        """Test evaluate with only required parameters."""
        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            mock_get.side_effect = [mock_pricing_response, mock_credits_response]
            mock_post.side_effect = [mock_upload_url_response, mock_evaluate_response]
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response
            mock_tqdm.return_value = MagicMock()

            result = client.agentic.evaluate(
                file_path=valid_json_file,
                goal="Test goal",
                name="Test name",
                agent_framework="autogen",
            )

            assert result.evaluation_run_id == 42

            # Verify optional params are NOT in the request
            eval_data = mock_post.call_args_list[1][1]["data"]
            assert "agent_model" not in eval_data
            assert "expected_outcome" not in eval_data
            assert "actual_outcome" not in eval_data
            assert "goal_achieved" not in eval_data

    def test_evaluate_with_compliance_frameworks(
        self,
        client,
        valid_json_file,
        mock_pricing_response,
        mock_credits_response,
        mock_upload_url_response,
        mock_evaluate_response,
    ):
        """Test that frameworks and control_ids are threaded into the evaluate body."""
        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            mock_get.side_effect = [mock_pricing_response, mock_credits_response]
            mock_post.side_effect = [mock_upload_url_response, mock_evaluate_response]
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response
            mock_tqdm.return_value = MagicMock()

            client.agentic.evaluate(
                file_path=valid_json_file,
                goal="test",
                name="test",
                agent_framework="langchain",
                frameworks=["owasp-asi", "nist-ai-rmf"],
                control_ids=["ASI-01", "ASI-02"],
            )

            eval_data = mock_post.call_args_list[1][1]["data"]
            assert eval_data["frameworks"] == ["owasp-asi", "nist-ai-rmf"]
            assert eval_data["control_ids"] == ["ASI-01", "ASI-02"]

    def test_evaluate_omits_empty_frameworks(
        self,
        client,
        valid_json_file,
        mock_pricing_response,
        mock_credits_response,
        mock_upload_url_response,
        mock_evaluate_response,
    ):
        """Test that frameworks/control_ids keys are omitted when not provided or empty."""
        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            mock_get.side_effect = [mock_pricing_response, mock_credits_response]
            mock_post.side_effect = [mock_upload_url_response, mock_evaluate_response]
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response
            mock_tqdm.return_value = MagicMock()

            client.agentic.evaluate(
                file_path=valid_json_file,
                goal="test",
                name="test",
                agent_framework="langchain",
                frameworks=[],
            )

            eval_data = mock_post.call_args_list[1][1]["data"]
            assert "frameworks" not in eval_data
            assert "control_ids" not in eval_data

    def test_evaluate_threads_governed_agent_kwarg_onto_request(
        self,
        client,
        valid_json_file,
        mock_pricing_response,
        mock_credits_response,
        mock_upload_url_response,
        mock_evaluate_response,
    ):
        """TRUS-1640 SDK peer — the ``governed_agent`` kwarg is threaded onto
        the create-evaluation request body so the aurora-gateway resolver
        (aurora #512) can stamp ``ReportEvaluationRun.governed_agent_id`` and
        the run binds to the agent's badge / TrustScore history."""
        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            mock_get.side_effect = [mock_pricing_response, mock_credits_response]
            mock_post.side_effect = [mock_upload_url_response, mock_evaluate_response]
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response
            mock_tqdm.return_value = MagicMock()

            client.agentic.evaluate(
                file_path=valid_json_file,
                goal="test",
                name="test",
                agent_framework="langchain",
                governed_agent="xspan-agent-edge",
            )

            eval_data = mock_post.call_args_list[1][1]["data"]
            assert eval_data["governed_agent"] == "xspan-agent-edge"

    def test_evaluate_threads_client_default_agent_id(
        self,
        valid_json_file,
        mock_pricing_response,
        mock_credits_response,
        mock_upload_url_response,
        mock_evaluate_response,
    ):
        """TRUS-1694 story 6 — a client-wide ``agent_id`` is stamped on the
        create-evaluation body when the call omits it, so the run is attributed
        to the same AgentIdentity as the agent's telemetry / govern / cert. A
        per-call ``agent_id`` overrides it."""
        client = trustmodel.TrustModelClient(api_key="tm-test-key", agent_id="sophia-agent")
        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            mock_get.side_effect = [mock_pricing_response, mock_credits_response] * 2
            mock_post.side_effect = [
                mock_upload_url_response,
                mock_evaluate_response,
                mock_upload_url_response,
                mock_evaluate_response,
            ]
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response
            mock_tqdm.return_value = MagicMock()

            # (a) omitted -> client default
            client.agentic.evaluate(
                file_path=valid_json_file, goal="g", name="n", agent_framework="langchain"
            )
            assert mock_post.call_args_list[1][1]["data"]["agent_id"] == "sophia-agent"

            # (b) per-call overrides the client default
            client.agentic.evaluate(
                file_path=valid_json_file,
                goal="g",
                name="n",
                agent_framework="langchain",
                agent_id="other-agent",
            )
            assert mock_post.call_args_list[3][1]["data"]["agent_id"] == "other-agent"

    def test_evaluate_omits_governed_agent_when_not_supplied(
        self,
        client,
        valid_json_file,
        mock_pricing_response,
        mock_credits_response,
        mock_upload_url_response,
        mock_evaluate_response,
    ):
        """When ``governed_agent`` is omitted, the field must not appear on
        the request body — preserves pre-TRUS-1640 behavior (run lands
        standalone) for callers who don't opt in."""
        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            mock_get.side_effect = [mock_pricing_response, mock_credits_response]
            mock_post.side_effect = [mock_upload_url_response, mock_evaluate_response]
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response
            mock_tqdm.return_value = MagicMock()

            client.agentic.evaluate(
                file_path=valid_json_file,
                goal="test",
                name="test",
                agent_framework="langchain",
            )

            eval_data = mock_post.call_args_list[1][1]["data"]
            assert "governed_agent" not in eval_data

    def test_evaluate_jsonl_file(
        self,
        client,
        valid_jsonl_file,
        mock_pricing_response,
        mock_credits_response,
        mock_evaluate_response,
    ):
        """Test evaluate with a .jsonl file uses correct content type."""
        mock_upload_response = {
            "url": "https://storage.example.com/upload?token=xyz",
            "file_path": "agent-traces/org-123/1234_5678.jsonl",
            "expires_in": 900,
            "max_file_size": 52428800,
        }

        with patch.object(client, "get") as mock_get, patch.object(
            client, "post"
        ) as mock_post, patch("trustmodel.endpoints.agentic.requests.put") as mock_put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ) as mock_tqdm:
            mock_get.side_effect = [mock_pricing_response, mock_credits_response]
            mock_post.side_effect = [mock_upload_response, mock_evaluate_response]
            mock_put_response = Mock()
            mock_put_response.raise_for_status = Mock()
            mock_put.return_value = mock_put_response
            mock_tqdm.return_value = MagicMock()

            client.agentic.evaluate(
                file_path=valid_jsonl_file,
                goal="test",
                name="test",
                agent_framework="langchain",
            )

            # Verify JSONL content type
            put_call = mock_put.call_args
            assert put_call[1]["headers"]["Content-Type"] == "application/x-ndjson"

            # Verify file_type in upload URL request
            upload_data = mock_post.call_args_list[0][1]["data"]
            assert upload_data["file_type"] == "jsonl"

    # ------------------------------------------------------------------ #
    # list() tests
    # ------------------------------------------------------------------ #

    def test_list_evaluations(self, client, mock_evaluation_list_response):
        """Test listing agentic evaluations."""
        with patch.object(client, "get", return_value=mock_evaluation_list_response) as mock_get:
            evaluations = client.agentic.list()

            mock_get.assert_called_once_with("/sdk/v1/agentic/evaluations/")
            assert len(evaluations) == 1
            assert isinstance(evaluations[0], AgenticEvaluationListItem)
            assert evaluations[0].evaluation_run_id == 1
            assert evaluations[0].status == "completed"
            assert evaluations[0].overall_score == 87.5
            assert evaluations[0].name == "Flight Booking Test"
            assert evaluations[0].agent_framework == "langchain"

    def test_list_evaluations_empty(self, client):
        """Test listing when no evaluations exist."""
        with patch.object(client, "get", return_value={"results": []}):
            evaluations = client.agentic.list()

            assert evaluations == []

    # ------------------------------------------------------------------ #
    # get() tests
    # ------------------------------------------------------------------ #

    def test_get_evaluation_detail(self, client, mock_evaluation_detail_response):
        """Test getting detailed evaluation results."""
        with patch.object(client, "get", return_value=mock_evaluation_detail_response) as mock_get:
            detail = client.agentic.get(1)

            mock_get.assert_called_once_with("/sdk/v1/agentic/evaluations/1/")
            assert isinstance(detail, AgenticEvaluationDetail)
            assert detail.id == 1
            assert detail.status == "completed"
            assert detail.overall_score == 87.5
            assert detail.grade == "B"
            assert detail.completion_percentage == 100
            assert len(detail.scores) == 1
            assert detail.scores[0]["category"] == "tool_use_accuracy"
            assert detail.scores[0]["score"] == 90.0
            assert detail.summary["categories_evaluated"] == 4
            assert detail.cost_breakdown["agentic_trace"] == 10.0

            # Compliance view (additive, backward compatible)
            assert (
                detail.compliance_report_url
                == "https://storage.example.com/reports/compliance-1.pdf"
            )
            assert len(detail.compliance_frameworks) == 1
            framework = detail.compliance_frameworks[0]
            assert framework.slug == "owasp-asi"
            assert framework.overall_status == "fail"
            assert framework.compliance_percentage == 75.0
            assert framework.passed_controls == 6
            assert framework.failed_controls == 2

    def test_get_evaluation_detail_without_compliance(self, client):
        """Test that compliance fields default sensibly when absent (backward compatible)."""
        legacy_response = {
            "id": 2,
            "status": "completed",
            "overall_score": 80.0,
            "completion_percentage": 100,
            "grade": "B",
            "created_at": "2024-06-01T12:00:00Z",
            "updated_at": "2024-06-01T12:05:00Z",
        }
        with patch.object(client, "get", return_value=legacy_response):
            detail = client.agentic.get(2)

            assert detail.compliance_frameworks == []
            assert detail.compliance_report_url is None

    # ------------------------------------------------------------------ #
    # get_pricing() tests
    # ------------------------------------------------------------------ #

    def test_get_pricing(self, client, mock_pricing_response):
        """Test getting pricing information."""
        with patch.object(client, "get", return_value=mock_pricing_response) as mock_get:
            pricing = client.agentic.get_pricing()

            mock_get.assert_called_once_with("/sdk/v1/agentic/pricing/")
            assert isinstance(pricing, AgenticPricing)
            assert pricing.credits_required == 10.0
            assert pricing.amount == 100000
            assert pricing.display_amount == "$1000.00"
            assert pricing.currency == "USD"
            assert pricing.product_name == "Agentic Trace Evaluation"

    # ------------------------------------------------------------------ #
    # Client integration test
    # ------------------------------------------------------------------ #

    def test_agentic_endpoint_on_client(self, client):
        """Test that the agentic endpoint is properly initialized on the client."""
        assert hasattr(client, "agentic")
        assert isinstance(client.agentic, AgenticEndpoint)

    # ------------------------------------------------------------------ #
    # Signed-URL uploader: cloud-agnostic header contract (TRUS-1305)
    # ------------------------------------------------------------------ #

    def test_upload_file_sends_x_ms_blob_type_header(self, tmp_path):
        """Azure Blob SAS PUT requires x-ms-blob-type: BlockBlob.

        Without this header Azure returns 400 MissingRequiredHeader and the
        signed-URL upload silently fails — the server never mints an
        evaluation_run_id. GCS/S3 ignore the extra header, so we send it
        unconditionally (cloud-agnostic).

        Regression test for the 2026-07-17 QA report:
          "trustmodel_trace_finalize failed twice, reproducibly, at the
           artifact-upload step: 400 MissingRequiredHeader — HeaderName:
           x-ms-blob-type"

        Same fix TRUS-1305 applied to cosmic-vector's FE uploaders.
        """
        trace_file = tmp_path / "trace.json"
        trace_file.write_text('{"steps": []}')

        with patch("trustmodel.endpoints.agentic.requests") as mock_requests:
            mock_resp = Mock()
            mock_resp.raise_for_status = Mock()
            mock_requests.put.return_value = mock_resp

            AgenticEndpoint._upload_file(
                file_path=str(trace_file),
                signed_url="https://example.blob.core.windows.net/c/o?sig=...",
                file_size=trace_file.stat().st_size,
                content_type="application/json",
            )

        mock_requests.put.assert_called_once()
        # ``call_args.kwargs`` is Python 3.8+; use the tuple-index form
        # (``call_args[1]``) so the test works on 3.7 too (still in the
        # CI matrix as of 2026-07-17).
        sent_headers = mock_requests.put.call_args[1]["headers"]
        assert sent_headers["x-ms-blob-type"] == "BlockBlob"
        assert sent_headers["Content-Type"] == "application/json"
