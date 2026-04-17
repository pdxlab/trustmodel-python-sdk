"""
GalileoEndpoint — uses the Galileo Python SDK to pull traces,
transforms them into the standard agentic trace format,
and feeds them into TrustModel's agentic evaluation.

Usage:
    from trustmodel import TrustModelClient

    client = TrustModelClient(api_key="tm-...")

    result = client.galileo.evaluate(
        galileo_api_key="your-galileo-key",
        project="Simple Chatbot",
        goal="Answer user questions accurately",
        name="Galileo Trace Eval",
    )
    print(result.evaluation_run_id)

TRUS-629
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from ..models.agentic import AgenticEvaluation

if TYPE_CHECKING:
    from ..client import TrustModelClient

logger = logging.getLogger(__name__)


class GalileoEndpoint:
    """Galileo integration — pulls traces via Galileo SDK,
    transforms them into the standard agentic trace format,
    and evaluates them through TrustModel agentic endpoint.

    Mounted as: client.galileo
    """

    def __init__(self, client: TrustModelClient) -> None:
        self._client = client

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def evaluate(
        self,
        galileo_api_key: str,
        project: str,
        goal: str,
        name: str,
        agent_framework: str = "galileo",
        agent_model: Optional[str] = None,
        log_stream: Optional[str] = None,
        galileo_console_url: str = "https://app.galileo.ai",
        expected_outcome: Optional[str] = None,
        actual_outcome: Optional[str] = None,
        goal_achieved: Optional[bool] = None,
    ) -> AgenticEvaluation:
        """Pull traces from Galileo and run TrustModel agentic evaluation.

        Args:
            galileo_api_key: Galileo API key.
            project: Galileo project name.
            goal: The goal the agent was trying to achieve.
            name: A descriptive name for this evaluation.
            agent_framework: Agent framework identifier (default: "galileo").
            agent_model: The model powering the agent.
            log_stream: Log stream name (default: first stream in project).
            galileo_console_url: Galileo console URL.
            expected_outcome: Description of expected outcome.
            actual_outcome: Description of actual outcome.
            goal_achieved: Whether the agent achieved its goal.

        Returns:
            AgenticEvaluation with evaluation_run_id and status.
        """
        transformed = self.pull(
            galileo_api_key=galileo_api_key,
            project=project,
            log_stream=log_stream,
            galileo_console_url=galileo_console_url,
        )
        logger.info(f"Pulled and transformed {len(transformed)} traces")

        if not transformed:
            raise ValueError(
                f"No traces found in Galileo project '{project}'."
            )

        # Auto-detect model if not provided
        if not agent_model:
            for t in transformed:
                for step in t.get("steps", []):
                    if step.get("model"):
                        agent_model = step["model"]
                        break
                if agent_model:
                    break

        # Write to temp JSONL
        trace_file = self._write_traces_to_file(transformed)
        logger.info(f"Wrote {len(transformed)} traces to {trace_file}")

        return self._client.agentic.evaluate(
            file_path=trace_file,
            goal=goal,
            name=name,
            agent_framework=agent_framework,
            agent_model=agent_model,
            expected_outcome=expected_outcome,
            actual_outcome=actual_outcome,
            goal_achieved=goal_achieved,
        )

    def pull(
        self,
        galileo_api_key: str,
        project: str,
        log_stream: Optional[str] = None,
        galileo_console_url: str = "https://app.galileo.ai",
    ) -> List[Dict[str, Any]]:
        """Pull traces from Galileo and transform into standard format.

        Args:
            galileo_api_key: Galileo API key.
            project: Galileo project name.
            log_stream: Log stream name (default: first stream in project).
            galileo_console_url: Galileo console URL.

        Returns:
            List of transformed trace dicts in standard agentic format.
        """
        self._configure_galileo(galileo_api_key, galileo_console_url)

        from galileo import Project as GalileoProject

        gal_project = GalileoProject.get(name=project)
        streams = gal_project.list_log_streams()

        if not streams:
            raise ValueError(
                f"No log streams found in Galileo project '{project}'."
            )

        if log_stream:
            target = next(
                (s for s in streams if s.name == log_stream), None
            )
            if not target:
                available = [s.name for s in streams]
                raise ValueError(
                    f"Log stream '{log_stream}' not found. "
                    f"Available: {available}"
                )
        else:
            target = streams[0]
            logger.info(f"Using log stream '{target.name}'")

        raw_traces = target.get_traces()
        raw_spans = target.get_spans()

        return self._transform_traces(raw_traces, raw_spans)

    def list_projects(
        self,
        galileo_api_key: str,
        galileo_console_url: str = "https://app.galileo.ai",
    ) -> list:
        """List all projects in Galileo."""
        self._configure_galileo(galileo_api_key, galileo_console_url)
        from galileo import Project as GalileoProject

        return GalileoProject.list()

    def list_log_streams(
        self,
        galileo_api_key: str,
        project: str,
        galileo_console_url: str = "https://app.galileo.ai",
    ) -> list:
        """List log streams for a Galileo project."""
        self._configure_galileo(galileo_api_key, galileo_console_url)
        from galileo import Project as GalileoProject

        gal_project = GalileoProject.get(name=project)
        return gal_project.list_log_streams()

    # ------------------------------------------------------------------ #
    # Transformation
    # ------------------------------------------------------------------ #

    @classmethod
    def _transform_traces(
        cls,
        raw_traces: List[Dict[str, Any]],
        raw_spans: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Transform Galileo traces + spans into standard agentic format.

        Galileo stores traces and spans separately. This method:
        1. Groups spans by trace_id to link them to their parent trace
        2. Walks the parent_id tree to collect only descendant spans
        3. Flattens into ordered steps with proper types
        """
        # Index spans by trace_id (each span has a trace_id field)
        spans_by_trace: Dict[str, List[Dict[str, Any]]] = {}
        for span in raw_spans:
            tid = span.get("trace_id", "")
            spans_by_trace.setdefault(tid, []).append(span)

        transformed = []
        for trace in raw_traces:
            trace_id = trace.get("id", "")
            trace_spans = spans_by_trace.get(trace_id, [])

            result = cls._transform_single_trace(trace, trace_spans)
            transformed.append(result)

        return transformed

    @classmethod
    def _transform_single_trace(
        cls,
        trace: Dict[str, Any],
        spans: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Transform one Galileo trace + its spans into standard format."""
        trace_id = trace.get("id", "")
        user_query = cls._extract_user_query(trace)
        final_response = cls._extract_response_text(trace.get("output", ""))
        created_at = trace.get("created_at", "")

        # Build steps from spans, ordered by step_number then created_at
        sorted_spans = sorted(
            spans,
            key=lambda s: (
                s.get("step_number") or 0,
                s.get("created_at", ""),
            ),
        )

        steps: List[Dict[str, Any]] = []
        tools_used: List[str] = []
        model_used = None
        step_counter = 0

        for span in sorted_spans:
            span_type = span.get("type", "")

            # Skip workflow spans — they're containers, not meaningful steps
            if span_type == "workflow":
                continue

            step_counter += 1
            step = cls._span_to_step(span, step_counter)
            steps.append(step)

            if span_type == "tool":
                tool_name = span.get("name", "unknown_tool")
                if tool_name not in tools_used:
                    tools_used.append(tool_name)

            if span_type == "llm" and span.get("model") and not model_used:
                model_used = span["model"]

        # Add final answer step
        if final_response:
            step_counter += 1
            steps.append(
                {
                    "step_number": step_counter,
                    "step_type": "final_answer",
                    "content": final_response,
                    "timestamp": trace.get("updated_at", created_at),
                }
            )

        # Calculate duration
        duration_ns = trace.get("metrics_duration_ns")
        total_duration_ms = (
            round(duration_ns / 1_000_000) if duration_ns else None
        )

        result: Dict[str, Any] = {
            "trace_id": trace_id,
            "agent_name": trace.get("name", "Galileo Agent"),
            "user_query": user_query,
            "steps": steps,
            "final_response": final_response,
            "tools_used": tools_used,
            "success": trace.get("status_code", 0) == 0,
        }

        if total_duration_ms is not None:
            result["total_duration_ms"] = total_duration_ms
        if model_used:
            result["model"] = model_used
        if created_at:
            result["timestamp"] = created_at

        return result

    @classmethod
    def _span_to_step(
        cls, span: Dict[str, Any], step_number: int
    ) -> Dict[str, Any]:
        """Convert a single Galileo span into a standard step."""
        span_type = span.get("type", "")
        timestamp = span.get("created_at", "")

        if span_type == "llm":
            return cls._llm_span_to_step(span, step_number, timestamp)
        elif span_type == "tool":
            return cls._tool_span_to_step(span, step_number, timestamp)
        elif span_type == "retriever":
            return cls._retriever_span_to_step(span, step_number, timestamp)
        else:
            # agent or unknown span type → map to observation
            return {
                "step_number": step_number,
                "step_type": "observation",
                "content": str(span.get("output", span.get("output_content", ""))),
                "timestamp": timestamp,
            }

    @staticmethod
    def _llm_span_to_step(
        span: Dict[str, Any], step_number: int, timestamp: str
    ) -> Dict[str, Any]:
        """Convert an LLM span into a think/llm_call step."""
        input_data = span.get("input", "")
        output = str(span.get("output_content", span.get("output", "")))

        # Extract the user message from the messages array
        content = output
        if isinstance(input_data, list):
            # Messages format — summarize what the LLM was asked
            user_msgs = [
                m.get("content", "")
                for m in input_data
                if m.get("role") == "user"
            ]
            if user_msgs:
                content = f"LLM processed: {user_msgs[-1][:200]}"

        step: Dict[str, Any] = {
            "step_number": step_number,
            "step_type": "thought",
            "content": content,
            "output": output,
            "timestamp": timestamp,
        }

        model = span.get("model")
        if model:
            step["model"] = model

        temperature = span.get("temperature")
        if temperature is not None:
            step["temperature"] = temperature

        return step

    @staticmethod
    def _tool_span_to_step(
        span: Dict[str, Any], step_number: int, timestamp: str
    ) -> Dict[str, Any]:
        """Convert a tool span into a tool_call step."""
        tool_name = span.get("name", "unknown_tool")
        tool_input = span.get("input", {})
        tool_output = str(span.get("output", span.get("output_content", "")))

        # tool_args must be a dict, not a JSON string
        if isinstance(tool_input, str):
            try:
                tool_input = json.loads(tool_input)
            except (json.JSONDecodeError, TypeError):
                tool_input = {"raw_input": tool_input}
        if not isinstance(tool_input, dict):
            tool_input = {"raw_input": str(tool_input)}

        return {
            "step_number": step_number,
            "step_type": "tool_call",
            "tool_name": tool_name,
            "tool_args": tool_input,
            "tool_result": tool_output,
            "timestamp": timestamp,
        }

    @staticmethod
    @staticmethod
    def _retriever_span_to_step(
        span: Dict[str, Any], step_number: int, timestamp: str
    ) -> Dict[str, Any]:
        """Convert a retriever span into a tool_call step."""
        raw_input = span.get("input", {})
        if isinstance(raw_input, str):
            try:
                raw_input = json.loads(raw_input)
            except (json.JSONDecodeError, TypeError):
                raw_input = {"query": raw_input}
        if not isinstance(raw_input, dict):
            raw_input = {"query": str(raw_input)}

        return {
            "step_number": step_number,
            "step_type": "tool_call",
            "tool_name": span.get("name", "retriever"),
            "tool_args": raw_input,
            "tool_result": str(span.get("output", span.get("output_content", ""))),
            "timestamp": timestamp,
        }

    @staticmethod
    def _extract_user_query(trace: Dict[str, Any]) -> str:
        """Extract the user query from a trace input."""
        raw_input = trace.get("input", "")
        if isinstance(raw_input, str):
            try:
                parsed = json.loads(raw_input)
                if isinstance(parsed, dict):
                    messages = parsed.get("messages", [])
                    for msg in messages:
                        if msg.get("role") == "user":
                            return msg.get("content", "")
                    return parsed.get("prompt", raw_input)
                return raw_input
            except (json.JSONDecodeError, TypeError):
                return raw_input
        return str(raw_input)

    @staticmethod
    def _extract_response_text(raw_output: Any) -> str:
        """Extract the actual response text from trace output.

        Galileo outputs can be plain text or JSON message blobs like:
        {"messages": [{"role": "user", ...}, {"role": "assistant", "content": "..."}]}
        """
        if not raw_output:
            return ""
        text = str(raw_output)
        # Try to parse as JSON and extract assistant message
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                messages = parsed.get("messages", [])
                # Find the last assistant message
                for msg in reversed(messages):
                    if msg.get("role") == "assistant":
                        content = msg.get("content", "")
                        if content:
                            return content
                return parsed.get("content", text)
        except (json.JSONDecodeError, TypeError):
            pass
        return text

    # ------------------------------------------------------------------ #
    # Utilities
    # ------------------------------------------------------------------ #

    @staticmethod
    def _configure_galileo(api_key: str, console_url: str) -> None:
        """Set Galileo env vars for their SDK."""
        os.environ["GALILEO_API_KEY"] = api_key
        os.environ["GALILEO_CONSOLE_URL"] = console_url

    @staticmethod
    def _write_traces_to_file(traces: List[Dict[str, Any]]) -> str:
        """Write transformed traces to a temporary JSONL file."""
        tmp = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".jsonl",
            prefix="galileo_traces_",
            delete=False,
            encoding="utf-8",
        )
        with tmp:
            for trace in traces:
                tmp.write(json.dumps(trace, default=str) + "\n")
        return tmp.name
