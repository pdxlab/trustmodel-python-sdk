"""
Comprehensive tests for batch job functionality in the TrustModel Python SDK.

Tests cover:
- Pydantic models and validation
- SDK endpoint methods
- Error handling and edge cases
- API integration
"""

import uuid
from unittest.mock import MagicMock

import pytest

from trustmodel.client import TrustModelClient
from trustmodel.endpoints.batch_jobs import BatchJobsEndpoint
from trustmodel.models.batch_job import (
    BatchJob,
    BatchJobCreate,
    BatchJobList,
    BatchJobStatus,
    BatchJobType,
    CrossModelSummary,
    ModelRun,
    ModelRunStatus,
)

# ============================================================================
# PYDANTIC MODEL TESTS
# ============================================================================


class TestBatchJobTypeEnum:
    """Test BatchJobType enum."""

    def test_batch_job_types_exist(self):
        """Test all required job types are defined."""
        assert BatchJobType.MODEL_EVALUATION == "model_evaluation"
        assert BatchJobType.MODEL_SCORE_COMPARISON == "model_score_comparison"

    def test_batch_job_type_values(self):
        """Test enum values are correct."""
        assert len(BatchJobType.__members__) >= 2


class TestBatchJobStatusEnum:
    """Test BatchJobStatus enum."""

    def test_status_values_exist(self):
        """Test all required status values are defined."""
        assert BatchJobStatus.PENDING == "pending"
        assert BatchJobStatus.PROCESSING == "processing"
        assert BatchJobStatus.COMPLETED == "completed"
        assert BatchJobStatus.PARTIALLY_COMPLETED == "partially_completed"
        assert BatchJobStatus.FAILED == "failed"

    def test_status_enum_count(self):
        """Test correct number of statuses."""
        assert len(BatchJobStatus.__members__) >= 5


class TestModelRunStatusEnum:
    """Test ModelRunStatus enum."""

    def test_model_run_status_values(self):
        """Test model run status values."""
        assert ModelRunStatus.PENDING == "pending"
        assert ModelRunStatus.RUNNING == "running"
        assert ModelRunStatus.COMPLETED == "completed"
        assert ModelRunStatus.FAILED == "failed"


class TestModelRunModel:
    """Test ModelRun Pydantic model."""

    def test_model_run_creation(self):
        """Test creating a ModelRun instance."""
        model_run = ModelRun(
            model_id="test-model-1",
            model_name="Test Model",
            vendor_name="OpenAI",
            status="completed",
            overall_score=0.85,
            started_at="2024-01-15T10:30:00Z",
            completed_at="2024-01-15T10:35:00Z",
        )
        assert model_run.model_id == "test-model-1"
        assert model_run.model_name == "Test Model"
        assert model_run.vendor_name == "OpenAI"
        assert model_run.status == "completed"
        assert model_run.overall_score == 0.85

    def test_model_run_with_scores(self):
        """Test ModelRun with detailed scores."""
        model_run = ModelRun(
            model_id="gpt-4",
            model_name="GPT-4",
            vendor_name="OpenAI",
            status="completed",
            overall_score=0.92,
            scores={"accuracy": 0.95, "safety": 0.89},
            started_at="2024-01-15T10:00:00Z",
            completed_at="2024-01-15T10:10:00Z",
        )
        assert model_run.scores == {"accuracy": 0.95, "safety": 0.89}

    def test_model_run_pending_status(self):
        """Test ModelRun with pending status."""
        model_run = ModelRun(
            model_id="claude-3",
            model_name="Claude 3",
            vendor_name="Anthropic",
            status="pending",
        )
        assert model_run.status == "pending"
        assert model_run.started_at is None
        assert model_run.overall_score is None

    def test_model_run_failed_status(self):
        """Test ModelRun with failed status."""
        model_run = ModelRun(
            model_id="llama-2",
            model_name="Llama 2",
            vendor_name="Meta",
            status="failed",
            error_message="Timeout during evaluation",
            error_code="TIMEOUT",
        )
        assert model_run.status == "failed"
        assert model_run.error_message == "Timeout during evaluation"
        assert model_run.error_code == "TIMEOUT"


class TestCrossModelSummaryModel:
    """Test CrossModelSummary Pydantic model."""

    def test_summary_creation(self):
        """Test creating CrossModelSummary."""
        summary = CrossModelSummary(
            top_model={"model_id": "gpt-4", "score": 0.95},
            average_score=0.87,
        )
        assert summary.top_model["model_id"] == "gpt-4"
        assert summary.average_score == 0.87

    def test_summary_with_failures(self):
        """Test summary with failed models."""
        summary = CrossModelSummary(
            top_model={"model_id": "claude-3", "score": 0.92},
            bottom_model={"model_id": "llama-2", "score": 0.70},
            average_score=0.81,
        )
        assert summary.top_model["model_id"] == "claude-3"
        assert summary.bottom_model["model_id"] == "llama-2"


