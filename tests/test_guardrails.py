"""Tests for ``client.guardrails.decide()`` and the Decision model.

Covers the 16-case matrix from docs/agp_p4_sdk_analysis.txt §6:

  Edge success / failover / 5xx / stale / no-edge / fail_mode (closed +
  open) / Aurora field translation / body shape / construction guards /
  env var override / applied_args helper.

Existing test files should remain green — see test_client.py for the
client-level regression set.
"""

from __future__ import annotations

import errno
import json
from unittest.mock import Mock, patch

import pytest
import requests

import trustmodel
from trustmodel import Decision, EdgeUnreachableError
from trustmodel.endpoints._runtime_transport import TransportError
from trustmodel.exceptions import ValidationError

# ── helpers ────────────────────────────────────────────────────────────


def _refused():
    """A ConnectionError carrying positive outage evidence, as requests raises it
    for a refused connection. TRUS-2170: a bare ``ConnectionError("down")`` with
    no cause is no longer evidence of an outage, so fail_mode="open" does not
    apply to it."""
    return requests.exceptions.ConnectionError(
        ConnectionRefusedError(errno.ECONNREFUSED, "Connection refused")
    )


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

        # TRUS-2170: the per-request headers must *remove* the session's default
        # Authorization (the org API key), not merely omit it: requests merges
        # session headers into the call. The real-session check is
        # test_trus2170_edge_fail_open.py::TestEdgeNeverReceivesTheApiKey.
        sent_headers = mock_post.call_args[1]["headers"]
        assert "Authorization" in sent_headers
        assert sent_headers["Authorization"] is None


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
            side_effect=_refused(),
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

    def test_edge_body_carries_policy_name_TRUS_1715(self):
        """TRUS-1715 regression: ``policy_name`` must ride the Edge body,
        not be silently dropped. Pre-fix, ``_build_edge_body`` didn't accept
        the kwarg, so Edge resolved against its fallback ``default`` policy
        regardless of what the caller passed. Reported by Praga @ xspan
        after prod Edge traffic logged 41 decisions with 0 denies while
        Aurora-direct probes matched the caller's requested policy."""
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
            client.guardrails.decide(
                tool="sam.reply",
                args={"body": "hello"},
                agent_id="sam-agent",
                policy_name="xspan-sam-policy",
            )

        body = captured["json"]
        assert (
            body["policy_name"] == "xspan-sam-policy"
        ), f"Edge body dropped policy_name; got {body!r}"
        # Cross-check: the Aurora-side name-mapping applies only on the Aurora
        # builder; Edge keeps the field name unmapped.
        assert body["tool"] == "sam.reply"
        assert body["args"] == {"body": "hello"}

    def test_edge_and_aurora_bodies_carry_same_policy_name(self):
        """TRUS-1715 parity: identical ``decide()`` call must resolve to the
        same policy on Edge vs Aurora-direct. Pre-fix the two builders
        disagreed silently — Aurora carried the field, Edge dropped it,
        so the two transports evaluated against different policies for the
        same call."""
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
            base_url="https://aurora.example",
        )
        captured = []

        def capture(url, **kwargs):
            captured.append((url, kwargs.get("json", {})))
            if "edge.local" in url:
                # Force fallback so we capture both builders on one call.
                raise requests.exceptions.ConnectionError("force fallback")
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=capture):
            client.guardrails.decide(
                tool="sam.reply",
                args={},
                agent_id="sam-agent",
                policy_name="xspan-sam-policy",
            )

        edge_body = next(b for u, b in captured if "edge.local" in u)
        aurora_body = next(b for u, b in captured if "aurora.example" in u)
        assert edge_body["policy_name"] == "xspan-sam-policy"
        assert aurora_body["policy_name"] == "xspan-sam-policy"
        assert edge_body["policy_name"] == aurora_body["policy_name"]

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


# ── TRUS-1556 S1: client.guardrails.bound_policy(slug=...) ────────────


