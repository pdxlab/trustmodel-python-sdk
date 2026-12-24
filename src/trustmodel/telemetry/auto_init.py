"""
auto_init() — 2-line setup for automatic AI agent trace capture.

Usage:
    from trustmodel.telemetry import auto_init
    auto_init(api_key="tm-...", agent_id="my-weather-agent")

    # All subsequent OpenAI/Anthropic/LangChain calls are now traced.
"""

from __future__ import annotations

import atexit
import logging
import uuid as _uuid
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider

logger = logging.getLogger(__name__)

_initialized = False
_tracer_provider: Optional[SDKTracerProvider] = None

# QA is the Azure gateway. api-trustmodel.pdxqa.com no longer serves the API
# (it answers with the console's static site), so environment="qa" failed
# against it (TRUS-2824). cli.ENVIRONMENT_URLS names the same roots.
ENVIRONMENT_URLS = {
    "local": "http://localhost:8000",
    "qa": "https://api-trustmodel-az.pdxqa.com",
    "production": "https://api.trustmodel.ai",
}


def auto_init(
    api_key: str,
    *,
    agent_id: str,
    domain: str,
    frameworks: Optional[List[str]] = None,
    service_name: str = "default",
    environment: str = "production",
    base_url: Optional[str] = None,
    observe_endpoint: Optional[str] = None,
    observe_headers: Optional[Mapping[str, str]] = None,
    observe_enabled: bool = False,
) -> List[str]:
    """
    Initialize automatic OTel trace capture and export to TrustModel.

    Safe to call from any Python app — wraps everything in try/except
    so it never crashes the customer's application.

    Args:
        api_key: TrustModel API key (tm-...).
        agent_id: Unique identifier for this agent. All traces are grouped
                  and evaluated per agent_id.
        domain: Domain classification — one of 'fair_lending', 'hr_bias',
                'healthcare', 'general_ai'. Required. Use
                TrustModelClient.frameworks.list_domains() to discover.
        frameworks: List of compliance framework slugs (e.g.,
                ``['hipaa', 'onc-health-it']``). Optional as of 3.2.2 —
                when omitted or empty, auto_init resolves the full set of
                active frameworks for ``domain`` via the API. Pre-3.2.2
                this arg was required (chicken-and-egg for P4d — you
                needed to call ``frameworks.list()`` first, which needed
                auto_init to have already run).
        service_name: Logical service name for this application.
        environment: One of 'local', 'qa', 'production'.
        base_url: Explicit base URL (overrides environment).
        observe_endpoint: Verified ServiceNow Observe OTLP/HTTP trace endpoint.
                Supplying an endpoint alone does not enable export.
        observe_headers: Authentication headers for the Observe collector. Values
                are passed directly to the OTLP exporter and are never logged.
        observe_enabled: Explicit opt-in for dual export. Keep ``False`` until the
                vendor-instance endpoint and authentication have been verified.

    Returns:
        List of instrumentor names that were successfully installed.

    Raises:
        ValueError: If `domain` is empty.
    """
    global _initialized, _tracer_provider

    if not domain:
        raise ValueError("auto_init() requires a non-empty 'domain' argument.")

    # TRUS-1556 P4d: resolve frameworks server-side when the caller
    # can't yet enumerate them. Failure here is soft — we log and
    # continue with a minimal empty list so telemetry still starts;
    # missing frameworks only degrade downstream compliance-tag
    # matching, they don't break capture.
    resolved_frameworks: List[str] = list(frameworks) if frameworks else []
    if not resolved_frameworks:
        resolved_frameworks = _resolve_default_frameworks(
            api_key=api_key,
            domain=domain,
            environment=environment,
            base_url=base_url,
        )
        if resolved_frameworks:
            logger.info(
                "TrustModel telemetry: auto-resolved %d framework(s) for domain=%s",
                len(resolved_frameworks),
                domain,
            )
        else:
            logger.warning(
                "TrustModel telemetry: no frameworks resolved for domain=%s "
                "(compliance-tag matching will be no-op). Pass frameworks=[...] "
                "explicitly to override.",
                domain,
            )

    if _initialized:
        logger.debug("TrustModel telemetry already initialized, skipping.")
        return []

    try:
        return _do_init(
            api_key,
            agent_id,
            domain,
            resolved_frameworks,
            service_name,
            environment,
            base_url,
            observe_endpoint,
            observe_headers,
            observe_enabled,
        )
    except Exception:
        logger.debug("TrustModel telemetry: auto_init failed", exc_info=True)
        return []


