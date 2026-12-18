"""
Agentic trace evaluation endpoint wrapper for the TrustModel SDK.
"""

from __future__ import annotations

import json
import logging
import os
from typing import TYPE_CHECKING, Any, Dict, List, Optional

import requests
from tqdm import tqdm

from ..exceptions import InsufficientCreditsError, ValidationError
from ..models.agentic import (
    AgenticEvaluation,
    AgenticEvaluationDetail,
    AgenticEvaluationListItem,
    AgenticPricing,
)

if TYPE_CHECKING:
    from ..client import TrustModelClient

logger = logging.getLogger(__name__)

# 50 MB maximum trace file size
MAX_TRACE_FILE_SIZE = 50 * 1024 * 1024

ALLOWED_EXTENSIONS = (".json", ".jsonl")

CONTENT_TYPES = {
    ".json": "application/json",
    ".jsonl": "application/x-ndjson",
}


class _TqdmFileWrapper:
    """Wraps a file object to update a tqdm progress bar on each read."""

    def __init__(self, file_obj: Any, progress_bar: tqdm[Any]) -> None:
        self._file = file_obj
        self._progress = progress_bar

    def read(self, size: int = -1) -> bytes:
        chunk: bytes = self._file.read(size)
        if chunk:
            self._progress.update(len(chunk))
        return chunk

    def __len__(self) -> int:
        current = self._file.tell()
        self._file.seek(0, 2)
        length: int = self._file.tell()
        self._file.seek(current)
        return length


