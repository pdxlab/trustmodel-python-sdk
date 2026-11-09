"""
Custom exceptions for the TrustModel SDK.
"""

from __future__ import annotations

from typing import Any, Dict, Optional


class TrustModelError(Exception):
    """Base exception for all TrustModel SDK errors."""

    def __init__(self, message: str, response: Optional[Dict[str, Any]] = None) -> None:
        self.message = message
        self.response = response
        super().__init__(message)


class AuthenticationError(TrustModelError):
    """Raised when API key authentication fails."""

    pass


class APIError(TrustModelError):
    """Raised when the API returns an error response."""

    def __init__(
        self,
        message: str,
        status_code: int,
        response: Optional[Dict[str, Any]] = None,
        error_code: Optional[str] = None,
    ) -> None:
        self.status_code = status_code
        self.error_code = error_code
        super().__init__(message, response)


class RateLimitError(APIError):
    """Raised when rate limit is exceeded."""

    pass


class ValidationError(TrustModelError):
    """Raised when input validation fails."""

    pass


class InsufficientCreditsError(APIError):
    """Raised when the API key has insufficient credits."""

    def __init__(
        self,
        message: str,
        credits_required: int,
        credits_remaining: int,
        response: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.credits_required = credits_required
        self.credits_remaining = credits_remaining
        super().__init__(message, 402, response, "insufficient_credits")


class ModelNotFoundError(APIError):
    """Raised when a requested model is not found."""

    pass


class EvaluationNotFoundError(APIError):
    """Raised when a requested evaluation is not found.

    TRUS-1643: also raised by ``client.agentcert.issue()`` when the mint
    endpoint returns 400 with ``code=evaluation_run_not_found`` (i.e. the
    run id exists globally but not in the caller's org).
    """

    pass


class AgentCertInvalidRunTypeError(APIError):
    """Raised when ``client.agentcert.issue()`` targets a run whose ``run_type``
    is not certifiable as an agent (TRUS-1643).

    Only ``agent-evaluation-run`` and ``agentic-trace-run`` are accepted by
    the mint endpoint; ``standard-run`` / ``leaderboard-run`` /
    ``data-scan-run`` / ``rag-corpus-run`` all raise this error. Callers
    should catch this to surface a "pick an Agent Evaluation run"
    message rather than a generic 400.
    """

    pass


class AgentCertRunNotCompletedError(APIError):
    """Raised when ``client.agentcert.issue()`` targets an eval run that has
    not reached ``status=completed`` yet (TRUS-1643).

    The mint endpoint requires a terminal-successful run so the score
    snapshot is stable. Callers should wait for the run to complete (or
    poll) before retrying.
    """

    pass


class ConnectionValidationError(APIError):
    """
    Raised when BYOK or custom endpoint connection validation fails.

    This error is raised when the API validates the connection to a third-party
    provider (BYOK) or custom endpoint before creating an evaluation, and the
    validation fails.

    Attributes:
        message: Human-readable error message
        status_code: HTTP status code (typically 400)
        validation_details: Dict containing validation failure details including
            is_valid, message, and details (status_code, vendor, model)
        error_code: Always "connection_validation_failed"
    """

    def __init__(
        self,
        message: str,
        status_code: int = 400,
        response: Optional[Dict[str, Any]] = None,
        validation_details: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.validation_details = validation_details or {}
        super().__init__(message, status_code, response, "connection_validation_failed")


class EdgeUnreachableError(TrustModelError):
    """
    Raised by ``client.guardrails.decide()`` when no transport produced a
    decision and none of them *answered*:

      * ``fail_mode == "closed"`` (the default — fail-safe) and Edge, or
        Aurora, could not be reached; or
      * either mode, when the failure carried no evidence of a network
        outage (TRUS-2170): a host name that does not exist, a TLS failure,
        or an error with no recognizable cause, on Edge or on Aurora. Such a
        failure may never have reached the server, so it does not fail open.

    The decision was *not* made. Callers should treat this as a hard
    failure of the policy enforcement layer and refuse to proceed with
    the tool call (the same as a ``"deny"`` verdict would).

    With ``fail_mode="open"``, a genuine outage (refused, reset or timed-out
    connection, unreachable host or network, temporary DNS failure) returns
    a synthetic ``Decision(verdict="allow", rule_id="fail_open", ...)``
    instead. An Edge that answered raises :class:`EdgeRefusedError`.

    Attributes:
        last_error: The internal transport error behind the failure, if
            any. Its message carries exception class and error-code names
            only; the original exception is on ``last_error.cause``.
    """

    def __init__(self, message: str, last_error: Optional[Exception] = None) -> None:
        self.last_error = last_error
        super().__init__(message)


class EdgeRefusedError(TrustModelError):
    """
    Raised by ``client.guardrails.decide()`` when Edge *answered* without a
    usable decision and no Aurora decision replaced it (TRUS-2170):

      * any HTTP status other than 2xx — 401 for a revoked or rotated
        credential, 403, 429, 5xx (including Edge's own 503 for a cold policy
        cache), a 3xx (redirects from Edge are not followed) — even if the
        connection dropped while the body was being read;
      * a 2xx whose body could not be read, is not a JSON object, or carries
        no valid verdict.

    Raised in **both** fail modes. An answer is a decision about this call,
    not an outage, so ``fail_mode="open"`` never turns it into an allow.
    Same rule as the Node SDK's ``edge_refused`` and the MCP server's
    guardrails tool.

    Deliberately not a subclass of :class:`EdgeUnreachableError`, so a
    caller can tell "Edge refused" from "Edge was down". Treat both as a
    refusal to run the tool call.

    Attributes:
        status_code: The HTTP status Edge answered with. ``None`` for a
            malformed 2xx reply, and for an error status the client's retry
            adapter consumed and the SDK could not recover.
        last_error: The internal transport error. Edge's reply body is on
            ``last_error.response_text``, never in the message.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        last_error: Optional[Exception] = None,
    ) -> None:
        self.status_code = status_code
        self.last_error = last_error
        super().__init__(message)


class ResponseParsingError(APIError):
    """Raised when a successful response cannot be parsed into its model.

    The HTTP call succeeded; the body did not match the model - most often a
    run status this SDK's ``EvaluationStatus`` enum predates, or a field the
    server reshaped. pydantic signals that with a ``ValidationError``, which is
    not a ``TrustModelError``, so it escapes every consumer's existing
    ``except TrustModelError`` and surfaces as a raw traceback. Raising this
    instead means a shape drift is handled by the error path callers already
    have.

    Attributes:
        model_name: Name of the model class that could not be built.
        original_error: The underlying parse error, kept for callers that want
            the full pydantic detail. Note that its string form embeds the
            offending response values, so ``str(self)`` deliberately reports
            only the field locations and error types - log this exception, not
            ``original_error``.
    """

    def __init__(
        self,
        message: str,
        model_name: str,
        original_error: Optional[Exception] = None,
        status_code: int = 200,
    ) -> None:
        self.model_name = model_name
        self.original_error = original_error
        # `200` is a placeholder meaning "some 2xx we did not record", not a
        # measurement — `create` returns 201. Reporting the real status needs the
        # client to thread it through to `_parse`, which returns parsed JSON and
        # not the response object, so it is a wider change than this one. Prefer
        # `error_code` over `status_code` when branching on this exception.
        super().__init__(message, status_code, None, "response_parsing_failed")
