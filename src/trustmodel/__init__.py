"""
TrustModel Python SDK

Official Python SDK for the TrustModel AI evaluation platform.
Provides a simple interface to evaluate AI models and retrieve results.
"""

try:
    from importlib.metadata import PackageNotFoundError, version
except ImportError:
    # Python < 3.8 fallback
    from importlib_metadata import (  # type: ignore[import-not-found, no-redef, assignment, unused-ignore]
        PackageNotFoundError,
        version,
    )

from .client import TrustModelClient
from .exceptions import (
    AgentCertInvalidRunTypeError,
    AgentCertRunNotCompletedError,
    APIError,
    AuthenticationError,
    ConnectionValidationError,
    EdgeRefusedError,
    EdgeUnreachableError,
    EvaluationNotFoundError,
    InsufficientCreditsError,
    RateLimitError,
    ResponseParsingError,
    TrustModelError,
    ValidationError,
)
from .models.guardrails import Decision
from .oauth import (
    OAuthClientCredentials,
    PKCEAuthorizationCode,
    PKCEChallenge,
    Scopes,
    generate_pkce_pair,
)
from .scan import quick_scan

try:
    __version__ = version("trustmodel")
except PackageNotFoundError:
    # Package not installed, use fallback
    __version__ = "0.1.0"

# Telemetry (auto_init) is an optional feature.
# Install with: pip install "trustmodel[telemetry]"
# If telemetry deps are missing, importing the SDK still works.
try:
    from .telemetry import auto_init  # noqa: F401

    _HAS_TELEMETRY = True
except ImportError:
    _HAS_TELEMETRY = False

__all__ = [
    "TrustModelClient",
    "TrustModelError",
    "AuthenticationError",
    "APIError",
    "RateLimitError",
    "ValidationError",
    "InsufficientCreditsError",
    "ConnectionValidationError",
    "EdgeRefusedError",
    "EdgeUnreachableError",
    "EvaluationNotFoundError",
    "ResponseParsingError",
    "AgentCertInvalidRunTypeError",
    "AgentCertRunNotCompletedError",
    "Decision",
    "OAuthClientCredentials",
    "PKCEAuthorizationCode",
    "PKCEChallenge",
    "generate_pkce_pair",
    "Scopes",
    "quick_scan",
]
if _HAS_TELEMETRY:
    __all__.append("auto_init")