class TestBatchJobCreateModel:
    """Test BatchJobCreate input model."""

    def test_create_model_validation(self):
        """Test BatchJobCreate validation."""
        create_data = BatchJobCreate(
            batch_type="model_evaluation",
            name="GPT vs Claude Comparison",
            models=[
                {
                    "vendor_identifier": "openai",
                    "model_identifier": "gpt-4",
                },
                {
                    "vendor_identifier": "anthropic",
                    "model_identifier": "claude-3-opus",
                },
            ],
            evaluation_config={"type": "comprehensive"},
        )
        assert create_data.batch_type == "model_evaluation"
        assert create_data.name == "GPT vs Claude Comparison"
        assert len(create_data.models) == 2

    def test_create_model_with_description(self):
        """Test BatchJobCreate with optional description."""
        create_data = BatchJobCreate(
            batch_type="model_score_comparison",
            name="Safety Evaluation",
            description="Evaluate safety metrics across models",
            models=[
                {
                    "vendor_identifier": "openai",
                    "model_identifier": "gpt-4",
                },
                {
                    "vendor_identifier": "anthropic",
                    "model_identifier": "claude-3-opus",
                },
            ],
            evaluation_config={"categories": ["safety"]},
        )
        assert create_data.description == "Evaluate safety metrics across models"

    def test_create_model_validates_batch_type(self):
        """Test batch type validation."""
        with pytest.raises(ValueError):
            BatchJobCreate(
                batch_type="invalid_type",
                name="Test",
                models=[
                    {
                        "vendor_identifier": "openai",
                        "model_identifier": "gpt-4",
                    }
                ],
                evaluation_config={},
            )

    def test_create_model_validates_model_ids(self):
        """Test models cannot be empty."""
        with pytest.raises(ValueError):
            BatchJobCreate(
                batch_type="model_evaluation",
                name="Test",
                models=[],
                evaluation_config={},
            )


class TestBatchJobModel:
    """Test BatchJob response model."""

    def test_batch_job_creation(self):
        """Test creating a BatchJob instance."""
        batch = BatchJob(
            id=uuid.uuid4(),
            batch_type="model_evaluation",
            name="Test Batch",
            description="",
            status="processing",
            total_models=3,
            completed_models=1,
            failed_models=0,
            completion_percentage=33,
            created_at="2024-01-15T10:00:00Z",
        )
        assert batch.batch_type == "model_evaluation"
        assert batch.name == "Test Batch"
        assert batch.status == "processing"
        assert batch.total_models == 3

    def test_batch_job_with_model_runs(self):
        """Test BatchJob with model runs."""
        model_runs = [
            ModelRun(
                model_id="gpt-4",
                model_name="GPT-4",
                vendor_name="OpenAI",
                status="completed",
                overall_score=0.95,
            ),
            ModelRun(
                model_id="claude-3",
                model_name="Claude 3",
                vendor_name="Anthropic",
                status="completed",
                overall_score=0.92,
            ),
        ]
        batch = BatchJob(
            id=uuid.uuid4(),
            batch_type="model_evaluation",
            name="Model Comparison",
            description="Comparing model performance",
            status="completed",
            total_models=2,
            completed_models=2,
            failed_models=0,
            completion_percentage=100,
            created_at="2024-01-15T10:00:00Z",
            completed_at="2024-01-15T10:30:00Z",
            model_runs=model_runs,
        )
        assert len(batch.model_runs) == 2
        assert all(run.status == "completed" for run in batch.model_runs)

    def test_batch_job_with_summary(self):
        """Test BatchJob with cross-model summary."""
        summary = CrossModelSummary(
            top_model={"model_id": "gpt-4", "score": 0.95},
            average_score=0.93,
        )
        batch = BatchJob(
            id=uuid.uuid4(),
            batch_type="model_evaluation",
            name="Batch with Summary",
            description="Batch with summary results",
            status="completed",
            total_models=2,
            completed_models=2,
            failed_models=0,
            completion_percentage=100,
            created_at="2024-01-15T10:00:00Z",
            cross_model_summary=summary,
        )
        assert batch.cross_model_summary.average_score == 0.93


