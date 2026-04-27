"""
TrustModel Telemetry — auto-capture AI agent calls via OpenTelemetry.

Requires the `telemetry` extra:
    pip install "trustmodel[telemetry]"

Usage:
    from trustmodel.telemetry import auto_init
    auto_init(api_key="tm-...", agent_id="my-agent")
"""

try:
    import opentelemetry  # noqa: F401
except ImportError as exc:
    raise ImportError(
        "TrustModel telemetry requires extra dependencies. "
        'Install with: pip install "trustmodel[telemetry]"'
    ) from exc

from .auto_init import auto_init, flush

__all__ = ["auto_init", "flush"]