class TestBoundPolicy:
    """Contract tests for the SDK helper wrapping
    ``GET /api/v1/guardrails/agents/{slug}/policy/``.

    We exercise the SDK layer only — the aurora-side view has its own
    13-scenario test suite in ``tests_agent_bound_policy.py``. Focus
    here: URL shape, response passthrough, and defensive shape guards.
    """

    def _response(self, **overrides):
        body = {
            "agent": {
                "slug": "xspan-agent-edge",
                "name": "Xspan Agent Edge",
                "is_active": True,
            },
            "policy": {
                "policy_name": "default",
                "policy_yaml": "name: default\nrules: []\n",
                "is_active": True,
                "published_at": "2026-08-01T00:00:00Z",
                "updated_at": "2026-08-01T00:00:00Z",
                "rule_count": 0,
                "default_action": "deny",
            },
            "available_policies": [
                {
                    "policy_name": "default",
                    "rule_count": 0,
                    "is_active": True,
                    "updated_at": "2026-08-01T00:00:00Z",
                }
            ],
        }
        body.update(overrides)
        return body

    @patch("trustmodel.client.requests.Session.request")
    def test_hits_correct_url_shape(self, mock_request):
        mock_request.return_value = _http_response(200, self._response())
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key",
            organization_id="8f0e579b-0000-0000-0000-000000000000",
        )
        client.guardrails.bound_policy(slug="xspan-agent-edge")
        # requests.Session.request(method, url, ...); URL is the 2nd positional.
        args, kwargs = mock_request.call_args
        url = kwargs.get("url") or (args[1] if len(args) > 1 else "")
        assert url.endswith(
            "/api/v1/guardrails/agents/xspan-agent-edge/policy/"
        ), f"unexpected URL: {url!r}"

    @patch("trustmodel.client.requests.Session.request")
    def test_returns_body_verbatim(self, mock_request):
        expected = self._response()
        mock_request.return_value = _http_response(200, expected)
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        result = client.guardrails.bound_policy(slug="xspan-agent-edge")
        assert result == expected
        assert result["policy"]["default_action"] == "deny"
        assert result["policy"]["policy_yaml"].startswith("name:")

    @patch("trustmodel.client.requests.Session.request")
    def test_available_policies_list_passes_through(self, mock_request):
        expected = self._response(
            available_policies=[
                {"policy_name": "default", "rule_count": 2, "is_active": True, "updated_at": "..."},
                {
                    "policy_name": "xspan-sam-policy",
                    "rule_count": 37,
                    "is_active": True,
                    "updated_at": "...",
                },
            ]
        )
        mock_request.return_value = _http_response(200, expected)
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        result = client.guardrails.bound_policy(slug="xspan-agent-edge")
        assert len(result["available_policies"]) == 2

    def test_empty_slug_raises_validation_error(self):
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.raises(ValidationError):
            client.guardrails.bound_policy(slug="")

    @patch("trustmodel.client.requests.Session.request")
    def test_non_dict_response_raises_validation_error(self, mock_request):
        """Server returning an array (e.g. mis-routed) must not silently
        pass a list into a dict-shaped caller. Regression harness for
        P4b."""
        mock_request.return_value = _http_response(200, ["unexpected"])
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.raises(ValidationError):
            client.guardrails.bound_policy(slug="xspan-agent-edge")

    # TRUS-2342 — the slug went into the path unencoded and ``urljoin``
    # resolves dot segments, so ``".."`` requested
    # ``/api/v1/guardrails/policy/`` with the caller's key. Only what the
    # server route (Django ``<slug:slug>``) accepts may reach the URL.
    @patch("trustmodel.client.requests.Session.request")
    def test_valid_slug_charset_reaches_url_TRUS_2342(self, mock_request):
        mock_request.return_value = _http_response(200, self._response())
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        client.guardrails.bound_policy(slug="synthetic-agent_1")
        args, kwargs = mock_request.call_args
        url = kwargs.get("url") or (args[1] if len(args) > 1 else "")
        assert url.endswith("/api/v1/guardrails/agents/synthetic-agent_1/policy/")

    @pytest.mark.parametrize(
        "slug",
        ["..", ".", "a/b", "x?y=1", "x#y", " a", "a ", "agent\n", "a%2Fb", "agént", None, 123],
    )
    @patch("trustmodel.client.requests.Session.request")
    def test_unsafe_slug_raises_without_request_TRUS_2342(self, mock_request, slug):
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.raises(ValidationError) as exc:
            client.guardrails.bound_policy(slug=slug)
        mock_request.assert_not_called()
        # The rejected value is never repeated in the message.
        if isinstance(slug, str) and len(slug.strip()) > 2:
            assert slug.strip() not in str(exc.value)


# ── TRUS-1556 P2: policy_name deprecation on decide() (3.2.2 → 3.3) ────


