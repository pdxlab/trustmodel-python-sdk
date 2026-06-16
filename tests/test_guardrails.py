"""Tests for ``client.guardrails.decide()`` and the Decision model.

Covers the 16-case matrix from docs/agp_p4_sdk_analysis.txt §6:

  Edge success / failover / 5xx / stale / no-edge / fail_mode (closed +
  open) / Aurora field translation / body shape / construction guards /
  env var override / applied_args helper.

Existing test files should remain green — see test_client.py for the
client-level regression set.
"""

from __future__ import annotations

import json
from unittest.mock import Mock, patch

import pytest
import requests

import trustmodel
from trustmodel import Decision, EdgeUnreachableError
from trustmodel.endpoints._runtime_transport import TransportError
from trustmodel.exceptions import ValidationError

# ── helpers ────────────────────────────────────────────────────────────


def _edge_response(**overrides):
    """Build a fake Edge /v1/decide success body."""
    body = {
        "verdict": "allow",
        "rule_id": "rule-1",
        "reason": "ok",
        "redactions": [],
        "matched_framework_tags": ["nyc-ll-144"],
        "latency_ms": 0.42,
        "policy_id": "pol-edge-1",
        "policy_version": "1.2.3",
        "stale": False,
    }
    body.update(overrides)
    return body


def _aurora_response(**overrides):
    """Build a fake Aurora /v1/guardrails/check success body."""
    body = {
        "decision": "allow",
        "policy_id": "pol-aurora-1",
        "reason": "ok",
        "trust_score": 740,
        "evidence": {"rule_id": "aurora-rule-1", "redactions": []},
        "latency_ms": 12,
    }
    body.update(overrides)
    return body


def _http_response(status_code: int, json_body):
    """Mock a requests.Response with status + JSON body."""
    response = Mock(spec=requests.Response)
    response.status_code = status_code
    response.json.return_value = json_body
    response.text = json.dumps(json_body) if isinstance(json_body, (dict, list)) else str(json_body)
    return response


# ── Edge success ──────────────────────────────────────────────────────


class TestEdgeSuccess:
    def test_edge_200_returns_normalized_decision(self):
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
        )
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(200, _edge_response(verdict="deny", rule_id="rule-99")),
        ) as mock_post:
            decision = client.guardrails.decide(tool="email.send", args={"to": "x@y.z"})

        # Hit edge, not aurora — single call, edge URL
        mock_post.assert_called_once()
        called_url = mock_post.call_args[0][0]
        assert called_url == "http://edge.local:8080/v1/decide"

        assert decision.source == "edge"
        assert decision.verdict == "deny"
        assert decision.rule_id == "rule-99"
        assert decision.matched_framework_tags == ["nyc-ll-144"]
        assert isinstance(decision.latency_ms, float)
        assert decision.policy_version == "1.2.3"
        assert decision.stale is False

    def test_edge_carries_oauth_bearer_when_client_has_auth(self):
        """TRUS-1270 — when the client is constructed with an OAuth auth
        provider, EdgeTransport must include the Bearer header so the
        sidecar's authenticated /v1/decide accepts the request."""
        from trustmodel.oauth import OAuthClientCredentials

        # OAuthClientCredentials.authorization_header() needs a cached
        # token. Build one and stub the provider's _fetch so no real
        # network call happens.
        auth = OAuthClientCredentials(
            client_id="c", client_secret="s", base_url="http://edge.local:8080"
        )
        auth._access_token = "stub-bearer-jwt"
        # Far in the future so the cached token is returned by get_token().
        auth._expires_at = 10**12

        client = trustmodel.TrustModelClient(
            auth=auth,
            edge_url="http://edge.local:8080",
        )
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(200, _edge_response(verdict="allow")),
        ) as mock_post:
            client.guardrails.decide(tool="email.send", args={"to": "x@y.z"})

        sent_headers = mock_post.call_args[1]["headers"]
        assert sent_headers.get("Authorization") == "Bearer stub-bearer-jwt"

    def test_edge_without_auth_provider_sends_no_bearer(self):
        """Pre-TRUS-1270 backward compat: api_key + edge_url clients still
        hit Edge with no Authorization header."""
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
        )
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(200, _edge_response(verdict="allow")),
        ) as mock_post:
            client.guardrails.decide(tool="email.send", args={"to": "x@y.z"})

        sent_headers = mock_post.call_args[1]["headers"]
        assert "Authorization" not in sent_headers


# ── Edge failover ─────────────────────────────────────────────────────