def _resolve_default_frameworks(
    *,
    api_key: str,
    domain: str,
    environment: str,
    base_url: Optional[str],
) -> List[str]:
    """Fetch the active frameworks for ``domain`` from the API.

    Uses a fresh ``TrustModelClient`` rather than a shared instance so
    a failed HTTP call can't leak state or force the caller to catch
    ``TrustModelError``. Returns ``[]`` on any failure — the caller
    treats that as "no frameworks" and continues.
    """
    try:
        from ..client import TrustModelClient  # local import: telemetry extra may be sparse
    except Exception:
        return []
    try:
        client = TrustModelClient(
            api_key=api_key,
            base_url=base_url,
            environment=environment,
        )
        frameworks = client.frameworks.list(domain=domain)
        return [f.slug for f in frameworks if getattr(f, "slug", None)]
    except Exception:
        logger.debug("TrustModel telemetry: framework resolve failed", exc_info=True)
        return []


def _do_init(
    api_key: str,
    agent_id: str,
    domain: str,
    frameworks: List[str],
    service_name: str,
    environment: str,
    base_url: Optional[str],
    observe_endpoint: Optional[str] = None,
    observe_headers: Optional[Mapping[str, str]] = None,
    observe_enabled: bool = False,
) -> List[str]:
    global _initialized, _tracer_provider

    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    session_id = str(_uuid.uuid4())

    # Resolve endpoint — with explicit endpoint param, the exporter
    # does NOT append /v1/traces, so we include the full path.
    if base_url:
        endpoint = base_url.rstrip("/") + "/sdk/v1/otel/v1/traces"
    else:
        if environment not in ENVIRONMENT_URLS:
            raise ValueError(
                f"Invalid environment '{environment}'. "
                f"Must be one of: {', '.join(ENVIRONMENT_URLS)}"
            )
        endpoint = ENVIRONMENT_URLS[environment] + "/sdk/v1/otel/v1/traces"

    exporter = OTLPSpanExporter(
        endpoint=endpoint,
        headers={"X-API-Key": api_key},
    )

    # Normalize domain + frameworks (both required, validated upstream)
    domain_str = domain
    frameworks_str = ",".join(frameworks)

    # Wrap exporter so agent_id + session_id + domain + frameworks are always
    # injected as resource attributes, even when piggybacking on a customer's
    # existing TracerProvider.
    wrapped_exporter = _make_trustmodel_exporter(
        exporter, agent_id, session_id, domain_str, frameworks_str
    )
    processor = BatchSpanProcessor(wrapped_exporter)

    current_provider = trace.get_tracer_provider()

    if isinstance(current_provider, TracerProvider):
        # Customer already has OTel set up — just add our exporter
        current_provider.add_span_processor(processor)
        _tracer_provider = current_provider
        logger.debug("TrustModel telemetry: added exporter to existing TracerProvider")
    else:
        # No existing OTel — create our own provider
        resource_attrs = {
            "service.name": service_name,
            "trustmodel.agent_id": agent_id,
            "trustmodel.session_id": session_id,
        }
        if domain_str:
            resource_attrs["trustmodel.domain"] = domain_str
        if frameworks_str:
            resource_attrs["trustmodel.frameworks"] = frameworks_str
        resource = Resource.create(resource_attrs)
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(processor)
        trace.set_tracer_provider(provider)
        _tracer_provider = provider
        logger.debug("TrustModel telemetry: created new TracerProvider")

    # TRUS-1325: fan out through an independent processor only after an
    # operator explicitly enables a verified Observe collector. A collector
    # setup error cannot remove or block the TrustModel processor above.
    if observe_enabled:
        try:
            endpoint, headers = _validate_observe_configuration(
                observe_endpoint,
                observe_headers,
            )
            observe_exporter = OTLPSpanExporter(endpoint=endpoint, headers=headers)
            wrapped_observe = _make_trustmodel_exporter(
                observe_exporter,
                agent_id,
                session_id,
                domain_str,
                frameworks_str,
            )
            _tracer_provider.add_span_processor(BatchSpanProcessor(wrapped_observe))
            logger.info("TrustModel telemetry: Observe dual export is active")
        except Exception:
            logger.warning(
                "TrustModel telemetry: Observe exporter was not enabled; "
                "TrustModel export remains active",
                exc_info=True,
            )
    elif observe_endpoint or observe_headers:
        logger.warning(
            "TrustModel telemetry: Observe configuration supplied while "
            "observe_enabled=False; dual export remains disabled"
        )

    # Auto-detect and install instrumentors
    from ._instrumentors import install_instrumentors

    installed = install_instrumentors()

    _initialized = True
    atexit.register(_shutdown)

    if installed:
        logger.info("TrustModel telemetry: active — instrumentors: %s", ", ".join(installed))
    else:
        logger.info(
            "TrustModel telemetry: active — no instrumentors found (install openinference-instrumentation-*)"
        )

    return installed


