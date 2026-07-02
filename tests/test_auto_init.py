"""
Tests for trustmodel.telemetry — auto_init, instrumentors, and flush.

Skipped entirely if telemetry extras aren't installed.
"""

from unittest.mock import MagicMock, patch

import pytest

try:
    import opentelemetry  # noqa: F401

    HAS_TELEMETRY = True
except ImportError:
    HAS_TELEMETRY = False

pytestmark = pytest.mark.skipif(not HAS_TELEMETRY, reason="trustmodel[telemetry] not installed")


def _reset():
    import trustmodel.telemetry.auto_init as mod

    mod._initialized = False
    mod._tracer_provider = None


class TestAutoInit:

    def setup_method(self):
        _reset()

    def test_safe_fail_on_exception(self):
        from trustmodel.telemetry.auto_init import auto_init

        with patch("trustmodel.telemetry.auto_init._do_init", side_effect=RuntimeError("boom")):
            assert (
                auto_init(
                    api_key="tm-test",
                    agent_id="test-agent",
                    domain="general_ai",
                    frameworks=["nist-ai-rmf"],
                )
                == []
            )

    def test_safe_fail_on_import_error(self):
        from trustmodel.telemetry.auto_init import auto_init

        with patch("trustmodel.telemetry.auto_init._do_init", side_effect=ImportError("no otel")):
            assert (
                auto_init(
                    api_key="tm-test",
                    agent_id="test-agent",
                    domain="general_ai",
                    frameworks=["nist-ai-rmf"],
                )
                == []
            )

    def test_idempotent(self):
        """When _initialized is True, auto_init returns [] immediately."""
        from trustmodel.telemetry import auto_init as auto_init_fn

        # First call succeeds (may find real instrumentors)
        with patch(
            "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter",
            MagicMock(),
        ):
            auto_init_fn(
                api_key="tm-test",
                agent_id="test-agent",
                domain="general_ai",
                frameworks=["nist-ai-rmf"],
            )

        # Second call should return [] because _initialized is True
        second = auto_init_fn(
            api_key="tm-test",
            agent_id="test-agent",
            domain="general_ai",
            frameworks=["nist-ai-rmf"],
        )
        assert second == []


class TestDoInitEndpoints:
    """Test that _do_init passes correct endpoint and headers to OTLPSpanExporter."""

    def setup_method(self):
        _reset()

    def _get_exporter_kwargs(self, environment="local", base_url=None, api_key="tm-test"):
        mock_exporter_cls = MagicMock()
        with patch(
            "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter",
            mock_exporter_cls,
        ), patch(
            "trustmodel.telemetry._instrumentors.install_instrumentors",
            return_value=[],
        ):
            from trustmodel.telemetry.auto_init import _do_init

            try:
                _do_init(
                    api_key,
                    "test-agent",
                    "general_ai",
                    ["nist-ai-rmf"],
                    "default",
                    environment,
                    base_url,
                )
            except Exception:
                pass  # May fail on BatchSpanProcessor with mock, that's fine
        return mock_exporter_cls.call_args.kwargs if mock_exporter_cls.call_args else {}

    def test_endpoint_local(self):
        kw = self._get_exporter_kwargs(environment="local")
        assert kw["endpoint"] == "http://localhost:8000/sdk/v1/otel/v1/traces"

    def test_endpoint_production(self):
        kw = self._get_exporter_kwargs(environment="production")
        assert kw["endpoint"] == "https://api.trustmodel.ai/sdk/v1/otel/v1/traces"

    def test_endpoint_qa(self):
        kw = self._get_exporter_kwargs(environment="qa")
        assert kw["endpoint"] == "https://api-trustmodel.pdxqa.com/sdk/v1/otel/v1/traces"

    def test_base_url_overrides_environment(self):
        kw = self._get_exporter_kwargs(base_url="https://custom.example.com")
        assert kw["endpoint"] == "https://custom.example.com/sdk/v1/otel/v1/traces"

    def test_api_key_in_headers(self):
        kw = self._get_exporter_kwargs(api_key="tm-secret")
        assert kw["headers"]["X-API-Key"] == "tm-secret"

    def test_invalid_environment_raises(self):
        from trustmodel.telemetry.auto_init import _do_init

        with pytest.raises(ValueError, match="Invalid environment"):
            _do_init(
                "tm-test",
                "test-agent",
                "general_ai",
                ["nist-ai-rmf"],
                "default",
                "invalid_env",
                None,
            )


