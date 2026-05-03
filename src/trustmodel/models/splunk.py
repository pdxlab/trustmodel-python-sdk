"""
Splunk integration data models.

Used by ``trustmodel.endpoints.splunk.SplunkEndpoint`` to validate the local
HEC configuration and shape the payload sent to a customer's Splunk HTTP
Event Collector (HEC).

TRUS-792 (Splunk Integration EPIC TRUS-783).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from trustmodel.compat import BaseModel, Field


# ---------------------------------------------------------------------------
# Sourcetype constants
# ---------------------------------------------------------------------------


class SplunkSourceType:
    """Canonical sourcetype names — must match ``TA-trustmodel`` props.conf."""

    EVALUATION = "trustmodel:evaluation"
    GUARDRAIL = "trustmodel:guardrail"
    SHADOW_AI = "trustmodel:shadow_ai"
    REDTEAM = "trustmodel:redteam"
    DATASCAN = "trustmodel:datascan"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class SplunkHECConfig(BaseModel):
    """Configuration for a customer's Splunk HTTP Event Collector.

    Direct-push configuration. The SDK posts events straight to the customer's
    Splunk HEC; no TrustModel backend hop. Mirror of the server-side
    ``aurora-metrics-v2`` ``SplunkHECConfig`` so customers can use either path
    interchangeably.
    """

    hec_url: str = Field(
        ..., description="Splunk HEC base URL, e.g. https://splunk.customer.com:8088"
    )
    hec_token: str = Field(..., description="HEC token (UUID)")
    index: Optional[str] = Field(
        default=None, description="Default Splunk index (uses HEC token's default if omitted)"
    )
    source: str = Field(default="trustmodel", description="Default `source` field")
    host: str = Field(default="trustmodel-sdk", description="Default `host` field")
    verify_tls: bool = Field(default=True, description="Verify TLS certs (set False for self-signed)")
    timeout_secs: float = Field(default=10.0, description="Per-request timeout in seconds")


class SplunkSearchConfig(BaseModel):
    """Configuration for Splunk's REST search API.

    Used by ``client.splunk.query()`` to run SPL searches against the
    customer's Splunk Enterprise / Cloud Platform. Optional — only required
    if the caller will run searches via the SDK.
    """

    search_url: str = Field(
        ..., description="Splunk search REST URL, e.g. https://splunk.customer.com:8089"
    )
    search_token: str = Field(..., description="Splunk auth token (Bearer)")
    verify_tls: bool = Field(default=True, description="Verify TLS certs")
    timeout_secs: float = Field(default=30.0, description="Per-request timeout")


# ---------------------------------------------------------------------------
# Send / response models
# ---------------------------------------------------------------------------


class SplunkSendResult(BaseModel):
    """Result of a single ``client.splunk.send_event`` call."""

    accepted: bool = Field(..., description="Whether the HEC accepted the event")
    status_code: int = Field(..., description="HTTP status code from HEC")
    text: Optional[str] = Field(default=None, description="HEC response body (if any)")


class SplunkConnectionTest(BaseModel):
    """Result of validating an HEC connection."""

    valid: bool = Field(..., description="Whether the HEC URL + token are reachable and accept events")
    status_code: Optional[int] = Field(default=None, description="HTTP status from validation request")
    error: Optional[str] = Field(default=None, description="Error message if invalid")


class SplunkQueryResult(BaseModel):
    """Result of a Splunk SPL search via ``client.splunk.query``."""

    sid: Optional[str] = Field(default=None, description="Search job ID (Splunk SID)")
    results: list[Dict[str, Any]] = Field(
        default_factory=list, description="Search result rows (key/value)"
    )
    is_done: bool = Field(default=True, description="Whether the search is finalised")


__all__ = [
    "SplunkSourceType",
    "SplunkHECConfig",
    "SplunkSearchConfig",
    "SplunkSendResult",
    "SplunkConnectionTest",
    "SplunkQueryResult",
]