class TestPolicyNameDeprecation:
    """Covers the 3.3 breaking-change runway: omitting ``policy_name``
    is a DeprecationWarning in 3.2.2; will be ValidationError in 3.3.
    """

    @patch("trustmodel.endpoints._runtime_transport.requests.Session.post")
    def test_omitting_policy_name_emits_deprecation_warning(self, mock_post):
        mock_post.return_value = _http_response(200, _aurora_response())
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.warns(DeprecationWarning, match="policy_name"):
            client.guardrails.decide(
                tool="email.send",
                agent_id="a1",
                # policy_name intentionally omitted
            )

    @patch("trustmodel.endpoints._runtime_transport.requests.Session.post")
    def test_explicit_policy_name_no_warning(self, mock_post):
        """Passing policy_name explicitly — even 'default' — must NOT warn."""
        mock_post.return_value = _http_response(200, _aurora_response())
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        import warnings as _w

        with _w.catch_warnings():
            _w.simplefilter("error")  # any warning becomes an exception
            client.guardrails.decide(
                tool="email.send",
                agent_id="a1",
                policy_name="default",
            )

    def test_non_string_policy_name_raises(self):
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.raises(ValidationError, match="string"):
            client.guardrails.decide(
                tool="email.send",
                agent_id="a1",
                policy_name=123,  # type: ignore[arg-type]
            )

    def test_empty_string_policy_name_raises(self):
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.raises(ValidationError, match="empty"):
            client.guardrails.decide(
                tool="email.send",
                agent_id="a1",
                policy_name="   ",
            )

    @patch("trustmodel.endpoints._runtime_transport.requests.Session.post")
    def test_deprecated_default_still_uses_default_policy(self, mock_post):
        """Runway period: legacy behaviour still works, just noisily."""
        mock_post.return_value = _http_response(200, _aurora_response())
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        import warnings as _w

        with _w.catch_warnings():
            _w.simplefilter("ignore", DeprecationWarning)
            client.guardrails.decide(tool="email.send", agent_id="a1")
        # The Aurora POST was called; body carried policy_name="default".
        _, kwargs = mock_post.call_args
        assert kwargs["json"]["policy_name"] == "default"


# ── TRUS-1556 P4c: HTML response detection ─────────────────────────────


class TestHTMLResponseDetection:
    @patch("trustmodel.client.requests.Session.request")
    def test_html_content_type_raises_clear_api_error(self, mock_request):
        """Aurora accidentally returning HTML (Django 404 page, browsable
        renderer) must surface as APIError, not a JSONDecodeError deep in
        the parser."""
        response = Mock(spec=requests.Response)
        response.status_code = 200
        response.headers = {"Content-Type": "text/html; charset=utf-8"}
        response.text = "<html><body>Not Found</body></html>"
        response.request = Mock(url="http://example.com/x")
        mock_request.return_value = response
        from trustmodel.exceptions import APIError

        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        with pytest.raises(APIError) as exc:
            client.get("/api/agent-evaluation/frameworks/")
        assert exc.value.error_code == "html_response"

    @patch("trustmodel.client.requests.Session.request")
    def test_accept_header_forced_on_every_request(self, mock_request):
        """P4c belt-and-suspenders: even if session default gets stripped,
        every request sends Accept: application/json explicitly."""
        mock_request.return_value = _http_response(200, {"ok": True})
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        client.get("/api/anything/")
        _, kwargs = mock_request.call_args
        assert kwargs["headers"]["Accept"] == "application/json"


class TestClientDefaultAgentId:
    """TRUS-1694 story 6 — decide() falls back to the client-wide agent_id."""

    def test_edge_body_carries_client_default_agent_id(self):
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
            agent_id="sophia-agent",
        )
        captured = {}

        def capture(url, **kwargs):
            captured.update(kwargs)
            return _http_response(200, _edge_response())

        with patch.object(client._session, "post", side_effect=capture):
            client.guardrails.decide(tool="email.send", policy_name="default")

        assert captured["json"]["agent_id"] == "sophia-agent"

    def test_per_call_agent_id_overrides_client_default(self):
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
            agent_id="sophia-agent",
        )
        captured = {}

        def capture(url, **kwargs):
            captured.update(kwargs)
            return _http_response(200, _edge_response())

        with patch.object(client._session, "post", side_effect=capture):
            client.guardrails.decide(
                tool="email.send", agent_id="other-agent", policy_name="default"
            )

        assert captured["json"]["agent_id"] == "other-agent"

    def test_aurora_only_default_agent_id_satisfies_required_check(self):
        # Aurora requires agent_id; the client default must satisfy it so
        # decide() doesn't raise when the per-call arg is omitted.
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            base_url="https://aurora.example",
            agent_id="sophia-agent",
        )
        captured = {}

        def capture(url, **kwargs):
            captured.update(kwargs)
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=capture):
            client.guardrails.decide(tool="email.send", policy_name="default")

        assert captured["json"]["agent_id"] == "sophia-agent"


