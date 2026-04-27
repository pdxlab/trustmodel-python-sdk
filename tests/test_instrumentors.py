"""
Integration tests for OTel span capture with OpenInference attributes.
"""

import pytest

try:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import (
        SimpleSpanProcessor,
        SpanExporter,
        SpanExportResult,
    )

    HAS_OTEL = True
except ImportError:
    HAS_OTEL = False

pytestmark = pytest.mark.skipif(not HAS_OTEL, reason="opentelemetry-sdk not installed")


if HAS_OTEL:

    class _InMemoryExporter(SpanExporter):
        """Minimal in-memory exporter for tests."""

        def __init__(self):
            self._spans = []

        def export(self, spans):
            self._spans.extend(spans)
            return SpanExportResult.SUCCESS

        def shutdown(self):
            pass

        def get_finished_spans(self):
            return list(self._spans)


class TestManualSpanCapture:

    def test_span_with_openinference_attributes(self):
        """Verify OTel spans with OpenInference attributes are captured correctly."""
        exporter = _InMemoryExporter()
        provider = TracerProvider()
        provider.add_span_processor(SimpleSpanProcessor(exporter))

        # Use the provider's tracer directly (don't set global provider)
        tracer = provider.get_tracer("test")
        with tracer.start_as_current_span("chat-completion") as span:
            span.set_attribute("openinference.span.kind", "LLM")
            span.set_attribute("llm.model_name", "gpt-4o")
            span.set_attribute("llm.token_count.prompt", 85)
            span.set_attribute("llm.token_count.completion", 42)

        spans = exporter.get_finished_spans()
        assert len(spans) == 1
        assert spans[0].name == "chat-completion"
        attrs = dict(spans[0].attributes)
        assert attrs["openinference.span.kind"] == "LLM"
        assert attrs["llm.model_name"] == "gpt-4o"
        assert attrs["llm.token_count.prompt"] == 85

        provider.shutdown()
