"""
Tests for trustmodel.telemetry — auto_init, instrumentors, and flush.

Skipped entirely if telemetry extras aren't installed.
"""

from importlib import import_module
from unittest.mock import MagicMock, patch

import pytest

try:
    import opentelemetry  # noqa: F401

    HAS_TELEMETRY = True
except ImportError:
    HAS_TELEMETRY = False

pytestmark = pytest.mark.skipif(not HAS_TELEMETRY, reason="trustmodel[telemetry] not installed")


def _reset():
    # The telemetry package exports a function named ``auto_init``; importing
    # the dotted name can therefore resolve that attribute instead of the
    # submodule. Import the module explicitly so its process-global state resets.
    mod = import_module("trustmodel.telemetry.auto_init")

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

    # --- TRUS-1556 P4d: auto_init no longer requires frameworks --------

    def test_frameworks_optional_when_resolver_returns_list(self):
        """No frameworks passed → auto_init hits the API to resolve them."""
        from trustmodel.telemetry import auto_init as auto_init_fn

        fake_resolve = MagicMock(return_value=["hipaa", "onc-health-it"])
        with patch(
            "trustmodel.telemetry.auto_init._resolve_default_frameworks",
            fake_resolve,
        ), patch(
            "trustmodel.telemetry.auto_init._do_init",
            return_value=[],
        ) as mock_do_init:
            auto_init_fn(
                api_key="tm-test",
                agent_id="test-agent",
                domain="healthcare",
                # frameworks= intentionally omitted
            )
        # Resolver was called with the caller's inputs.
        assert fake_resolve.called
        # _do_init received the resolved list.
        assert mock_do_init.call_args[0][3] == ["hipaa", "onc-health-it"]

    def test_frameworks_optional_when_resolver_returns_empty(self):
        """Resolver fails / returns empty → auto_init continues with []."""
        from trustmodel.telemetry import auto_init as auto_init_fn

        with patch(
            "trustmodel.telemetry.auto_init._resolve_default_frameworks",
            MagicMock(return_value=[]),
        ), patch(
            "trustmodel.telemetry.auto_init._do_init",
            return_value=[],
        ) as mock_do_init:
            result = auto_init_fn(
                api_key="tm-test",
                agent_id="test-agent",
                domain="general_ai",
            )
        # Doesn't raise. _do_init still called (with empty frameworks).
        assert result == []
        assert mock_do_init.call_args[0][3] == []

    def test_explicit_frameworks_skip_resolver(self):
        """When caller passes frameworks, resolver is NOT called."""
        from trustmodel.telemetry import auto_init as auto_init_fn

        fake_resolve = MagicMock(return_value=["should-not-be-used"])
        with patch(
            "trustmodel.telemetry.auto_init._resolve_default_frameworks",
            fake_resolve,
        ), patch(
            "trustmodel.telemetry.auto_init._do_init",
            return_value=[],
        ) as mock_do_init:
            auto_init_fn(
                api_key="tm-test",
                agent_id="test-agent",
                domain="general_ai",
                frameworks=["nist-ai-rmf"],
            )
        assert not fake_resolve.called
        assert mock_do_init.call_args[0][3] == ["nist-ai-rmf"]

    def test_empty_domain_still_raises(self):
        """Domain remains required — this is not part of the P4d relaxation."""
        from trustmodel.telemetry import auto_init as auto_init_fn

        with pytest.raises(ValueError, match="domain"):
            auto_init_fn(api_key="tm-test", agent_id="a", domain="")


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
        assert kw["endpoint"] == "https://api-trustmodel-az.pdxqa.com/sdk/v1/otel/v1/traces"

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
    def setup_method(self):
        _reset()

    def _run(
        self,
        *,
        observe_endpoint=None,
        observe_headers=None,
        observe_enabled=False,
        otlp_side_effect=None,
    ):
        from opentelemetry.sdk.trace import TracerProvider

        from trustmodel.telemetry.auto_init import _do_init

        provider = TracerProvider()
        added = []
        mock_otlp = MagicMock()
        if otlp_side_effect is not None:
            mock_otlp.side_effect = otlp_side_effect

        with patch(
            "opentelemetry.trace.get_tracer_provider",
            return_value=provider,
        ), patch.object(
            provider,
            "add_span_processor",
            side_effect=added.append,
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
                observe_enabled,
            )
        return added, mock_otlp

    def test_endpoint_without_explicit_opt_in_remains_disabled(self):
        added, mock_otlp = self._run(observe_endpoint="https://acme.service-now.com/otel/v1/traces")
        assert len(added) == 1
        assert mock_otlp.call_count == 1

    def test_enabled_collector_uses_independent_processor(self):
        added, mock_otlp = self._run(
            observe_endpoint="https://acme.service-now.com/otel/v1/traces",
            observe_headers={"Authorization": "Bearer sn-secret"},
            observe_enabled=True,
        )
        assert len(added) == 2
        assert mock_otlp.call_count == 2
        observe_kwargs = mock_otlp.call_args_list[1].kwargs
        assert observe_kwargs == {
            "endpoint": "https://acme.service-now.com/otel/v1/traces",
            "headers": {"Authorization": "Bearer sn-secret"},
        }
        _, wrapped_observe = added[1]
        assert wrapped_observe._agent_id == "agent-1"

    @pytest.mark.parametrize(
        "endpoint,headers",
        [
            ("http://acme.service-now.com/otel/v1/traces", {}),
            ("https://user:secret@acme.service-now.com/otel/v1/traces", {}),
            ("https://acme.service-now.com/otel/v1/traces", {"Host": "evil"}),
        ],
    )
    def test_invalid_observe_configuration_cannot_break_gateway_export(self, endpoint, headers):
        added, mock_otlp = self._run(
            observe_endpoint=endpoint,
            observe_headers=headers,
            observe_enabled=True,
        )
        assert len(added) == 1
        assert mock_otlp.call_count == 1

    def test_observe_constructor_failure_isolated_from_gateway(self):
        added, mock_otlp = self._run(
            observe_endpoint="https://acme.service-now.com/otel/v1/traces",
            observe_enabled=True,
            otlp_side_effect=[MagicMock(), RuntimeError("collector unavailable")],
        )
        assert len(added) == 1
        assert mock_otlp.call_count == 2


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