# ── TRUS-2159: fail_mode on the Aurora path ───────────────────────────


class TestTransportErrorClassification:
    """Unit-level truth table for ``TransportError.is_availability_failure``.

    The behavioural tests below exercise this through ``decide()``; this
    class pins the rule directly so a future edit to the status ranges
    fails here first, with an unambiguous message.
    """

    @pytest.mark.parametrize(
        "status_code",
        [500, 502, 503, 504, 599],
        ids=["500", "502", "503", "504", "599"],
    )
    def test_availability_failures(self, status_code):
        assert TransportError("boom", status_code=status_code).is_availability_failure

    def test_no_answer_with_outage_evidence_is_availability(self):
        assert TransportError("boom", outage=True).is_availability_failure

    def test_no_answer_without_outage_evidence_is_not_availability(self):
        """TRUS-2170: NXDOMAIN, a TLS failure or an unrecognized error."""
        assert not TransportError("boom").is_availability_failure

    @pytest.mark.parametrize(
        "status_code",
        [400, 401, 403, 404, 422, 429, 301, 302],
        ids=["400", "401", "403", "404", "422", "429", "301", "302"],
    )
    def test_caller_errors_are_not_availability_failures(self, status_code):
        assert not TransportError("nope", status_code=status_code).is_availability_failure


class TestFailModeAuroraPath:
    """TRUS-2159. Before the fix the Aurora call was unguarded, so the
    fail_mode block was unreachable whenever Aurora was configured.
    """

    def _aurora_only(self, fail_mode="open"):
        """No edge_url — Aurora is the only transport, as for every
        Direct HTTP agent."""
        return trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            base_url="https://aurora.example",
            fail_mode=fail_mode,
        )

    # ── availability failures are absorbed by fail_mode ──────────────

    def test_fail_open_aurora_connect_error_returns_synthetic_allow(self):
        client = self._aurora_only(fail_mode="open")
        with patch.object(
            client._session,
            "post",
            side_effect=_refused(),
        ):
            decision = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert decision.verdict == "allow"
        assert decision.rule_id == "fail_open"
        assert decision.stale is True
        # The transport that actually failed, so a stale allow stays diagnosable.
        assert decision.source == "aurora"
        assert "Aurora unreachable" in decision.reason

    def test_fail_open_aurora_timeout_returns_synthetic_allow(self):
        client = self._aurora_only(fail_mode="open")
        with patch.object(
            client._session, "post", side_effect=requests.exceptions.Timeout("read timeout")
        ):
            decision = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert decision.verdict == "allow"
        assert decision.stale is True

    @pytest.mark.parametrize("status_code", [500, 502, 503])
    def test_fail_open_aurora_5xx_returns_synthetic_allow(self, status_code):
        client = self._aurora_only(fail_mode="open")
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(status_code, {"detail": "upstream exploded"}),
        ):
            decision = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert decision.verdict == "allow"
        assert decision.stale is True

    def test_fail_open_aurora_non_json_body_returns_synthetic_allow(self):
        """A 200 whose body will not parse means no decision was obtained."""
        client = self._aurora_only(fail_mode="open")
        bad = Mock(spec=requests.Response)
        bad.status_code = 200
        bad.json.side_effect = ValueError("not json")
        bad.text = "<html>502 Bad Gateway</html>"

        with patch.object(client._session, "post", return_value=bad):
            decision = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert decision.verdict == "allow"
        assert decision.stale is True

    def test_fail_closed_aurora_unreachable_raises_documented_error(self):
        """fail_closed must refuse through the documented public exception,
        not leak the internal TransportError."""
        client = self._aurora_only(fail_mode="closed")
        with patch.object(
            client._session, "post", side_effect=requests.exceptions.ConnectionError("down")
        ):
            with pytest.raises(EdgeUnreachableError) as exc_info:
                client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert "Aurora unreachable" in str(exc_info.value)
        assert isinstance(exc_info.value.last_error, TransportError)

    def test_fail_open_both_transports_fail_names_the_last_error(self):
        client = trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
            base_url="https://aurora.example",
            fail_mode="open",
        )
        with patch.object(
            client._session,
            "post",
            side_effect=_refused(),
        ) as mock_post:
            decision = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert mock_post.call_count == 2  # edge attempted, then aurora
        assert decision.verdict == "allow"
        assert decision.stale is True
        assert decision.source == "aurora"
        assert "Edge and Aurora unreachable" in decision.reason
        # TRUS-2170: the reason names the failure by exception class and error
        # code only; exception messages (which repeat URLs) stay out of it.
        assert "ConnectionRefusedError" in decision.reason
        assert "ECONNREFUSED" in decision.reason
        assert "Connection refused" not in decision.reason

    # ── caller errors are NOT absorbed, even under fail_open ─────────

    @pytest.mark.parametrize(
        "status_code",
        [400, 404, 422],
        ids=["400-bad-request", "404-not-found", "422-unprocessable"],
    )
    def test_fail_open_does_not_swallow_4xx(self, status_code):
        """A malformed request must never become a permit. This is the
        failure mode that makes a naive ``except TransportError`` wrap
        dangerous: the request was answered, just rejected."""
        client = self._aurora_only(fail_mode="open")
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(status_code, {"detail": "bad request"}),
        ):
            with pytest.raises(TransportError) as exc_info:
                client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert exc_info.value.status_code == status_code

    @pytest.mark.parametrize("status_code", [401, 403], ids=["401", "403"])
    def test_fail_open_does_not_swallow_auth_errors(self, status_code):
        """A bad or expired credential must not silently become
        "allow everything" — the most dangerous place to fail open."""
        client = self._aurora_only(fail_mode="open")
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(status_code, {"detail": "unauthorized"}),
        ):
            with pytest.raises(TransportError) as exc_info:
                client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert exc_info.value.status_code == status_code

    def test_fail_open_does_not_swallow_429(self):
        """Rate limited is not availability: allowing on 429 would let a
        caller exceed their limit by exceeding it."""
        client = self._aurora_only(fail_mode="open")
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(429, {"detail": "slow down"}),
        ):
            with pytest.raises(TransportError) as exc_info:
                client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert exc_info.value.status_code == 429

    # ── regressions ──────────────────────────────────────────────────

    def test_successful_aurora_call_is_unchanged(self):
        client = self._aurora_only(fail_mode="open")
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(200, _aurora_response(decision="deny")),
        ):
            decision = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert decision.verdict == "deny"
        assert decision.source == "aurora"
        assert decision.stale is False
        assert decision.rule_id == "aurora-rule-1"

    def test_missing_agent_id_still_raises_validation_error_not_fail_open(self):
        """The agent_id guard sits before the transport call and is a caller
        error — fail_open must not convert it into an allow."""
        client = self._aurora_only(fail_mode="open")
        with patch.object(client._session, "post") as mock_post:
            with pytest.raises(ValidationError):
                client.guardrails.decide(tool="email.send", policy_name="default")

        mock_post.assert_not_called()