class TestBatchJobListModel:
    """Test BatchJobList model."""

    def test_batch_job_list_creation(self):
        """Test creating a BatchJobList."""
        batch1 = BatchJob(
            id=uuid.uuid4(),
            batch_type="model_evaluation",
            name="Batch 1",
            description="First batch",
            status="completed",
            total_models=2,
            completed_models=2,
            failed_models=0,
            completion_percentage=100,
            created_at="2024-01-15T10:00:00Z",
        )
        batch2 = BatchJob(
            id=uuid.uuid4(),
            batch_type="model_evaluation",
            name="Batch 2",
            description="Second batch",
            status="processing",
            total_models=3,
            completed_models=1,
            failed_models=0,
            completion_percentage=33,
            created_at="2024-01-15T11:00:00Z",
        )
        job_list = BatchJobList(
            count=2,
            results=[batch1, batch2],
            next=False,
            previous=False,
        )
        assert job_list.count == 2
        assert len(job_list.results) == 2
        assert job_list.next is False
        assert job_list.previous is False

    def test_batch_job_list_pagination(self):
        """Test BatchJobList with pagination flags."""
        batches = [
            BatchJob(
                id=uuid.uuid4(),
                batch_type="model_evaluation",
                name=f"Batch {i}",
                description=f"Batch {i} description",
                status="completed",
                total_models=1,
                completed_models=1,
                failed_models=0,
                completion_percentage=100,
                created_at=f"2024-01-15T{i:02d}:00:00Z",
            )
            for i in range(3)
        ]
        job_list = BatchJobList(
            count=10,
            results=batches[:3],
            next=True,
            previous=False,
        )
        assert job_list.count == 10
        assert job_list.next is True
        assert job_list.previous is False


# ============================================================================
# ENDPOINT TESTS
# ============================================================================


class TestBatchJobsEndpoint:
    """Test BatchJobsEndpoint functionality."""

    def test_endpoint_initialization(self):
        """Test endpoint initialization."""
        mock_client = MagicMock(spec=TrustModelClient)
        endpoint = BatchJobsEndpoint(mock_client)
        assert endpoint._client == mock_client

    def test_endpoint_has_create_method(self):
        """Test endpoint has create method."""
        mock_client = MagicMock(spec=TrustModelClient)
        endpoint = BatchJobsEndpoint(mock_client)
        assert hasattr(endpoint, "create")
        assert callable(endpoint.create)

    def test_endpoint_has_list_method(self):
        """Test endpoint has list method."""
        mock_client = MagicMock(spec=TrustModelClient)
        endpoint = BatchJobsEndpoint(mock_client)
        assert hasattr(endpoint, "list")
        assert callable(endpoint.list)

    def test_endpoint_has_get_method(self):
        """Test endpoint has get method."""
        mock_client = MagicMock(spec=TrustModelClient)
        endpoint = BatchJobsEndpoint(mock_client)
        assert hasattr(endpoint, "get")
        assert callable(endpoint.get)

    def test_endpoint_has_list_by_status_method(self):
        """Test endpoint has list_by_status method."""
        mock_client = MagicMock(spec=TrustModelClient)
        endpoint = BatchJobsEndpoint(mock_client)
        assert hasattr(endpoint, "list_by_status")
        assert callable(endpoint.list_by_status)

    def test_endpoint_has_list_by_type_method(self):
        """Test endpoint has list_by_type method."""
        mock_client = MagicMock(spec=TrustModelClient)
        endpoint = BatchJobsEndpoint(mock_client)
        assert hasattr(endpoint, "list_by_type")
        assert callable(endpoint.list_by_type)


# ============================================================================
# INTEGRATION TESTS
# ============================================================================


