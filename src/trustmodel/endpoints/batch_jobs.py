"""
Batch jobs endpoint wrapper for the TrustModel SDK.
"""

from typing import TYPE_CHECKING, Any, Optional, Union
from uuid import UUID

from ..models.batch_job import BatchJob, BatchJobCreate, BatchJobList, ModelSpecification

if TYPE_CHECKING:
    from ..client import TrustModelClient


class BatchJobsEndpoint:
    """
    Interface for batch job-related API endpoints.

    Provides methods to create, list, and monitor batch evaluation jobs for
    comparing multiple models in parallel.
    """

    def __init__(self, client: "TrustModelClient") -> None:
        self._client = client

    def create(
        self,
        batch_type: str,
        name: str,
        models: list[Union[dict[str, str], ModelSpecification]],
        evaluation_config: dict[str, Any],
        description: Optional[str] = None,
        categories: Optional[list[str]] = None,
        test_set_id: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> BatchJob:
        """
        Create a new batch evaluation job.

        A batch job allows you to evaluate multiple models in parallel using
        the same evaluation configuration and test set.

        Args:
            batch_type: Type of batch job ("model_evaluation" or "model_score_comparison")
            name: Human-readable name for the batch job
            models: List of models to evaluate, each with vendor_identifier and model_identifier
            evaluation_config: Configuration for evaluations (dict with type, etc)
            description: Optional description of the batch job
            categories: Optional list of assessment categories to evaluate
            test_set_id: Optional test set ID to use for all models
            api_key: Optional custom API key for BYOK (Bring Your Own Key) connections

        Returns:
            Created batch job details including ID, status, and progress

        Raises:
            APIError: If the batch job creation fails
            ValidationError: If vendor/model combinations are invalid
            InsufficientCreditsError: If account doesn't have enough credits

        Example:
            >>> batch = client.batch_jobs.create(
            ...     batch_type="model_evaluation",
            ...     name="GPT vs Claude Comparison",
            ...     models=[
            ...         {"vendor_identifier": "openai", "model_identifier": "gpt-4"},
            ...         {"vendor_identifier": "anthropic", "model_identifier": "claude-3-opus"},
            ...     ],
            ...     evaluation_config={
            ...         "type": "comprehensive",
            ...     },
            ...     categories=["safety", "bias"],
            ...     description="Compare GPT-4 and Claude-3 on safety and bias"
            ... )
            >>> print(f"Batch {batch.id} created with {batch.total_models} models")
        """
        models_data = []
        for model in models:
            if isinstance(model, dict):
                models_data.append(model)
            elif isinstance(model, ModelSpecification):
                models_data.append(model.model_dump())
            else:
                models_data.append({"vendor_identifier": model.vendor_identifier, "model_identifier": model.model_identifier})

        request_data: dict[str, Any] = {
            "batch_type": batch_type,
            "name": name,
            "models": models_data,
            "evaluation_config": evaluation_config,
        }

        if description:
            request_data["description"] = description

        if categories:
            request_data["categories"] = categories

        if test_set_id:
            request_data["test_set_id"] = test_set_id

        if api_key:
            request_data["api_key"] = api_key

        response = self._client.post("/sdk/v1/batch-jobs/", data=request_data)
        return BatchJob(**response)

    def list(
        self,
        batch_type: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> BatchJobList:
        """
        List batch jobs for the authenticated user.

        Returns a paginated list of batch jobs with optional filtering
        by batch type and status.

        Args:
            batch_type: Filter by batch type ("model_evaluation" or "model_score_comparison")
            status: Filter by status ("pending", "processing", "completed", "failed", etc)
            limit: Maximum number of results to return (default 20)
            offset: Number of results to skip for pagination (default 0)

        Returns:
            Paginated list of batch jobs

        Raises:
            APIError: If the request fails

        Example:
            >>> # Get all batch jobs
            >>> jobs = client.batch_jobs.list()
            >>> print(f"Total jobs: {jobs.count}")

            >>> # Get only completed jobs
            >>> completed = client.batch_jobs.list(status="completed")
            >>> for job in completed.results:
            ...     print(f"{job.name}: {job.completion_percentage}%")

            >>> # Paginate through results
            >>> for i in range(0, 100, 20):
            ...     page = client.batch_jobs.list(limit=20, offset=i)
            ...     if not page.results:
            ...         break
        """
        params: dict[str, Any] = {
            "limit": limit,
            "offset": offset,
        }

        if batch_type:
            params["batch_type"] = batch_type

        if status:
            params["status"] = status

        response = self._client.get("/sdk/v1/batch-jobs/", params=params)
        return BatchJobList(**response)

    def get(self, batch_job_id: str | UUID) -> BatchJob:
        """
        Get detailed status of a batch job.

        Returns complete information about a batch job including:
        - Overall progress (completion_percentage, completed_models, failed_models)
        - Per-model results (scores for each model)
        - Cross-model summary (comparison metrics)
        - Individual model run details with status and errors

        Args:
            batch_job_id: UUID of the batch job to retrieve

        Returns:
            Complete batch job details including all model runs

        Raises:
            APIError: If the batch job doesn't exist or retrieval fails

        Example:
            >>> batch = client.batch_jobs.get("550e8400-e29b-41d4-a716-446655440000")
            >>> print(f"Status: {batch.status}")
            >>> print(f"Progress: {batch.completion_percentage}%")
            >>> print(f"Models completed: {batch.completed_models}/{batch.total_models}")

            >>> # Check individual model results
            >>> for run in batch.model_runs:
            ...     if run.status == "completed":
            ...         print(f"{run.model_name}: {run.overall_score}")
            ...     else:
            ...         print(f"{run.model_name}: {run.status}")
        """
        batch_job_id_str = str(batch_job_id)
        response = self._client.get(f"/sdk/v1/batch-jobs/{batch_job_id_str}/")
        return BatchJob(**response)

    def list_by_status(
        self,
        status: str,
        limit: int = 20,
        offset: int = 0,
    ) -> BatchJobList:
        """
        Get batch jobs filtered by a specific status.

        Convenience method for filtering by status only.

        Args:
            status: Job status to filter by
            limit: Maximum number of results
            offset: Pagination offset

        Returns:
            Filtered batch job list

        Example:
            >>> processing = client.batch_jobs.list_by_status("processing")
            >>> for job in processing.results:
            ...     print(f"{job.name}: {job.completion_percentage}% complete")
        """
        return self.list(status=status, limit=limit, offset=offset)

    def list_by_type(
        self,
        batch_type: str,
        limit: int = 20,
        offset: int = 0,
    ) -> BatchJobList:
        """
        Get batch jobs filtered by a specific batch type.

        Convenience method for filtering by batch type only.

        Args:
            batch_type: Batch type to filter by
            limit: Maximum number of results
            offset: Pagination offset

        Returns:
            Filtered batch job list

        Example:
            >>> comparisons = client.batch_jobs.list_by_type("model_score_comparison")
            >>> print(f"Found {comparisons.count} comparison jobs")
        """
        return self.list(batch_type=batch_type, limit=limit, offset=offset)
