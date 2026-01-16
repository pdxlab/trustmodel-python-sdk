"""
TrustModel Python SDK

Official Python SDK for the TrustModel AI evaluation platform.
Provides a simple interface to evaluate AI models and retrieve results.
"""

from .client import TrustModelClient
from .exceptions import (
    APIError,
    AuthenticationError,
    InsufficientCreditsError,
    RateLimitError,
    TrustModelError,
    ValidationError,
)

__version__ = "0.1.0"
__all__ = [
    "TrustModelClient",
    "TrustModelError",
    "AuthenticationError",
    "APIError",
    "RateLimitError",
    "ValidationError",
    "InsufficientCreditsError",
]