class TestDoInitObserveDualExport:
    """Surface C (TRUS-1325): optional dual-export to a ServiceNow Observe collector.

    Verifies the SDK-owned behaviour: with an ``observe_endpoint`` a SECOND span
    processor is added (isolated from the gateway one), the Observe exporter gets
    the right endpoint/headers, it still carries ``trustmodel.agent_id``, and an
    Observe setup failure never breaks the gateway export.
    """

    def setup_method(self):
        _reset()

    def _run(self, observe_endpoint=None, observe_headers=None, otlp_side_effect=None):
        from opentelemetry.sdk.trace import TracerProvider

        from trustmodel.telemetry.auto_init import _do_init

        # A real (never-globally-set) TracerProvider so the isinstance() branch is
        # taken; its add_span_processor is spied so we can count what gets added.
        provider = TracerProvider()
        added = []
        mock_otlp = MagicMock()
        if otlp_side_effect is not None:
            mock_otlp.side_effect = otlp_side_effect

        with patch("opentelemetry.trace.get_tracer_provider", return_value=provider), patch.object(
            provider, "add_span_processor", side_effect=added.append
        ), patch(
            "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter",
            mock_otlp,
        ), patch(
            "opentelemetry.sdk.trace.export.BatchSpanProcessor",
            side_effect=lambda exporter: ("BSP", exporter),
        ), patch(
            "trustmodel.telemetry._instrumentors.install_instrumentors",
            return_value=[],
        ):
            _do_init(
                "tm-test",
                "agent-1",
                "general_ai",
                ["eu-ai-act"],
                "default",
                "production",
                None,
                observe_endpoint,
                observe_headers,
            )
        return added, mock_otlp

    def test_no_observe_endpoint_single_processor(self):
        added, mock_otlp = self._run(observe_endpoint=None)
        assert len(added) == 1  # gateway only — no behaviour change
        assert mock_otlp.call_count == 1

    def test_observe_endpoint_adds_second_processor(self):
        added, mock_otlp = self._run(
            observe_endpoint="https://acme.service-now.com/otel/v1/traces",
            observe_headers={"X-SN-API-Key": "sn-secret"},
        )
        assert len(added) == 2  # gateway + observe
        assert mock_otlp.call_count == 2
        observe_kwargs = mock_otlp.call_args_list[1].kwargs
        assert observe_kwargs["endpoint"] == "https://acme.service-now.com/otel/v1/traces"
        assert observe_kwargs["headers"] == {"X-SN-API-Key": "sn-secret"}

    def test_observe_processor_carries_agent_id(self):
        added, _ = self._run(observe_endpoint="https://obs.example.com/v1/traces")
        # added[1] == ("BSP", wrapped_observe_exporter); the wrapper injects agent_id.
        _, wrapped_observe = added[1]
        assert wrapped_observe._agent_id == "agent-1"

    def test_observe_setup_failure_isolated_from_gateway(self):
        # OTLP ctor: gateway call OK, observe call raises → gateway still added, no raise.
        added, mock_otlp = self._run(
            observe_endpoint="https://obs.example.com/v1/traces",
            otlp_side_effect=[MagicMock(), RuntimeError("observe collector down")],
        )
        assert len(added) == 1  # only gateway; observe failed silently
        assert mock_otlp.call_count == 2  # both were attempted


class TestInstallInstrumentors:

    def test_returns_list(self):
        from trustmodel.telemetry._instrumentors import install_instrumentors

        assert isinstance(install_instrumentors(), list)

    def test_installs_available_instrumentor(self):
        mock_instance = MagicMock()
        mock_cls = MagicMock(return_value=mock_instance)
        mock_module = MagicMock()
        mock_module.OpenAIInstrumentor = mock_cls

        import trustmodel.telemetry._instrumentors as mod

        original = mod._KNOWN_INSTRUMENTORS
        mod._KNOWN_INSTRUMENTORS = [
            ("openinference.instrumentation.openai", "OpenAIInstrumentor"),
        ]
        try:
            with patch("builtins.__import__", return_value=mock_module):
                result = mod.install_instrumentors()
            assert "OpenAIInstrumentor" in result
            mock_instance.instrument.assert_called_once()
        finally:
            mod._KNOWN_INSTRUMENTORS = original


class TestFlush:

    @patch("requests.post")
    def test_production_endpoint(self, mock_post):
        mock_post.return_value = MagicMock(
            json=MagicMock(return_value={"count": 0, "evaluation_run_ids": []}),
            raise_for_status=MagicMock(),
        )
        from trustmodel.telemetry.auto_init import flush

        flush(api_key="tm-key", environment="production")
        assert mock_post.call_args.args[0] == "https://api.trustmodel.ai/sdk/v1/otel/v1/flush"
        assert mock_post.call_args.kwargs["headers"]["X-API-Key"] == "tm-key"

    @patch("requests.post")
    def test_base_url_override(self, mock_post):
        mock_post.return_value = MagicMock(
            json=MagicMock(return_value={"count": 0, "evaluation_run_ids": []}),
            raise_for_status=MagicMock(),
        )
        from trustmodel.telemetry.auto_init import flush

        flush(api_key="tm-key", base_url="http://localhost:8000")
        assert mock_post.call_args.args[0] == "http://localhost:8000/sdk/v1/otel/v1/flush"

    @patch("requests.post")
    def test_local_endpoint(self, mock_post):
        mock_post.return_value = MagicMock(
            json=MagicMock(return_value={"count": 1, "evaluation_run_ids": [42]}),
            raise_for_status=MagicMock(),
        )
        from trustmodel.telemetry.auto_init import flush

        flush(api_key="tm-key", environment="local")
        assert mock_post.call_args.args[0] == "http://localhost:8000/sdk/v1/otel/v1/flush"