class TestEdgeBehaviourUnchangedByTRUS2159:
    """The classifier is consulted ONLY on the Aurora path.

    Edge deliberately falls back on *any* transport error, 4xx included —
    ``test_edge_400_falls_back_to_aurora`` states the intent: the SDK does
    not interpret Edge's 4xx semantics. These pin that the TRUS-2159
    classifier did not leak into the Edge branch.
    """

    def _client(self, fail_mode="open"):
        return trustmodel.TrustModelClient(
            api_key="tm-test-key_12345",
            edge_url="http://edge.local:8080",
            base_url="https://aurora.example",
            fail_mode=fail_mode,
        )

    @pytest.mark.parametrize(
        "status_code", [400, 401, 403, 429, 500, 503], ids=lambda s: f"edge-{s}"
    )
    def test_every_edge_status_still_falls_back_to_aurora(self, status_code):
        client = self._client()

        def side_effect(url, **kwargs):
            if "edge.local" in url:
                return _http_response(status_code, {"detail": "edge said no"})
            return _http_response(200, _aurora_response())

        with patch.object(client._session, "post", side_effect=side_effect) as mock_post:
            decision = client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert mock_post.call_count == 2
        assert decision.source == "aurora"
        assert decision.verdict == "allow"

    def test_edge_4xx_then_aurora_4xx_propagates_the_aurora_error(self):
        """Edge's 4xx is swallowed as before; Aurora's is not. The caller
        sees the Aurora failure, not a fail_open allow."""
        client = self._client(fail_mode="open")
        with patch.object(
            client._session,
            "post",
            return_value=_http_response(400, {"detail": "bad request"}),
        ):
            with pytest.raises(TransportError) as exc_info:
                client.guardrails.decide(tool="email.send", agent_id="a-1")

        assert exc_info.value.status_code == 400
        assert "aurora" in str(exc_info.value).lower()
