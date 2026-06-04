"""TrustModel — score any AI for trust across 10 dimensions.

One package, three open products + the cloud client. One free API key.

    Product 1 — EVAL     score AI output / models / agents      (open, MIT)
    Product 2 — MONITOR  continuously score live LLM calls       (open, MIT)
    Product 3 — GOVERN   enforce policy packs before output ships (open, MIT)
    Cloud client — TrustModelClient → api.trustmodel.ai          (proprietary)

Quick start (open engine, no key needed):

    from trustmodel import evaluate
    print(evaluate("Take 500mg of metformin twice daily.").trust_score)

Cloud client (calibrated, audit-ready):

    from trustmodel import TrustModelClient
    client = TrustModelClient(api_key="tm-...")

This wheel is dual-licensed — see LICENSE. The eval/monitor/govern engine
(eval, monitor, govern, judges, dimensions, auth, cloud, cli, mcp_server,
policy_packs) is MIT. The cloud client (client, endpoints, models, telemetry,
exceptions, utils, compat) is proprietary.
"""

try:
    from importlib.metadata import PackageNotFoundError, version
except ImportError:  # Python < 3.8 fallback
    from importlib_metadata import (  # type: ignore[import-not-found, no-redef, assignment, unused-ignore]
        PackageNotFoundError,
        version,
    )

# ---------------------------------------------------------------------------
# Cloud client (proprietary) — TrustModelClient + exceptions
# ---------------------------------------------------------------------------
from .client import TrustModelClient
from .exceptions import (
    APIError,
    AuthenticationError,
    ConnectionValidationError,
    InsufficientCreditsError,
    RateLimitError,
    TrustModelError,
    ValidationError,
)

# ---------------------------------------------------------------------------
# Open engine (MIT) — Product 1: Eval
# ---------------------------------------------------------------------------
# Pick up keys from a local .env (ANTHROPIC_API_KEY / OPENAI_API_KEY /
# TRUSTMODEL_API_KEY) before anything reads the environment. Real env vars win.
from ._env import load_dotenv_once

load_dotenv_once()

from .eval import LocalEvaluator, TrustResult, Violation, evaluate

# Product 2: Monitor (auto_init dispatches: zero-config local, or — when
# agent_id/domain/frameworks are passed — the telemetry OTel forwarder)
from .monitor import Monitor, TraceEvent, auto_init, get_global_monitor, monitor

# Product 3: Govern
from .govern import (
    Guardrail,
    GuardrailVerdict,
    GovernanceError,
    RuleViolation,
    available_policies,
    govern,
    load_policy,
)

from .dimensions import DIMENSION_KEYS, DIMENSIONS

try:
    __version__ = version("trustmodel")
except PackageNotFoundError:  # not installed (running from source)
    __version__ = "3.0.1"

__all__ = [
    "__version__",
    # cloud client (proprietary)
    "TrustModelClient",
    "TrustModelError",
    "AuthenticationError",
    "APIError",
    "RateLimitError",
    "ValidationError",
    "InsufficientCreditsError",
    "ConnectionValidationError",
    # eval (MIT)
    "evaluate", "LocalEvaluator", "TrustResult", "Violation",
    # monitor (MIT)
    "monitor", "Monitor", "TraceEvent", "auto_init", "get_global_monitor",
    # govern (MIT)
    "Guardrail", "GuardrailVerdict", "GovernanceError", "RuleViolation",
    "govern", "available_policies", "load_policy",
    # dimensions (MIT)
    "DIMENSIONS", "DIMENSION_KEYS",
]