class TestEdgeFailover:
    def _client(self):
        return trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
            base_url="https://aurora.example",
        )

    def test_edge_connect_error_falls_back_to_aurora(self):
        client = self._client()

        def side_effect(url, **kwargs):
            if "edge.local" in url:
                raise requests.exceptions.ConnectionError("no route to host")
            return _http_response(200, _aurora_response(decision="redact"))

        with patch.object(client._session, "post", side_effect=side_effect) as mock_post:
            decision = client.guardrails.decide(tool="email.send", args={}, agent_id="my-agent")

        # Two calls: edge (failed), then aurora
        assert mock_post.call_count == 2
        assert decision.source == "aurora"
        assert decision.verdict == "redact"

    def test_edge_timeout_falls_back_to_aurora(self):
        client = self._client()

        def side_effect(url, **kwargs):
            if "edge.local" in url:
                raise requests.exceptions.Timeout("read timeout")
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=side_effect):
            decision = client.guardrails.decide(tool="email.send", agent_id="my-agent")

        assert decision.source == "aurora"

    def test_edge_5xx_falls_back_to_aurora(self):
        client = self._client()

        def side_effect(url, **kwargs):
            if "edge.local" in url:
                return _http_response(503, {"detail": "policy cache not warm"})
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=side_effect):
            decision = client.guardrails.decide(tool="email.send", agent_id="my-agent")

        assert decision.source == "aurora"

    def test_edge_400_falls_back_to_aurora(self):
        """A 400 from Edge (e.g. unknown tool) also drops to Aurora —
        the SDK never tries to interpret Edge's 4xx semantics."""
        client = self._client()

        def side_effect(url, **kwargs):
            if "edge.local" in url:
                return _http_response(400, {"detail": "bad request"})
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=side_effect):
            decision = client.guardrails.decide(tool="email.send", agent_id="my-agent")

        assert decision.source == "aurora"


# ── No Edge configured ────────────────────────────────────────────────


class TestAuroraOnly:
    def test_no_edge_calls_aurora_directly(self):
        """No edge_url -> single Aurora call, no Edge attempt at all."""
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            base_url="https://aurora.example",
        )

        with patch.object(
            client._session,
            "post",
            return_value=_http_response(200, _aurora_response()),
        ) as mock_post:
            decision = client.guardrails.decide(tool="email.send", agent_id="my-agent")

        mock_post.assert_called_once()
        called_url = mock_post.call_args[0][0]
        assert called_url == "https://aurora.example/api/v1/guardrails/check"
        assert decision.source == "aurora"


# ── fail_mode behaviors ───────────────────────────────────────────────


class TestFailMode:
    def test_fail_closed_edge_down_no_aurora_raises(self):
        client = trustmodel.TrustModelClient(
            edge_url="http://edge.local:8080",
            api_key=None,  # No aurora fallback
            fail_mode="closed",  # default — set explicit for clarity
        )
        with patch.object(
            client._session,
            "post",
            side_effect=requests.exceptions.ConnectionError("down"),
        ):
            with pytest.raises(EdgeUnreachableError) as exc_info:
                client.guardrails.decide(tool="email.send")

        assert "Edge unreachable" in str(exc_info.value)
        assert isinstance(exc_info.value.last_error, TransportError)

    def test_fail_open_edge_down_no_aurora_returns_synthetic_allow(self):
        client = trustmodel.TrustModelClient(
            edge_url="http://edge.local:8080",
            api_key=None,
            fail_mode="open",
        )
        with patch.object(
            client._session,
            "post",
            side_effect=requests.exceptions.ConnectionError("down"),
        ):
            decision = client.guardrails.decide(tool="email.send")

        assert decision.verdict == "allow"
        assert decision.rule_id == "fail_open"
        assert decision.source == "edge"
        assert decision.stale is True


# ── Field translation (Aurora → Decision) ─────────────────────────────


