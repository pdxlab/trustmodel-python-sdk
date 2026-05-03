"""
Tests for client.splunk endpoint (TRUS-792).

All HTTP calls are mocked. Splunk HEC + search REST APIs are external — tests
verify request shape and response handling without contacting any real Splunk.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

import trustmodel
from trustmodel.endpoints.splunk import SplunkEndpoint
from trustmodel.models.splunk import (
    SplunkConnectionTest,
    SplunkHECConfig,
    SplunkQueryResult,
    SplunkSendResult,
    SplunkSourceType,
)


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture
def client() -> trustmodel.TrustModelClient:
    return trustmodel.TrustModelClient(api_key="tm-test-key")


@pytest.fixture
def configured_client(client: trustmodel.TrustModelClient) -> trustmodel.TrustModelClient:
    client.splunk.configure(
        hec_url="https://splunk.test.local:8088",
        hec_token="test-token-12345",
        index="trustmodel",
    )
    return client


def _ok_post(status: int = 200, body: str = '{"text":"Success","code":0}') -> MagicMock:
    response = MagicMock()
    response.status_code = status
    response.text = body
    return response


def _err_post(status: int = 401, body: str = "Invalid token") -> MagicMock:
    response = MagicMock()
    response.status_code = status
    response.text = body
    return response


# ============================================================================
# Sourcetype + endpoint mounting
# ============================================================================


class TestSplunkEndpointMounting:
    def test_mounted_on_client(self, client: trustmodel.TrustModelClient) -> None:
        assert hasattr(client, "splunk")
        assert isinstance(client.splunk, SplunkEndpoint)

    def test_sourcetypes_exposed_on_endpoint(self, client: trustmodel.TrustModelClient) -> None:
        assert client.splunk.SourceType.EVALUATION == "trustmodel:evaluation"
        assert client.splunk.SourceType.GUARDRAIL == "trustmodel:guardrail"
        assert client.splunk.SourceType.SHADOW_AI == "trustmodel:shadow_ai"
        assert client.splunk.SourceType.REDTEAM == "trustmodel:redteam"
        assert client.splunk.SourceType.DATASCAN == "trustmodel:datascan"


# ============================================================================
# configure()
# ============================================================================


class TestSplunkEndpointConfigure:
    def test_starts_unconfigured(self, client: trustmodel.TrustModelClient) -> None:
        assert client.splunk.is_configured is False

    def test_configure_hec_only(self, client: trustmodel.TrustModelClient) -> None:
        client.splunk.configure(
            hec_url="https://splunk.test.local:8088", hec_token="abc"
        )
        assert client.splunk.is_configured is True

    def test_configure_overrides_previous(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        configured_client.splunk.configure(
            hec_url="https://other.splunk:8088", hec_token="new"
        )
        assert configured_client.splunk.is_configured is True

    def test_configure_search_independent_of_hec(
        self, client: trustmodel.TrustModelClient
    ) -> None:
        client.splunk.configure(
            search_url="https://splunk.test.local:8089", search_token="search-tok"
        )
        # HEC was never configured — search-only setup is allowed
        assert client.splunk.is_configured is False


# ============================================================================
# send_event()
# ============================================================================


class TestSplunkEndpointSendEvent:
    def test_send_event_raises_when_unconfigured(
        self, client: trustmodel.TrustModelClient
    ) -> None:
        with pytest.raises(RuntimeError, match="not configured"):
            client.splunk.send_event(
                sourcetype=SplunkSourceType.EVALUATION,
                payload={"trust_score": 80},
            )

    def test_send_event_posts_correct_url_and_headers(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_ok_post()) as p:
            result = configured_client.splunk.send_event(
                sourcetype=SplunkSourceType.EVALUATION,
                payload={"model_id": "gpt-4", "trust_score": 87},
            )
        assert result.accepted is True
        assert result.status_code == 200
        p.assert_called_once()
        args, kwargs = p.call_args
        assert args[0] == "https://splunk.test.local:8088/services/collector/event"
        assert kwargs["headers"]["Authorization"] == "Splunk test-token-12345"
        assert kwargs["headers"]["Content-Type"] == "application/json"

    def test_send_event_envelope_shape(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_ok_post()) as p:
            configured_client.splunk.send_event(
                sourcetype=SplunkSourceType.GUARDRAIL,
                payload={"signature": "pii.ssn", "severity": "high"},
            )
        body = json.loads(p.call_args.kwargs["data"].decode("utf-8"))
        assert body["sourcetype"] == "trustmodel:guardrail"
        assert body["index"] == "trustmodel"
        assert body["source"] == "trustmodel"
        assert body["host"] == "trustmodel-sdk"
        assert body["event"]["signature"] == "pii.ssn"
        assert "time" in body

    def test_send_event_per_call_overrides(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_ok_post()) as p:
            configured_client.splunk.send_event(
                sourcetype=SplunkSourceType.EVALUATION,
                payload={"x": 1},
                index="custom-idx",
                source="custom-src",
                host="custom-host",
                timestamp=1700000000.0,
            )
        body = json.loads(p.call_args.kwargs["data"].decode("utf-8"))
        assert body["index"] == "custom-idx"
        assert body["source"] == "custom-src"
        assert body["host"] == "custom-host"
        assert body["time"] == 1700000000.0

    def test_send_event_raw_mode_uses_raw_path(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_ok_post()) as p:
            configured_client.splunk.send_event(
                sourcetype=SplunkSourceType.EVALUATION,
                payload={"x": 1},
                raw_mode=True,
            )
        assert p.call_args.args[0].endswith("/services/collector/raw")
        # raw mode does not wrap in envelope
        body = json.loads(p.call_args.kwargs["data"].decode("utf-8"))
        assert body == {"x": 1}

    def test_send_event_4xx_returns_not_accepted(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_err_post(401)):
            result = configured_client.splunk.send_event(
                sourcetype=SplunkSourceType.EVALUATION, payload={"x": 1}
            )
        assert result.accepted is False
        assert result.status_code == 401

    def test_send_event_returns_splunk_send_result(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_ok_post()):
            result = configured_client.splunk.send_event(
                sourcetype=SplunkSourceType.EVALUATION, payload={"x": 1}
            )
        assert isinstance(result, SplunkSendResult)


# ============================================================================
# test_connection()
# ============================================================================


class TestSplunkEndpointTestConnection:
    def test_returns_invalid_when_unconfigured(
        self, client: trustmodel.TrustModelClient
    ) -> None:
        result = client.splunk.test_connection()
        assert result.valid is False
        assert "not configured" in (result.error or "").lower()

    def test_returns_valid_when_hec_accepts(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_ok_post()):
            result = configured_client.splunk.test_connection()
        assert result.valid is True
        assert result.status_code == 200
        assert result.error is None

    def test_returns_invalid_when_hec_rejects(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=_err_post(403)):
            result = configured_client.splunk.test_connection()
        assert result.valid is False
        assert result.status_code == 403
        assert "403" in (result.error or "")

    def test_handles_network_error_gracefully(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        import requests as req

        with patch(
            "trustmodel.endpoints.splunk.requests.post",
            side_effect=req.ConnectionError("dns failed"),
        ):
            result = configured_client.splunk.test_connection()
        assert result.valid is False
        assert "dns failed" in (result.error or "")


# ============================================================================
# query()
# ============================================================================


class TestSplunkEndpointQuery:
    def test_query_raises_when_unconfigured(
        self, configured_client: trustmodel.TrustModelClient
    ) -> None:
        # HEC is configured but search is not
        with pytest.raises(RuntimeError, match="search API is not configured"):
            configured_client.splunk.query("index=*")

    def test_query_normalises_and_posts(
        self, client: trustmodel.TrustModelClient
    ) -> None:
        client.splunk.configure(
            search_url="https://splunk.test.local:8089",
            search_token="search-tok",
        )

        response = MagicMock()
        response.status_code = 200
        response.iter_lines.return_value = iter(
            [
                '{"result": {"model_id": "gpt-4", "count": "5"}}',
                '{"result": {"model_id": "claude-3", "count": "3"}}',
                "",
            ]
        )
        response.raise_for_status.return_value = None

        with patch("trustmodel.endpoints.splunk.requests.post", return_value=response) as p:
            result = client.splunk.query(
                "index=* sourcetype=trustmodel:* | stats count by model_id"
            )

        assert isinstance(result, SplunkQueryResult)
        assert result.is_done is True
        assert len(result.results) == 2
        assert result.results[0]["model_id"] == "gpt-4"

        # Endpoint check
        assert p.call_args.args[0] == "https://splunk.test.local:8089/services/search/jobs/export"
        # Auth header
        assert p.call_args.kwargs["headers"]["Authorization"] == "Bearer search-tok"
        # SPL prefix added when missing
        assert p.call_args.kwargs["data"]["search"].startswith("search ")

    def test_query_does_not_double_prefix_search(
        self, client: trustmodel.TrustModelClient
    ) -> None:
        client.splunk.configure(
            search_url="https://splunk.test.local:8089", search_token="t"
        )
        response = MagicMock()
        response.status_code = 200
        response.iter_lines.return_value = iter([])
        response.raise_for_status.return_value = None
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=response) as p:
            client.splunk.query("search index=*")
        assert p.call_args.kwargs["data"]["search"] == "search index=*"

    def test_query_respects_max_results_cap(
        self, client: trustmodel.TrustModelClient
    ) -> None:
        client.splunk.configure(
            search_url="https://splunk.test.local:8089", search_token="t"
        )
        # Stream more rows than cap
        response = MagicMock()
        response.status_code = 200
        response.iter_lines.return_value = iter(
            [
                '{"result": {"x": "1"}}',
                '{"result": {"x": "2"}}',
                '{"result": {"x": "3"}}',
                '{"result": {"x": "4"}}',
                '{"result": {"x": "5"}}',
            ]
        )
        response.raise_for_status.return_value = None
        with patch("trustmodel.endpoints.splunk.requests.post", return_value=response):
            result = client.splunk.query("index=*", max_results=2)
        assert len(result.results) == 2


# ============================================================================
# Pydantic models
# ============================================================================


class TestSplunkModels:
    def test_hec_config_validates_required_fields(self) -> None:
        cfg = SplunkHECConfig(hec_url="https://x:8088", hec_token="abc")
        assert cfg.source == "trustmodel"
        assert cfg.host == "trustmodel-sdk"
        assert cfg.verify_tls is True

    def test_send_result_round_trip(self) -> None:
        r = SplunkSendResult(accepted=True, status_code=200, text="ok")
        assert r.accepted is True

    def test_connection_test_default_unconfigured_message(self) -> None:
        t = SplunkConnectionTest(valid=False, error="not configured")
        assert t.valid is False