def _validate_observe_configuration(
    endpoint: Optional[str],
    headers: Optional[Mapping[str, str]],
) -> Tuple[str, Dict[str, str]]:
    """Validate the optional collector without exposing its credentials."""
    if not endpoint:
        raise ValueError("observe_endpoint is required when observe_enabled=True")
    parsed = urlsplit(endpoint)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("observe_endpoint must be an absolute HTTPS URL")
    if parsed.username or parsed.password:
        raise ValueError("observe_endpoint must not contain embedded credentials")
    if parsed.fragment:
        raise ValueError("observe_endpoint must not contain a URL fragment")

    blocked = {"host", "content-length", "transfer-encoding", "connection"}
    normalized: Dict[str, str] = {}
    for raw_name, raw_value in (headers or {}).items():
        name = str(raw_name).strip()
        value = str(raw_value)
        if not name or name.lower() in blocked:
            raise ValueError("observe_headers contains a reserved header")
        if "\r" in name or "\n" in name or "\r" in value or "\n" in value:
            raise ValueError("observe_headers contains an invalid newline")
        normalized[name] = value
    return endpoint, normalized


def flush(
    api_key: str,
    *,
    environment: str = "production",
    base_url: Optional[str] = None,
) -> None:
    """
    Flush buffered OTel traces to trigger evaluation.

    Call this when the agent session is complete.

    Args:
        api_key: TrustModel API key.
        environment: One of 'local', 'qa', 'production'.
        base_url: Explicit base URL (overrides environment).
    """
    import requests

    if base_url:
        url = base_url.rstrip("/") + "/sdk/v1/otel/v1/flush"
    else:
        url = (
            ENVIRONMENT_URLS.get(environment, ENVIRONMENT_URLS["production"])
            + "/sdk/v1/otel/v1/flush"
        )

    # Force-flush any pending spans first
    if _tracer_provider is not None:
        try:
            _tracer_provider.force_flush(timeout_millis=5000)
        except Exception:
            logger.debug("TrustModel telemetry: force_flush failed", exc_info=True)

    response = requests.post(
        url,
        headers={"X-API-Key": api_key, "Content-Type": "application/json"},
        json={},
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    logger.info(
        "TrustModel telemetry: flushed %d evaluation(s)",
        data.get("count", 0),
    )


def _make_trustmodel_exporter(
    inner_exporter: Any,
    agent_id: str,
    session_id: str,
    domain: str = "",
    frameworks: str = "",
) -> Any:
    """
    Build a SpanExporter subclass that wraps the inner exporter and injects
    TrustModel resource attributes on every exported span. Implemented as a
    factory so SpanExporter can be a runtime base class without polluting
    module-level imports (telemetry extras may be missing at import time).
    """
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace.export import SpanExporter as _SpanExporter

    class _TrustModelExporter(_SpanExporter):
        def __init__(self) -> None:
            self._inner = inner_exporter
            self._agent_id = agent_id
            self._session_id = session_id
            self._domain = domain
            self._frameworks = frameworks

        def export(self, spans):  # type: ignore[no-untyped-def]
            attrs = {
                "trustmodel.agent_id": self._agent_id,
                "trustmodel.session_id": self._session_id,
            }
            if self._domain:
                attrs["trustmodel.domain"] = self._domain
            if self._frameworks:
                attrs["trustmodel.frameworks"] = self._frameworks
            patched_resource = Resource.create(attrs)

            patched = []
            for span in spans:
                merged = span.resource.merge(patched_resource)
                span._resource = merged
                patched.append(span)

            return self._inner.export(patched)

        def shutdown(self) -> None:
            self._inner.shutdown()

        def force_flush(self, timeout_millis: int = 30000) -> bool:
            if hasattr(self._inner, "force_flush"):
                return bool(self._inner.force_flush(timeout_millis))
            return True

    return _TrustModelExporter()


def _shutdown() -> None:
    """Graceful shutdown — flush pending spans on process exit."""
    if _tracer_provider is not None:
        try:
            _tracer_provider.shutdown()
        except Exception:
            pass