class TestFieldTranslation:
    def test_aurora_decision_field_translation(self):
        """Verify decision/verdict, evidence.rule_id, redactions,
        int->float latency, blank policy_id -> None."""
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345", base_url="https://aurora.example"
        )
        aurora_body = _aurora_response(
            decision="redact",
            policy_id="",  # blank → should normalize to None
            latency_ms=42,  # int → should become float
            evidence={
                "rule_id": "rule-x",
                "redactions": ["body", "recipient.email"],
            },
        )
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(200, aurora_body),
        ):
            d = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert d.verdict == "redact"
        assert d.rule_id == "rule-x"
        assert d.redactions == ["body", "recipient.email"]
        assert isinstance(d.latency_ms, float)
        assert d.latency_ms == 42.0
        assert d.policy_id is None
        assert d.policy_version is None
        assert d.matched_framework_tags == []
        assert d.trust_score == 740
        assert d.stale is False
        assert d.source == "aurora"

    def test_edge_request_body_uses_tool_and_args(self):
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
        )
        captured = {}

        def capture(url, **kwargs):
            captured.update(kwargs)
            captured["url"] = url
            return _http_response(200, _edge_response())

        with patch.object(client._session, "post", side_effect=capture):
            client.guardrails.decide(tool="email.send", args={"to": "x@y.z"}, agent_id="a-1")

        body = captured["json"]
        assert body["tool"] == "email.send"
        assert body["args"] == {"to": "x@y.z"}
        assert "action_type" not in body
        assert "action_payload" not in body
        assert body["agent_id"] == "a-1"

    def test_aurora_request_body_uses_action_type_and_action_payload(self):
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345", base_url="https://aurora.example"
        )
        captured = {}

        def capture(url, **kwargs):
            captured.update(kwargs)
            captured["url"] = url
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=capture):
            client.guardrails.decide(
                tool="email.send",
                args={"to": "x@y.z"},
                agent_id="a-1",
                policy_name="strict",
            )

        body = captured["json"]
        assert body["action_type"] == "email.send"
        assert body["action_payload"] == {"to": "x@y.z"}
        assert body["agent_id"] == "a-1"
        assert body["policy_name"] == "strict"
        assert "tool" not in body
        assert "args" not in body

    def test_subject_attrs_sent_to_edge_dropped_for_aurora(self):
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
            base_url="https://aurora.example",
        )
        captured = []

        def capture(url, **kwargs):
            captured.append((url, kwargs.get("json", {})))
            if "edge.local" in url:
                raise requests.exceptions.ConnectionError("force fallback")
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=capture):
            client.guardrails.decide(
                tool="email.send",
                args={},
                subject="user-1",
                subject_attrs={"role": "admin"},
                agent_id="a-1",
            )

        edge_body = next(b for u, b in captured if "edge.local" in u)
        aurora_body = next(b for u, b in captured if "aurora.example" in u)
        assert edge_body["subject_attrs"] == {"role": "admin"}
        assert "subject_attrs" not in aurora_body


# ── Construction guards ───────────────────────────────────────────────


class TestConstruction:
    def test_construction_neither_edge_nor_api_key_raises(self):
        with pytest.raises(ValidationError):
            trustmodel.TrustModelClient()

    def test_env_var_populates_edge_url_when_not_explicit(self, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_EDGE_URL", "http://from-env:8080")
        client = trustmodel.TrustModelClient(api_key="tm-test-key_12345")
        assert client.edge_url == "http://from-env:8080"

    def test_explicit_edge_url_wins_over_env(self, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_EDGE_URL", "http://from-env:8080")
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://explicit:9090",
        )
        assert client.edge_url == "http://explicit:9090"

    def test_empty_string_disables_edge_even_when_env_set(self, monkeypatch):
        """Pass edge_url='' to explicitly disable, overriding env var."""
        monkeypatch.setenv("TRUSTMODEL_EDGE_URL", "http://from-env:8080")
        client = trustmodel.TrustModelClient(api_key="tm-test-key_12345", edge_url="")
        assert client.edge_url is None

    def test_invalid_fail_mode_raises(self):
        with pytest.raises(ValueError):
            trustmodel.TrustModelClient(api_key="tm-test-key_12345", fail_mode="loud")

    def test_aurora_only_path_requires_agent_id(self):
        """Aurora's /v1/guardrails/check requires agent_id. The SDK
        catches a missing one before issuing the request so callers get
        a clean ValidationError instead of an opaque 400."""
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345", base_url="https://aurora.example"
        )
        with pytest.raises(ValidationError) as exc_info:
            client.guardrails.decide(tool="email.send")  # no agent_id
        assert "agent_id" in str(exc_info.value)


# ── Decision.applied_args helper ──────────────────────────────────────


class TestAppliedArgs:
    def test_applied_args_nulls_redacted_paths(self):
        d = Decision(verdict="redact", redactions=["body", "recipient.email"])
        args = {"recipient": {"email": "x@y.z", "name": "Z"}, "body": "secret"}
        out = d.applied_args(args)
        assert out == {"recipient": {"email": None, "name": "Z"}, "body": None}
        # Original input unchanged.
        assert args == {"recipient": {"email": "x@y.z", "name": "Z"}, "body": "secret"}

    def test_applied_args_tolerates_missing_paths(self):
        d = Decision(verdict="redact", redactions=["nonexistent", "deep.missing.key"])
        args = {"present": "ok"}
        out = d.applied_args(args)
        # No exception; output equals input.
        assert out == {"present": "ok"}

    def test_applied_args_no_redactions_is_passthrough_copy(self):
        d = Decision(verdict="allow")
        args = {"a": 1}
        out = d.applied_args(args)
        assert out == args
        out["a"] = 999  # confirm deep copy semantics
        assert args["a"] == 1
