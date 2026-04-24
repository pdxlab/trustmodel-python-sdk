"""
TrustModel Telemetry — auto-capture AI agent calls via OpenTelemetry.

Usage:
    from trustmodel.telemetry import auto_init
    auto_init(api_key="tm-...")
"""

from .auto_init import auto_init, flush

__all__ = ["auto_init", "flush"]
