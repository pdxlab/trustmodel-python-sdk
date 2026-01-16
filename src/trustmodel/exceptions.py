"""
Custom exceptions for the TrustModel SDK.
"""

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
    """Raised when a requested evaluation is not found."""

    pass


class ConnectionValidationError(TrustModelError):
    """Raised when custom endpoint connection validation fails."""

    pass