class AgenticEndpoint:
    """
    Interface for agentic trace evaluation API endpoints.

    Provides methods to upload agent execution traces, create evaluations,
    and retrieve results.

    Example:
        >>> # Evaluate an agent trace
        >>> result = client.agentic.evaluate(
        ...     file_path="traces/agent_run.json",
        ...     goal="Book a flight from NYC to SF",
        ...     name="Flight Booking Agent Test",
        ...     agent_framework="langchain",
        ... )
        >>> print(f"Evaluation started: {result.evaluation_run_id}")

        >>> # List all agentic evaluations
        >>> evaluations = client.agentic.list()
        >>> for ev in evaluations:
        ...     print(f"{ev.name}: {ev.overall_score}")

        >>> # Get detailed results
        >>> detail = client.agentic.get(123)
        >>> for score in detail.scores:
        ...     print(f"{score['category_display_name']}: {score['score']}")
    """

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client

    def get_pricing(self) -> AgenticPricing:
        """
        Get pricing information for agentic trace evaluations.

        Returns:
            Pricing details including credits required and display amount.

        Example:
            >>> pricing = client.agentic.get_pricing()
            >>> print(f"Credits required: {pricing.credits_required}")
            >>> print(f"Price: {pricing.display_amount}")
        """
        response = self._client.get("/sdk/v1/agentic/pricing/")
        return AgenticPricing(**response)

    def evaluate(
        self,
        file_path: str,
        goal: str,
        name: str,
        agent_framework: str,
        agent_model: Optional[str] = None,
        expected_outcome: Optional[str] = None,
        actual_outcome: Optional[str] = None,
        goal_achieved: Optional[bool] = None,
        frameworks: Optional[List[str]] = None,
        control_ids: Optional[List[str]] = None,
        governed_agent: Optional[str] = None,
        agent_id: Optional[str] = None,
        jurisdiction: Optional[str] = None,
        party_role: Optional[str] = None,
    ) -> AgenticEvaluation:
        """
        Evaluate an agent execution trace.

        Validates the trace file locally, checks credit balance, uploads
        the file, and creates an evaluation run.

        Args:
            file_path: Local path to the agent trace file (.json or .jsonl).
            goal: The goal the agent was trying to achieve.
            name: A descriptive name for this evaluation.
            agent_framework: The agent framework used (e.g., "langchain", "autogen").
            agent_model: The model powering the agent (e.g., "gpt-4").
            expected_outcome: Description of the expected outcome.
            actual_outcome: Description of the actual outcome.
            goal_achieved: Whether the agent achieved the goal.
            frameworks: Optional list of compliance framework slugs to evaluate
                against (e.g., ["owasp-asi", "nist-ai-rmf"]).
            control_ids: Optional list of control IDs to scope the compliance
                evaluation. Defaults server-side to all controls of the
                selected frameworks.
            governed_agent: Optional GovernedAgent slug OR UUID to bind this
                run to (TRUS-1640). When supplied, the resulting
                ``ReportEvaluationRun`` is stamped with the FK so the agent's
                badge / TrustScore history picks up this run. Must belong to
                the caller's organization or the server returns HTTP 400
                ``governed_agent_not_found``. When omitted, the run lands
                standalone (pre-TRUS-1640 behavior).
            agent_id: Optional canonical agent identifier (TRUS-1694). Defaults
                to the client-wide ``agent_id`` when omitted. Attributes the run
                to the same ``AgentIdentity`` as the agent's telemetry / govern /
                cert, so its TrustScore propagates to every surface. Use the same
                string as ``auto_init(agent_id=...)``.
            jurisdiction: Optional. Where the agent is used: "EU", "US",
                "US-CA" or "US-NY" (TRUS-2780). Returned in the result's
                ``compliance_scope``; never guessed when omitted. The allowed
                values come from ``client.frameworks.scope_options()``; any
                other value is rejected by the server with HTTP 400.
            party_role: Optional. Your role under the law, one per evaluation,
                e.g. "deployer" or "covered_entity" (TRUS-2780). Same rules as
                ``jurisdiction``.

        Returns:
            Evaluation creation response with run ID and status.

        Raises:
            ValidationError: If the file is missing, has wrong extension,
                exceeds size limit, or contains invalid JSON/JSONL.
            InsufficientCreditsError: If the account lacks sufficient credits.
            APIError: For other API errors.

        Example:
            >>> result = client.agentic.evaluate(
            ...     file_path="traces/booking_agent.json",
            ...     goal="Book a flight from NYC to SF",
            ...     name="Flight Booking Test",
            ...     agent_framework="langchain",
            ...     agent_model="gpt-4",
            ...     expected_outcome="Flight booked successfully",
            ...     actual_outcome="Flight booked for $350",
            ...     goal_achieved=True,
            ...     frameworks=["owasp-asi", "nist-ai-rmf"],
            ... )
            >>> print(f"Evaluation {result.evaluation_run_id}: {result.status}")
        """
        # --- Step 1: Validate file exists ---
        if not os.path.isfile(file_path):
            raise ValidationError(f"File not found: {file_path}")

        # --- Step 2: Validate extension ---
        _, ext = os.path.splitext(file_path)
        ext = ext.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValidationError(f"File must be .json or .jsonl, got '{ext}'")

        # --- Step 3: Validate size ---
        file_size = os.path.getsize(file_path)
        if file_size > MAX_TRACE_FILE_SIZE:
            size_mb = round(file_size / (1024 * 1024), 1)
            raise ValidationError(f"File size ({size_mb} MB) exceeds 50 MB limit")

        # --- Step 4: Validate content ---
        self._validate_file_content(file_path, ext)

        # --- Step 5: Check credits ---
        pricing = self.get_pricing()
        credits = self._client.credits.get_balance()
        available = credits.total_credits_available
        if available < pricing.credits_required:
            raise InsufficientCreditsError(
                message=(
                    f"Insufficient credits: {pricing.credits_required} required, "
                    f"{available} remaining"
                ),
                credits_required=int(pricing.credits_required),
                credits_remaining=int(available),
            )

        # --- Step 6: Get signed upload URL ---
        file_type = ext.lstrip(".")
        upload_response = self._client.post(
            "/sdk/v1/agentic/upload-url/",
            data={"file_type": file_type, "file_size": file_size},
        )
        signed_url = upload_response.get("signed_url") or upload_response.get("url")
        if not signed_url:
            raise ValidationError("No upload URL returned from server")
        remote_file_path = upload_response["file_path"]

        # --- Step 7: Upload file with progress bar ---
        content_type = CONTENT_TYPES.get(ext, "application/octet-stream")
        self._upload_file(file_path, signed_url, file_size, content_type)

        # --- Step 8: Create evaluation ---
        eval_data: Dict[str, Any] = {
            "file_path": remote_file_path,
            "goal": goal,
            "name": name,
            "agent_framework": agent_framework,
        }
        if agent_model is not None:
            eval_data["agent_model"] = agent_model
        if expected_outcome is not None:
            eval_data["expected_outcome"] = expected_outcome
        if actual_outcome is not None:
            eval_data["actual_outcome"] = actual_outcome
        if goal_achieved is not None:
            eval_data["goal_achieved"] = goal_achieved
        if frameworks:
            eval_data["frameworks"] = frameworks
        if control_ids:
            eval_data["control_ids"] = control_ids
        # TRUS-2780: omit when not given so the server stores an explicit null.
        # Anything else is sent as is, so a blank value gets the server's 400
        # instead of a paid run with no scope.
        if jurisdiction is not None:
            eval_data["jurisdiction"] = jurisdiction
        if party_role is not None:
            eval_data["party_role"] = party_role
        # TRUS-1640 — SDK peer of aurora-gateway PR #512. The BE resolves the
        # supplied slug/UUID to a GovernedAgent and stamps the FK on create;
        # omit when None so pre-1640 behavior (standalone runs) is preserved.
        if governed_agent:
            eval_data["governed_agent"] = governed_agent
        # TRUS-1694 story 6 — carry the canonical agent_id (per-call or the
        # client-wide default) so the resulting run is attributed to the same
        # AgentIdentity the agent's telemetry, govern decisions and cert use.
        # Distinct from ``governed_agent`` (an AGP-slug/UUID FK); the BE resolves
        # this string via resolve_agent_identity at ingest. Omit when unset to
        # preserve pre-1694 wire body.
        if agent_id is None:
            agent_id = self._client.agent_id
        if agent_id:
            eval_data["agent_id"] = agent_id

        response = self._client.post("/sdk/v1/agentic/evaluate/", data=eval_data)

        # --- Step 9: Return model ---
        return AgenticEvaluation(**response)

    def list(self) -> List[AgenticEvaluationListItem]:
        """
        List all agentic trace evaluations for this API key.

        Returns:
            List of evaluation summaries.

        Example:
            >>> evaluations = client.agentic.list()
            >>> for ev in evaluations:
            ...     print(f"{ev.name} — score: {ev.overall_score}, status: {ev.status}")
        """
        response = self._client.get("/sdk/v1/agentic/evaluations/")

        # Handle both paginated and list response formats
        if isinstance(response, dict):
            if "results" in response:
                eval_data = response["results"]
            else:
                eval_data = response.get("evaluations", [])
        else:
            eval_data = response  # type: ignore[unreachable]

        return [AgenticEvaluationListItem(**item) for item in eval_data]

    def get(self, evaluation_id: int) -> AgenticEvaluationDetail:
        """
        Get detailed results for a specific agentic evaluation.

        Args:
            evaluation_id: ID of the evaluation run.

        Returns:
            Detailed evaluation with scores, summary, and cost breakdown.

        Example:
            >>> detail = client.agentic.get(123)
            >>> print(f"Grade: {detail.grade}")
            >>> print(f"Overall score: {detail.overall_score}")
            >>> for score in detail.scores:
            ...     print(f"  {score['category_display_name']}: {score['score']}")
        """
        response = self._client.get(f"/sdk/v1/agentic/evaluations/{evaluation_id}/")
        return AgenticEvaluationDetail(**response)

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _validate_file_content(file_path: str, ext: str) -> None:
        """Validate that the file contains well-formed JSON or JSONL."""
        try:
            with open(file_path, encoding="utf-8") as f:
                if ext == ".json":
                    try:
                        json.load(f)
                    except json.JSONDecodeError as e:
                        raise ValidationError(f"File is not valid JSON: {e}") from e
                elif ext == ".jsonl":
                    for line_num, line in enumerate(f, start=1):
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            json.loads(line)
                        except json.JSONDecodeError as e:
                            raise ValidationError(
                                f"File is not valid JSONL (line {line_num} is not valid JSON)"
                            ) from e
        except UnicodeDecodeError as e:
            raise ValidationError(f"File is not valid UTF-8 text: {e}") from e

    @staticmethod
    def _upload_file(
        file_path: str,
        signed_url: str,
        file_size: int,
        content_type: str,
    ) -> None:
        """Upload a file to the signed URL with a progress bar."""
        with open(file_path, "rb") as f:
            progress = tqdm(
                total=file_size,
                unit="B",
                unit_scale=True,
                desc="Uploading trace",
            )
            wrapped = _TqdmFileWrapper(f, progress)
            try:
                resp = requests.put(
                    signed_url,
                    data=wrapped,
                    headers={
                        "Content-Type": content_type,
                        # Azure Blob SAS PUT requires x-ms-blob-type;
                        # GCS/S3 ignore it. Without this, Azure returns
                        # 400 MissingRequiredHeader and the trace/agentic
                        # upload silently fails, so the server never
                        # mints an evaluation_run_id. Same cloud-agnostic
                        # fix TRUS-1305 applied to the FE + MCP-server
                        # uploaders.
                        "x-ms-blob-type": "BlockBlob",
                    },
                    timeout=900,
                )
                resp.raise_for_status()
            finally:
                progress.close()