class TestBatchJobsIntegration:
    """Integration tests for batch jobs feature."""

    def test_batch_job_workflow(self):
        """Test complete batch job workflow."""
        # Create input
        create_input = BatchJobCreate(
            batch_type="model_evaluation",
            name="Integration Test Batch",
            description="Testing the complete workflow",
            models=[
                {
                    "vendor_identifier": "openai",
                    "model_identifier": "gpt-4",
                },
                {
                    "vendor_identifier": "anthropic",
                    "model_identifier": "claude-3-opus",
                },
                {
                    "vendor_identifier": "meta",
                    "model_identifier": "llama-2",
                },
            ],
            evaluation_config={
                "type": "comprehensive",
                "categories": ["accuracy", "safety"],
            },
        )

        assert create_input.batch_type == "model_evaluation"
        assert len(create_input.models) == 3
        assert create_input.evaluation_config["type"] == "comprehensive"

    def test_batch_job_with_results(self):
        """Test batch job populated with results."""
        model_runs = [
            ModelRun(
                model_id="gpt-4",
                model_name="GPT-4",
                vendor_name="OpenAI",
                status="completed",
                overall_score=0.95,
                scores={"accuracy": 0.97, "safety": 0.93},
                started_at="2024-01-15T10:00:00Z",
                completed_at="2024-01-15T10:15:00Z",
            ),
            ModelRun(
                model_id="claude-3",
                model_name="Claude 3",
                vendor_name="Anthropic",
                status="completed",
                overall_score=0.92,
                scores={"accuracy": 0.94, "safety": 0.90},
                started_at="2024-01-15T10:01:00Z",
                completed_at="2024-01-15T10:16:00Z",
            ),
            ModelRun(
                model_id="llama-2",
                model_name="Llama 2",
                vendor_name="Meta",
                status="failed",
                error_message="Timeout during evaluation",
                error_code="TIMEOUT",
            ),
        ]

        summary = CrossModelSummary(
            top_model={"model_id": "gpt-4", "score": 0.95},
            average_score=0.93,
        )

        batch = BatchJob(
            id=uuid.uuid4(),
            batch_type="model_evaluation",
            name="Integration Test Batch",
            description="Testing the complete workflow",
            status="partially_completed",
            total_models=3,
            completed_models=2,
            failed_models=1,
            completion_percentage=100,
            created_at="2024-01-15T10:00:00Z",
            completed_at="2024-01-15T10:30:00Z",
            model_runs=model_runs,
            cross_model_summary=summary,
        )

        assert batch.status == "partially_completed"
        assert batch.completed_models == 2
        assert batch.failed_models == 1
        assert batch.cross_model_summary.average_score == 0.93

    def test_error_handling_invalid_status(self):
        """Test that invalid status raises error."""
        with pytest.raises(ValueError):
            BatchJob(
                id=str(uuid.uuid4()),
                batch_type="model_evaluation",
                name="Invalid Status",
                status="invalid_status",
                total_models=1,
                completed_models=0,
                failed_models=0,
                completion_percentage=0,
                created_at="2024-01-15T10:00:00Z",
            )

    def test_error_handling_invalid_model_ids(self):
        """Test that invalid models raise error."""
        with pytest.raises(ValueError):
            BatchJobCreate(
                batch_type="model_evaluation",
                name="No Models",
                models=[],
                evaluation_config={},
            )


# ============================================================================
# PERFORMANCE AND EDGE CASE TESTS
# ============================================================================


class TestBatchJobsEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_large_batch_job(self):
        """Test handling large batch job with many models."""
        vendors = ["openai", "anthropic", "mistralai"]
        models = [
            {
                "vendor_identifier": vendors[i % 3],
                "model_identifier": f"model-{i}",
            }
            for i in range(100)
        ]
        create_data = BatchJobCreate(
            batch_type="model_evaluation",
            name="Large Batch",
            models=models,
            evaluation_config={},
        )
        assert len(create_data.models) == 100

    def test_batch_job_with_empty_results(self):
        """Test batch job with no model runs yet."""
        batch = BatchJob(
            id=uuid.uuid4(),
            batch_type="model_evaluation",
            name="Empty Batch",
            description="",
            status="pending",
            total_models=3,
            completed_models=0,
            failed_models=0,
            completion_percentage=0,
            created_at="2024-01-15T10:00:00Z",
        )
        assert len(batch.model_runs or []) == 0

    def test_batch_job_completion_percentage(self):
        """Test completion percentage calculations."""
        for completed in range(0, 5):
            batch = BatchJob(
                id=uuid.uuid4(),
                batch_type="model_evaluation",
                name=f"Batch {completed}",
                description=f"Batch {completed}",
                status="processing",
                total_models=4,
                completed_models=completed,
                failed_models=0,
                completion_percentage=int(completed / 4 * 100),
                created_at="2024-01-15T10:00:00Z",
            )
            expected = int(completed / 4 * 100)
            assert batch.completion_percentage == expected

    def test_model_run_with_zero_score(self):
        """Test model run with zero overall_score."""
        model_run = ModelRun(
            model_id="test",
            model_name="Test Model",
            vendor_name="Test",
            status="completed",
            overall_score=0.0,
        )
        assert model_run.overall_score == 0.0

    def test_model_run_with_perfect_score(self):
        """Test model run with perfect score."""
        model_run = ModelRun(
            model_id="test",
            model_name="Test Model",
            vendor_name="Test",
            status="completed",
            overall_score=1.0,
        )
        assert model_run.overall_score == 1.0
