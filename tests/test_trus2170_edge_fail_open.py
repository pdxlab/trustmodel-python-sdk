"""TRUS-2170 — ``guardrails.decide()`` fails open only on a network outage.

Before this fix, an Edge-only client (``edge_url`` set, no API key or OAuth)
with ``fail_mode="open"`` returned ``verdict="allow"`` for *any* Edge failure:
a 401 from a revoked credential, a 403 whose body said ``deny``, a 5xx, a
non-JSON reply, a mistyped ``edge_url``. The guardrail was silently disabled.

The rule now matches the Node SDK (TRUS-2167) and the MCP server's guardrails
tool:

* Edge **answered** (any HTTP status, or a 2xx without a usable decision) and
  no Aurora decision replaced it → ``EdgeRefusedError``, in both fail modes.
* Edge **unreachable with positive evidence of an outage** (refused, reset or
  aborted connection, timeout, unreachable host or network, ``EAI_AGAIN``)
  → ``fail_mode`` applies.
* Edge unreachable **without** that evidence (NXDOMAIN, TLS failure, anything
  unrecognized) → ``EdgeUnreachableError`` in both fail modes.
* A request that **could not be built** (bad ``edge_url``, bad header, args
  JSON rejects) → ``ValidationError``; never an allow, never a fallback.

Why these tests use a real HTTP server
---------------------------------------
``tests/test_guardrails.py`` patches ``client._session.post``, which bypasses
the client's urllib3 retry adapter. On a real client that adapter turns a
repeated 429/5xx into ``requests.RetryError`` with **no status code**, which is
how an Edge 500 and an Aurora 429 failed open in 3.9.0 while every mocked test
passed. Every HTTP-status test here runs through the client's real session
against a loopback stub server inside the test process. Connect-level faults
(DNS, unreachable host, TLS) are injected at urllib3's ``create_connection``
or ``SSLContext.wrap_socket``, so the real requests/urllib3 wrapping is what
gets classified.

Synthetic data only. Nothing leaves the machine.
"""

from __future__ import annotations

import datetime
import errno
import json
import logging
import socket
import ssl
import struct
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Set
from unittest.mock import PropertyMock, patch

import pytest
import requests
import urllib3.exceptions as urllib3_exc

import trustmodel
from trustmodel import EdgeRefusedError, EdgeUnreachableError
from trustmodel.endpoints import guardrails as guardrails_module
from trustmodel.endpoints._runtime_transport import (
    _MAX_CAUSES,
    TransportError,
    _causes,
    _is_network_outage,
    _status_from_retry_error,
)
from trustmodel.exceptions import TrustModelError, ValidationError
from trustmodel.utils.validation import validate_edge_url

SYNTHETIC_KEY = "tm-synthetic-key_000000"
MARKER = "SYNTHETIC-SERVER-TEXT-7f3a"

# ── loopback stub server ──────────────────────────────────────────────

# Ports the closed_port fixture has handed out. closed_port releases its port
# before the test runs, so a Stub started after it could be given the same port
# by the OS. The "refused" Edge would then be a live server at Aurora's origin,
# and the SDK correctly drops the Aurora fallback for a same-origin edge_url.
# Seen on CI on 23 Nov: Edge 503 -> EdgeRefusedError where the test expected
# EdgeUnreachableError. A Stub started before closed_port can't collide, because
# its port is still bound.
_CLOSED_PORTS: Set[int] = set()


def _bind_stub_server(handler: Any, server_cls: Any = ThreadingHTTPServer) -> Any:
    """Bind a loopback server on a port closed_port has not handed out."""
    rejected = []
    try:
        while True:
            server = server_cls(("127.0.0.1", 0), handler)
            if int(server.server_address[1]) not in _CLOSED_PORTS:
                return server
            rejected.append(server)  # keep it bound so the next bind gets another port
    finally:
        for server in rejected:
            server.server_close()


class Stub:
    """A loopback HTTP server inside the test process.

    One behaviour at a time, set with ``reply`` / ``close_without_reply`` /
    ``truncate_body`` / ``delay``. Records every request it receives.
    """

    def __init__(self) -> None:
        self.requests: List[Dict[str, Any]] = []
        self._status = 200
        self._body = b"{}"
        self._content_type = "application/json"
        self._mode = "reply"
        self._delay = 0.0
        self._location = ""
        self._routes: Dict[str, Any] = {}
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                stub.requests.append(
                    {"path": self.path, "headers": dict(self.headers), "body": raw}
                )
                if stub._delay:
                    time.sleep(stub._delay)
                for suffix, (status, payload) in stub._routes.items():
                    if self.path.endswith(suffix):
                        out = json.dumps(payload).encode()
                        self.send_response(status)
                        self.send_header("Content-Type", "application/json")
                        self.send_header("Content-Length", str(len(out)))
                        self.end_headers()
                        self.wfile.write(out)
                        return
                if stub._mode == "close":
                    self.close_connection = True
                    return
                if stub._mode == "reset":
                    # Status line, headers and part of the body, then a TCP reset
                    # (SO_LINGER 0), as an Edge that crashes mid-reply produces.
                    self.send_response(stub._status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "100")
                    self.end_headers()
                    self.wfile.write(b'{"verdict": "de')
                    self.wfile.flush()
                    self.connection.setsockopt(
                        socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0)
                    )
                    self.connection.close()
                    self.close_connection = True
                    return
                if stub._mode == "truncate":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "100")
                    self.end_headers()
                    self.wfile.write(b'{"verdict"')
                    self.wfile.flush()
                    self.close_connection = True
                    return
                self.send_response(stub._status)
                self.send_header("Content-Type", stub._content_type)
                if stub._location:
                    self.send_header("Location", stub._location)
                self.send_header("Content-Length", str(len(stub._body)))
                self.end_headers()
                self.wfile.write(stub._body)

            def log_message(self, *args: Any) -> None:
                pass

        self.server = _bind_stub_server(Handler)
        self.server.daemon_threads = True
        # A short poll interval: shutdown() waits up to one interval (default 0.5 s).
        self._thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
        )
        self._thread.start()

    @property
    def port(self) -> int:
        return int(self.server.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def reply(
        self, status: int, body: Any = None, *, raw: Optional[bytes] = None, ctype: str = ""
    ) -> Stub:
        self._mode = "reply"
        self._status = status
        self._body = raw if raw is not None else json.dumps(body or {}).encode()
        self._content_type = ctype or "application/json"
        return self

    def route(self, path_suffix: str, status: int, body: Any) -> Stub:
        """Answer requests whose path ends with ``path_suffix`` with this reply."""
        self._routes[path_suffix] = (status, body)
        return self

    def redirect(self, status: int, location: str) -> Stub:
        self.reply(status, {"detail": "moved"})
        self._location = location
        return self

    def status_then_reset(self, status: int) -> Stub:
        self._mode = "reset"
        self._status = status
        return self

    def close_without_reply(self) -> Stub:
        self._mode = "close"
        return self

    def truncate_body(self) -> Stub:
        self._mode = "truncate"
        return self

    def delay(self, seconds: float) -> Stub:
        self._delay = seconds
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def edge():
    stub = Stub().reply(200, _edge_body())
    yield stub
    stub.stop()


@pytest.fixture
def aurora():
    stub = Stub().reply(200, _aurora_body())
    yield stub
    stub.stop()


@pytest.fixture
def closed_port():
    """A loopback port with nothing listening: connecting is refused.

    The socket is closed rather than held: on macOS, connecting to a bound port
    that isn't listening times out instead of being refused. Stubs skip the
    port instead (see _CLOSED_PORTS).
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    sock.close()
    _CLOSED_PORTS.add(port)
    yield port
    _CLOSED_PORTS.discard(port)


class TestStubNeverTakesTheClosedPort:
    """Regression for the CI flake of 23 Nov (see _CLOSED_PORTS)."""

    def test_a_port_handed_out_by_closed_port_is_skipped(self, closed_port):
        ports = iter([closed_port, closed_port, 1])
        closed = []

        class FakeServer:
            def __init__(self, address: Any, handler: Any) -> None:
                self.server_address = (address[0], next(ports))

            def server_close(self) -> None:
                closed.append(self.server_address[1])

        server = _bind_stub_server(object, server_cls=FakeServer)
        assert server.server_address[1] == 1
        assert closed == [closed_port, closed_port]  # rejected binds are released


# ── helpers ───────────────────────────────────────────────────────────


def _edge_body(**overrides: Any) -> Dict[str, Any]:
    body = {
        "verdict": "deny",
        "rule_id": "synthetic-rule",
        "reason": "synthetic",
        "redactions": [],
        "matched_framework_tags": [],
        "latency_ms": 0.4,
        "policy_id": "synthetic-policy",
        "policy_version": "1",
        "stale": False,
    }
    body.update(overrides)
    return body


def _aurora_body(**overrides: Any) -> Dict[str, Any]:
    body = {
        "decision": "deny",
        "policy_id": "synthetic-aurora-policy",
        "reason": "synthetic",
        "evidence": {"rule_id": "synthetic-aurora-rule"},
        "latency_ms": 3,
    }
    body.update(overrides)
    return body


def _edge_only(edge_url: str, fail_mode: str, max_retries: int = 0):
    return trustmodel.TrustModelClient(
        edge_url=edge_url, api_key=None, fail_mode=fail_mode, max_retries=max_retries
    )


def _edge_and_aurora(edge_url: str, aurora_url: str, fail_mode: str, max_retries: int = 0):
    return trustmodel.TrustModelClient(
        api_key=SYNTHETIC_KEY,
        edge_url=edge_url,
        base_url=aurora_url,
        fail_mode=fail_mode,
        max_retries=max_retries,
    )


def _aurora_only(aurora_url: str, fail_mode: str, max_retries: int = 0):
    return trustmodel.TrustModelClient(
        api_key=SYNTHETIC_KEY,
        base_url=aurora_url,
        edge_url="",
        fail_mode=fail_mode,
        max_retries=max_retries,
    )


def _decide(client, **overrides: Any):
    kwargs: Dict[str, Any] = {
        "tool": "email.send",
        "args": {"recipient_domain": "example.com"},
        "subject": "synthetic-user-1",
        "agent_id": "synthetic-agent",
        "policy_name": "default",
    }
    kwargs.update(overrides)
    return client.guardrails.decide(**kwargs)


def _connect_fault(exc: BaseException):
    """Make every new connection fail with ``exc``, as the OS would report it.

    Patched at urllib3's ``create_connection`` so urllib3 and requests wrap the
    error exactly as they do for a real failure.
    """
    return patch("urllib3.util.connection.create_connection", side_effect=exc)


def _assert_fail_open_allow(decision) -> None:
    assert decision.verdict == "allow"
    assert decision.rule_id == "fail_open"
    assert decision.stale is True
    assert decision.source == "edge"


BOTH_MODES = pytest.mark.parametrize("fail_mode", ["open", "closed"])


# ── 1. Edge answered with an HTTP error → refused, both modes ─────────


class TestEdgeAnsweredRefuses:
    @BOTH_MODES
    @pytest.mark.parametrize("status", [300, 400, 401, 403, 404, 409, 422, 429, 500, 502, 503, 504])
    def test_http_error_raises_refused_never_allow(self, edge, fail_mode, status):
        edge.reply(status, {"detail": "synthetic"})
        client = _edge_only(edge.url, fail_mode)

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(client)

        assert exc_info.value.status_code == status
        assert not isinstance(exc_info.value, EdgeUnreachableError)
        assert f"HTTP {status}" in str(exc_info.value)
        assert "no Aurora fallback is configured" in str(exc_info.value)

    def test_ticket_repro_403_with_deny_body_under_fail_open(self, edge):
        """The exact reproduction from the ticket."""
        edge.reply(403, {"verdict": "deny"})
        client = _edge_only(edge.url, "open")

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(client)

        assert exc_info.value.status_code == 403

    def test_revoked_credential_401_is_one_request_and_carries_the_transport_error(self, edge):
        edge.reply(401, {"detail": "missing or malformed Authorization header"})
        client = _edge_only(edge.url, "open", max_retries=3)

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(client)

        last = exc_info.value.last_error
        assert isinstance(last, TransportError)
        assert last.answered is True
        assert last.outage is False
        assert last.status_code == 401
        assert len(edge.requests) == 1  # a 401 is not retried

    @pytest.mark.parametrize("status", [429, 500, 503])
    def test_status_survives_the_retry_adapter(self, edge, status):
        """The 3.9.0 defect: urllib3 retried the status, raised RetryError with
        no status code, and that was treated as 'Edge unreachable'."""
        edge.reply(status, {"detail": "synthetic"})
        client = _edge_only(edge.url, "open", max_retries=1)

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(client)

        assert exc_info.value.status_code == status
        assert len(edge.requests) == 2  # the adapter retried once; Edge answered both
        assert isinstance(exc_info.value.last_error.cause, requests.exceptions.RetryError)

    def test_edge_cold_policy_cache_503_is_refused(self, edge):
        """trustmodel-edge answers 503 'policy cache not warm' under its own
        fail-closed policy. That is Edge's decision, not an outage."""
        edge.reply(503, {"detail": "policy cache not warm"})
        with pytest.raises(EdgeRefusedError):
            _decide(_edge_only(edge.url, "open"))

    def test_refused_is_a_trustmodel_error_but_not_unreachable(self, edge):
        edge.reply(403, {"verdict": "deny"})
        client = _edge_only(edge.url, "closed")

        with pytest.raises(TrustModelError):
            _decide(client)
        try:
            _decide(client)
        except EdgeUnreachableError:  # pragma: no cover - the assertion
            pytest.fail("EdgeRefusedError must be distinguishable from EdgeUnreachableError")
        except EdgeRefusedError:
            pass


# ── 2. Edge answered with a malformed 2xx → refused, both modes ───────


MALFORMED_BODIES = [
    pytest.param(b"<html>SYNTHETIC gateway page</html>", "text/html", id="html"),
    pytest.param(b"", "application/json", id="empty-body"),
    pytest.param(b'[["verdict", "allow"]]', "application/json", id="json-list-of-pairs"),
    pytest.param(b"5", "application/json", id="json-number"),
    pytest.param(b'"allow"', "application/json", id="json-string"),
    pytest.param(b"null", "application/json", id="json-null"),
    pytest.param(b"{}", "application/json", id="no-verdict"),
    pytest.param(b'{"verdict": ""}', "application/json", id="empty-verdict"),
    pytest.param(b'{"verdict": null}', "application/json", id="null-verdict"),
    pytest.param(b'{"verdict": ["allow"]}', "application/json", id="list-verdict"),
    pytest.param(b'{"verdict": 1}', "application/json", id="number-verdict"),
    pytest.param(b'{"verdict": "ALLOW"}', "application/json", id="wrong-case"),
    pytest.param(b'{"verdict": "escalate"}', "application/json", id="unknown-verdict"),
]


class TestEdgeMalformedReplyRefuses:
    @BOTH_MODES
    @pytest.mark.parametrize("raw,ctype", MALFORMED_BODIES)
    def test_malformed_2xx_raises_refused_never_allow(self, edge, fail_mode, raw, ctype):
        edge.reply(200, raw=raw, ctype=ctype)

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, fail_mode))

        assert "malformed reply" in str(exc_info.value)
        assert exc_info.value.status_code is None
        assert exc_info.value.last_error.malformed is True

    @pytest.mark.parametrize("verdict", ["allow", "deny", "redact"])
    def test_valid_verdicts_still_return_a_decision(self, edge, verdict):
        edge.reply(200, _edge_body(verdict=verdict))
        decision = _decide(_edge_only(edge.url, "open"))

        assert decision.verdict == verdict
        assert decision.policy_action == verdict
        assert decision.source == "edge"
        assert decision.stale is False

    def test_audit_verdict_still_normalizes_to_allow(self, edge):
        """TRUS-2158 regression: ``audit`` is a valid Edge verdict."""
        edge.reply(200, _edge_body(verdict="audit"))
        decision = _decide(_edge_only(edge.url, "open"))

        assert decision.verdict == "allow"
        assert decision.policy_action == "audit"

    @pytest.mark.parametrize("latency", ["abc", None, [], "1e999"])
    def test_bad_latency_does_not_turn_a_decision_into_an_exception(self, edge, latency):
        edge.reply(200, _edge_body(verdict="deny", latency_ms=latency))
        decision = _decide(_edge_only(edge.url, "open"))

        assert decision.verdict == "deny"
        assert decision.latency_ms == 0.0


# ── 3. Edge unreachable with outage evidence → fail_mode applies ──────


OUTAGE_FAULTS = [
    pytest.param(socket.timeout("timed out"), id="connect-timeout"),
    pytest.param(OSError(errno.EHOSTUNREACH, "No route to host"), id="host-unreachable"),
    pytest.param(OSError(errno.ENETUNREACH, "Network is unreachable"), id="network-unreachable"),
    pytest.param(ConnectionResetError(errno.ECONNRESET, "reset"), id="connection-reset"),
    pytest.param(
        socket.gaierror(socket.EAI_AGAIN, "Temporary failure in name resolution"),
        id="dns-eai-again",
    ),
]


class TestEdgeOutageAppliesFailMode:
    def test_connection_refused_open_allows(self, closed_port):
        decision = _decide(_edge_only(f"http://127.0.0.1:{closed_port}", "open"))
        _assert_fail_open_allow(decision)

    def test_connection_refused_closed_raises_unreachable(self, closed_port):
        with pytest.raises(EdgeUnreachableError) as exc_info:
            _decide(_edge_only(f"http://127.0.0.1:{closed_port}", "closed"))
        assert "Edge unreachable and no Aurora fallback configured" in str(exc_info.value)
        assert "fail_mode=closed" in str(exc_info.value)

    @BOTH_MODES
    def test_connection_closed_without_reply(self, edge, fail_mode):
        edge.close_without_reply()
        client = _edge_only(edge.url, fail_mode)
        if fail_mode == "open":
            _assert_fail_open_allow(_decide(client))
        else:
            with pytest.raises(EdgeUnreachableError):
                _decide(client)

    @BOTH_MODES
    def test_read_timeout(self, edge, fail_mode, monkeypatch):
        monkeypatch.setattr(guardrails_module, "_EDGE_TIMEOUT_SECONDS", 0.2)
        edge.delay(1.0).reply(200, _edge_body(verdict="deny"))
        client = _edge_only(edge.url, fail_mode)
        if fail_mode == "open":
            _assert_fail_open_allow(_decide(client))
        else:
            with pytest.raises(EdgeUnreachableError):
                _decide(client)

    @BOTH_MODES
    @pytest.mark.parametrize("fault", OUTAGE_FAULTS)
    def test_connect_level_outage(self, fail_mode, fault):
        client = _edge_only("http://edge.synthetic.test:8080", fail_mode)
        with _connect_fault(fault):
            if fail_mode == "open":
                _assert_fail_open_allow(_decide(client))
            else:
                with pytest.raises(EdgeUnreachableError):
                    _decide(client)


# ── 4. Edge unreachable without outage evidence → never allow ─────────


NON_OUTAGE_FAULTS = [
    pytest.param(
        socket.gaierror(socket.EAI_NONAME, "nodename nor servname provided, or not known"),
        id="dns-nxdomain",
    ),
    pytest.param(OSError(errno.EACCES, "Permission denied"), id="permission-denied"),
    pytest.param(OSError(errno.EADDRNOTAVAIL, "Can't assign address"), id="addr-not-avail"),
]
if hasattr(socket, "EAI_FAIL"):
    NON_OUTAGE_FAULTS.append(
        pytest.param(socket.gaierror(socket.EAI_FAIL, "Non-recoverable failure"), id="dns-fail")
    )


class TestEdgeFailureWithoutOutageEvidenceNeverAllows:
    @BOTH_MODES
    @pytest.mark.parametrize("fault", NON_OUTAGE_FAULTS)
    def test_connect_level_non_outage(self, fail_mode, fault):
        client = _edge_only("http://edge.synthetic.test:8080", fail_mode)
        with _connect_fault(fault):
            with pytest.raises(EdgeUnreachableError) as exc_info:
                _decide(client)
        if fail_mode == "open":
            assert "without evidence of a network outage" in str(exc_info.value)

    @BOTH_MODES
    def test_tls_certificate_verification_failure(self, edge, fail_mode):
        client = _edge_only(f"https://127.0.0.1:{edge.port}", fail_mode)
        failure = ssl.SSLCertVerificationError(
            1, "[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"
        )
        with patch.object(ssl.SSLContext, "wrap_socket", side_effect=failure):
            with pytest.raises(EdgeUnreachableError):
                _decide(client)

    @BOTH_MODES
    def test_real_tls_handshake_against_a_plain_http_port(self, edge, fail_mode):
        """No patching: an https:// URL pointed at a port that speaks plain HTTP."""
        with pytest.raises(EdgeUnreachableError) as exc_info:
            _decide(_edge_only(f"https://127.0.0.1:{edge.port}", fail_mode))
        assert isinstance(exc_info.value.last_error.cause, requests.exceptions.SSLError)

    @BOTH_MODES
    def test_body_cut_off_mid_reply(self, edge, fail_mode):
        """Edge answered 200, then the body stopped short. The status was read
        first, so it is an answer: a malformed reply, never an outage. (urllib3
        2.x raises IncompleteRead while reading; 1.26 returns the partial body,
        which fails to parse. Both end here.)"""
        edge.truncate_body()
        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, fail_mode))
        assert exc_info.value.status_code is None
        assert exc_info.value.last_error.status_code == 200

    def test_bare_connection_error_without_a_cause_is_not_evidence(self):
        client = _edge_only("http://edge.synthetic.test:8080", "open")
        with patch.object(
            client._session, "post", side_effect=requests.exceptions.ConnectionError("down")
        ):
            with pytest.raises(EdgeUnreachableError):
                _decide(client)


# ── 5. Requests that cannot be built → ValidationError, no I/O ────────


INVALID_EDGE_URLS = [
    pytest.param("127.0.0.1:{port}", id="no-scheme-ip"),
    pytest.param("edge.synthetic.test:8080", id="no-scheme-host"),
    pytest.param("//edge.synthetic.test:8080", id="scheme-relative"),
    pytest.param("ftp://127.0.0.1:{port}", id="ftp"),
    pytest.param("http://", id="no-host"),
    pytest.param("http://:{port}", id="port-only"),
    pytest.param("http://synthetic-user:synthetic-pass@127.0.0.1:{port}", id="credentials"),
    pytest.param("http://synthetic-user@127.0.0.1:{port}", id="username-only"),
    pytest.param("http://127.0.0.1:{port}?x=1", id="query"),
    pytest.param("http://127.0.0.1:{port}?", id="empty-query"),
    pytest.param("http://127.0.0.1:{port}#frag", id="fragment"),
    pytest.param("http://127.0.0.1:99999", id="port-out-of-range"),
    pytest.param("http://127.0.0.1:port", id="port-not-numeric"),
    pytest.param("http://127.0.0.1 :{port}", id="inner-space"),
    pytest.param("http://127.0.\n0.1:{port}", id="inner-newline"),
]


class TestUnbuildableRequestsRaiseValidationError:
    @BOTH_MODES
    @pytest.mark.parametrize("template", INVALID_EDGE_URLS)
    def test_invalid_edge_url_edge_only(self, edge, fail_mode, template):
        client = _edge_only(template.format(port=edge.port), fail_mode)

        with pytest.raises(ValidationError) as exc_info:
            _decide(client)

        assert edge.requests == []  # nothing was sent
        assert "synthetic-pass" not in str(exc_info.value)
        assert "edge_url" in str(exc_info.value)

    @pytest.mark.parametrize("template", INVALID_EDGE_URLS)
    def test_invalid_edge_url_never_falls_back_to_aurora(self, edge, aurora, template):
        client = _edge_and_aurora(template.format(port=edge.port), aurora.url, "open")

        with pytest.raises(ValidationError):
            _decide(client)

        assert edge.requests == []
        assert aurora.requests == []

    def test_bad_edge_url_does_not_break_client_construction(self):
        client = trustmodel.TrustModelClient(api_key=SYNTHETIC_KEY, edge_url="edge:8080")
        assert client.edge_url == "edge:8080"

    def test_runtime_change_to_edge_url_is_checked(self, edge):
        client = _edge_only(edge.url, "open")
        client.edge_url = "edge.synthetic.test:8080"
        with pytest.raises(ValidationError):
            _decide(client)
        assert edge.requests == []

    @pytest.mark.parametrize(
        "suffix", ["", "/", "/edge-prefix"], ids=["bare", "trailing-slash", "path-prefix"]
    )
    def test_valid_edge_urls_are_accepted(self, edge, suffix):
        decision = _decide(_edge_only(edge.url + suffix, "closed"))
        assert decision.verdict == "deny"
        assert edge.requests[0]["path"].endswith("/v1/decide")

    def test_uppercase_scheme_is_accepted(self, edge):
        decision = _decide(_edge_only(f"HTTP://127.0.0.1:{edge.port}", "closed"))
        assert decision.verdict == "deny"

    def test_surrounding_whitespace_is_trimmed(self, edge):
        client = _edge_only(f"  {edge.url}/\n", "closed")
        assert client.edge_url == edge.url
        assert _decide(client).verdict == "deny"

    def test_whitespace_only_env_var_disables_edge(self, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_EDGE_URL", " \n ")
        client = trustmodel.TrustModelClient(api_key=SYNTHETIC_KEY)
        assert client.edge_url is None

    def test_whitespace_only_edge_url_without_api_key_is_rejected_at_construction(self):
        with pytest.raises(ValidationError):
            trustmodel.TrustModelClient(edge_url="   ", api_key=None)

    @BOTH_MODES
    def test_args_json_rejects_raise_validation_error(self, edge, aurora, fail_mode):
        client = _edge_and_aurora(edge.url, aurora.url, fail_mode)
        with pytest.raises(ValidationError):
            _decide(client, args={"amount": float("nan")})
        assert edge.requests == []
        assert aurora.requests == []

    @BOTH_MODES
    @pytest.mark.parametrize(
        "args",
        [
            {"when": datetime.datetime(2026, 1, 1)},
            {"ids": {1, 2}},
            {"amount": float("inf")},
            {"amount": float("-inf")},
        ],
        ids=["datetime", "set", "inf", "-inf"],
    )
    def test_args_json_cannot_encode_raise_validation_error(self, edge, aurora, fail_mode, args):
        """3.9.0 raised TypeError for these (or sent Infinity on requests < 2.27)."""
        with pytest.raises(ValidationError):
            _decide(_edge_and_aurora(edge.url, aurora.url, fail_mode), args=args)
        assert edge.requests == []
        assert aurora.requests == []

    def test_invalid_auth_header_raises_and_never_falls_back(self, edge, aurora):
        class NewlineToken:
            base_url = edge.url  # an Edge-issued token, so it is sent to Edge

            def authorization_header(self) -> str:
                return "Bearer synthetic\r\nX-Injected: 1"

        client = trustmodel.TrustModelClient(
            api_key=None, edge_url=edge.url, base_url=aurora.url, fail_mode="open"
        )
        client._auth = NewlineToken()

        with pytest.raises(ValidationError):
            _decide(client)
        assert edge.requests == []
        assert aurora.requests == []

    @BOTH_MODES
    def test_invalid_aurora_base_url_raises_validation_error(self, fail_mode):
        client = _aurora_only("aurora.synthetic.test", fail_mode)
        with pytest.raises(ValidationError):
            _decide(client)


class TestValidateEdgeUrlUnit:
    @pytest.mark.parametrize(
        "url",
        [
            "http://edge:8080",
            "https://edge.example.com",
            "http://10.0.0.5:8787/prefix",
            "http://[::1]:8080",
            "HTTPS://EDGE:443",
        ],
    )
    def test_accepts(self, url):
        validate_edge_url(url)

    @pytest.mark.parametrize(
        "url",
        [
            None,
            8080,
            "",
            "synthetic-host:8080",
            "http://synthetic-host:8080 ",
            "\thttp://synthetic-host:8080",
            "http://[::1",
            "http://user:pw@synthetic-host",
            "http://synthetic-host/#",
            "file:///etc/passwd",
            "javascript:alert(1)",
        ],
    )
    def test_rejects(self, url):
        with pytest.raises(ValidationError) as exc_info:
            validate_edge_url(url)
        if isinstance(url, str) and url:
            assert url.strip() not in str(exc_info.value)


# ── 6. Edge + Aurora: fallback unchanged; refused never fails open ────


class TestEdgeWithAuroraFallback:
    @pytest.mark.parametrize("status", [401, 403, 500, 503])
    def test_edge_http_error_falls_back_to_aurora_decision(self, edge, aurora, status):
        edge.reply(status, {"detail": "synthetic"})
        decision = _decide(_edge_and_aurora(edge.url, aurora.url, "open"))

        assert decision.source == "aurora"
        assert decision.verdict == "deny"
        assert len(aurora.requests) == 1

    def test_edge_malformed_falls_back_to_aurora_decision(self, edge, aurora):
        edge.reply(200, {})
        decision = _decide(_edge_and_aurora(edge.url, aurora.url, "open"))
        assert decision.source == "aurora"

    @pytest.mark.parametrize("fault", NON_OUTAGE_FAULTS[:1] + OUTAGE_FAULTS[:1])
    def test_edge_connect_failure_falls_back_to_aurora(self, aurora, fault):
        """Any Edge failure falls back when Aurora is configured. The fault only
        hits the Edge host; Aurora is reached normally."""
        real = __import__("urllib3.util.connection", fromlist=["x"]).create_connection

        def selective(address, *args, **kwargs):
            if address[0] == "edge.synthetic.test":
                raise fault
            return real(address, *args, **kwargs)

        client = _edge_and_aurora("http://edge.synthetic.test:8080", aurora.url, "open")
        with patch("urllib3.util.connection.create_connection", side_effect=selective):
            decision = _decide(client)
        assert decision.source == "aurora"

    @BOTH_MODES
    def test_edge_refused_and_aurora_unavailable_raises_refused(self, edge, aurora, fail_mode):
        """New rule: an Edge that answered is authoritative even when Aurora is
        down too. Under 3.9.0 this returned a fail_open allow."""
        edge.reply(403, {"verdict": "deny"})
        aurora.reply(503, {"detail": "synthetic"})

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_and_aurora(edge.url, aurora.url, fail_mode))

        assert exc_info.value.status_code == 403
        assert "Aurora was unreachable" in str(exc_info.value)

    def test_edge_outage_and_aurora_unavailable_still_fails_open(self, closed_port, aurora):
        """TRUS-2159 unchanged: both transports unavailable → fail_mode applies."""
        aurora.reply(503, {"detail": "synthetic"})
        decision = _decide(_edge_and_aurora(f"http://127.0.0.1:{closed_port}", aurora.url, "open"))

        assert decision.verdict == "allow"
        assert decision.rule_id == "fail_open"
        assert decision.source == "aurora"
        assert "Edge and Aurora unreachable" in decision.reason

    def test_edge_outage_and_aurora_unavailable_closed_raises(self, closed_port, aurora):
        aurora.reply(503, {"detail": "synthetic"})
        with pytest.raises(EdgeUnreachableError):
            _decide(_edge_and_aurora(f"http://127.0.0.1:{closed_port}", aurora.url, "closed"))

    def test_edge_nxdomain_and_aurora_unavailable_never_allows(self, aurora):
        aurora.reply(503, {"detail": "synthetic"})
        real = __import__("urllib3.util.connection", fromlist=["x"]).create_connection

        def selective(address, *args, **kwargs):
            if address[0] == "edge.synthetic.test":
                raise socket.gaierror(socket.EAI_NONAME, "not known")
            return real(address, *args, **kwargs)

        client = _edge_and_aurora("http://edge.synthetic.test:8080", aurora.url, "open")
        with patch("urllib3.util.connection.create_connection", side_effect=selective):
            with pytest.raises(EdgeUnreachableError):
                _decide(client)

    def test_edge_outage_then_aurora_429_propagates(self, closed_port, aurora):
        aurora.reply(429, {"detail": "slow down"})
        with pytest.raises(TransportError) as exc_info:
            _decide(_edge_and_aurora(f"http://127.0.0.1:{closed_port}", aurora.url, "open"))
        assert exc_info.value.status_code == 429


# ── 7. Aurora only (Direct HTTP): TRUS-2159 rule now holds for real ───


class TestAuroraOnly:
    @BOTH_MODES
    def test_429_after_retries_never_allows(self, aurora, fail_mode):
        """3.9.0 returned a fail_open allow here: the adapter consumed the 429."""
        aurora.reply(429, {"detail": "slow down"})

        with pytest.raises(TransportError) as exc_info:
            _decide(_aurora_only(aurora.url, fail_mode, max_retries=1))

        assert exc_info.value.status_code == 429
        assert exc_info.value.is_availability_failure is False
        assert len(aurora.requests) == 2

    @pytest.mark.parametrize("status", [401, 403, 404, 422])
    def test_caller_errors_never_allow(self, aurora, status):
        aurora.reply(status, {"detail": "synthetic"})
        with pytest.raises(TransportError) as exc_info:
            _decide(_aurora_only(aurora.url, "open"))
        assert exc_info.value.status_code == status

    @pytest.mark.parametrize("status", [500, 502, 503, 504])
    def test_5xx_after_retries_still_fails_open(self, aurora, status):
        """TRUS-2159 unchanged, and the status is now recovered."""
        aurora.reply(status, {"detail": "synthetic"})
        decision = _decide(_aurora_only(aurora.url, "open", max_retries=1))

        assert decision.verdict == "allow"
        assert decision.rule_id == "fail_open"
        assert decision.source == "aurora"
        assert f"HTTP {status}" in decision.reason

    def test_5xx_closed_raises_unreachable(self, aurora):
        aurora.reply(503, {"detail": "synthetic"})
        with pytest.raises(EdgeUnreachableError):
            _decide(_aurora_only(aurora.url, "closed"))

    def test_connection_refused_still_fails_open(self, closed_port):
        decision = _decide(_aurora_only(f"http://127.0.0.1:{closed_port}", "open"))
        assert decision.rule_id == "fail_open"
        assert decision.source == "aurora"

    def test_non_json_2xx_still_fails_open(self, aurora):
        aurora.reply(200, raw=b"<html>synthetic</html>", ctype="text/html")
        assert _decide(_aurora_only(aurora.url, "open")).rule_id == "fail_open"

    @BOTH_MODES
    @pytest.mark.parametrize(
        "raw",
        [b'[["decision", "deny"]]', b"null", b"5", b"true", b'"allow"', b"[1, 2]"],
        ids=["list-of-pairs", "null", "number", "bool", "string", "list"],
    )
    def test_json_that_is_not_an_object_raises_never_allows(self, aurora, fail_mode, raw):
        """Valid JSON that is not an object is an answer without a decision, not
        an outage: it propagates in both modes. 3.9.0 turned a list of pairs into
        a Decision via dict() and raised TypeError for the rest."""
        aurora.reply(200, raw=raw)
        with pytest.raises(TransportError) as exc_info:
            _decide(_aurora_only(aurora.url, fail_mode))
        assert exc_info.value.malformed is True
        assert exc_info.value.unparseable is False
        assert exc_info.value.is_availability_failure is False

    def test_valid_decision_is_returned(self, aurora):
        aurora.reply(200, _aurora_body(decision="redact"))
        decision = _decide(_aurora_only(aurora.url, "closed"))
        assert decision.verdict == "redact"
        assert decision.source == "aurora"


# ── 8. No server text, URL or host in messages and logs ───────────────


def _all_log_text(records: List[logging.LogRecord]) -> str:
    return "\n".join(f"{r.getMessage()} {r.__dict__}" for r in records)


class TestNoServerTextInMessagesOrLogs:
    def test_edge_error_body_kept_on_attribute_only(self, edge, caplog):
        edge.reply(403, {"verdict": "deny", "detail": MARKER})
        caplog.set_level(logging.DEBUG, logger="trustmodel")

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, "open"))

        assert MARKER not in str(exc_info.value)
        assert MARKER not in str(exc_info.value.last_error)
        assert MARKER in exc_info.value.last_error.response_text
        assert MARKER not in _all_log_text(caplog.records)

    def test_non_json_body_kept_on_attribute_only(self, edge, caplog):
        edge.reply(200, raw=f"<html>{MARKER}</html>".encode(), ctype="text/html")
        caplog.set_level(logging.DEBUG, logger="trustmodel")

        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, "closed"))

        assert MARKER not in str(exc_info.value)
        assert MARKER in exc_info.value.last_error.response_text
        assert MARKER not in _all_log_text(caplog.records)

    def test_aurora_error_body_kept_on_attribute_only(self, aurora):
        aurora.reply(401, {"detail": MARKER})
        with pytest.raises(TransportError) as exc_info:
            _decide(_aurora_only(aurora.url, "open"))
        assert MARKER not in str(exc_info.value)
        assert MARKER in exc_info.value.response_text

    def test_response_text_is_bounded_for_a_non_retried_status(self, edge):
        edge.reply(403, raw=("é" * 50_000).encode(), ctype="text/plain")
        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, "closed"))
        assert len(exc_info.value.last_error.response_text) <= 200

    @BOTH_MODES
    def test_host_name_not_in_unreachable_message(self, fail_mode, caplog):
        caplog.set_level(logging.DEBUG, logger="trustmodel")
        client = _edge_only("http://secret-host.synthetic.test:8080", fail_mode)
        with _connect_fault(socket.gaierror(socket.EAI_NONAME, "not known")):
            with pytest.raises(EdgeUnreachableError) as exc_info:
                _decide(client)
        assert "secret-host" not in str(exc_info.value)
        assert "EAI_NONAME" in str(exc_info.value)
        assert "secret-host" not in _all_log_text(caplog.records)

    def test_host_name_not_in_fail_open_reason(self):
        client = _edge_only("http://secret-host.synthetic.test:8080", "open")
        with _connect_fault(socket.gaierror(socket.EAI_AGAIN, "try again")):
            decision = _decide(client)
        assert decision.rule_id == "fail_open"
        assert "secret-host" not in decision.reason
        assert "EAI_AGAIN" in decision.reason

    def test_edge_failed_log_records_the_classification(self, edge, caplog):
        edge.reply(401, {"detail": "synthetic"})
        caplog.set_level(logging.INFO, logger="trustmodel")
        with pytest.raises(EdgeRefusedError):
            _decide(_edge_only(edge.url, "open"))

        records = [
            r for r in caplog.records if r.getMessage() == "trustmodel.guardrails.edge_failed"
        ]
        assert len(records) == 1
        assert records[0].__dict__["edge_answered"] is True
        assert records[0].__dict__["network_outage"] is False
        assert records[0].__dict__["status_code"] == 401


# ── 9. Concurrency: no shared state across calls ──────────────────────


class TestConcurrency:
    def test_parallel_decides_are_classified_independently(self, edge, closed_port):
        refusing = _edge_only(edge.reply(403, {"verdict": "deny"}).url, "open")
        down = _edge_only(f"http://127.0.0.1:{closed_port}", "open")

        def call(i: int) -> str:
            try:
                decision = _decide(refusing if i % 2 else down)
                return decision.rule_id
            except EdgeRefusedError:
                return "refused"

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(call, range(32)))

        assert results.count("refused") == 16
        assert results.count("fail_open") == 16


# ── 10. Classifier truth table (constructed exception chains) ─────────


def _chain(*excs: BaseException) -> BaseException:
    """Link excs outermost-first via __context__, as urllib3 1.26 does."""
    for outer, inner in zip(excs, excs[1:]):
        outer.__context__ = inner
    return excs[0]


class TestOutageClassifierUnit:
    def test_refused_via_context_is_outage(self):
        exc = _chain(
            requests.exceptions.ConnectionError("x"),
            urllib3_exc.NewConnectionError(None, "x"),
            ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
        )
        assert _is_network_outage(exc) is True

    def test_new_connection_error_alone_is_not_a_timeout(self):
        """urllib3: NewConnectionError subclasses ConnectTimeoutError."""
        assert issubclass(urllib3_exc.NewConnectionError, urllib3_exc.ConnectTimeoutError)
        exc = requests.exceptions.ConnectionError(urllib3_exc.NewConnectionError(None, "x"))
        assert _is_network_outage(exc) is False

    def test_name_resolution_error_is_not_a_timeout(self):
        if not hasattr(urllib3_exc, "NameResolutionError"):
            pytest.skip("urllib3 < 2")
        inner = socket.gaierror(socket.EAI_NONAME, "not known")
        nre = urllib3_exc.NameResolutionError("edge", None, inner)
        nre.__cause__ = inner
        assert _is_network_outage(requests.exceptions.ConnectionError(nre)) is False

    def test_pure_connect_timeout_is_outage(self):
        exc = requests.exceptions.ConnectionError(urllib3_exc.ConnectTimeoutError(None, "x"))
        assert _is_network_outage(exc) is True

    def test_eai_again_is_outage_and_eai_noname_is_not(self):
        assert _is_network_outage(socket.gaierror(socket.EAI_AGAIN, "x")) is True
        assert _is_network_outage(socket.gaierror(socket.EAI_NONAME, "x")) is False

    def test_nxdomain_wins_over_a_stale_refused_in_the_chain(self):
        exc = _chain(
            socket.gaierror(socket.EAI_NONAME, "x"),
            ConnectionRefusedError(errno.ECONNREFUSED, "x"),
        )
        assert _is_network_outage(exc) is False

    def test_tls_anywhere_in_the_chain_is_never_outage(self):
        exc = _chain(
            requests.exceptions.ConnectionError("x"),
            ssl.SSLCertVerificationError(1, "verify failed"),
            ConnectionResetError(errno.ECONNRESET, "x"),
        )
        assert _is_network_outage(exc) is False

    @pytest.mark.parametrize(
        "code",
        [
            "ECONNREFUSED",
            "ECONNRESET",
            "ECONNABORTED",
            "ETIMEDOUT",
            "EPIPE",
            "EHOSTUNREACH",
            "ENETUNREACH",
        ],
    )
    def test_outage_errnos(self, code):
        assert _is_network_outage(OSError(getattr(errno, code), "x")) is True

    @pytest.mark.parametrize("code", ["EACCES", "EADDRNOTAVAIL", "ENOENT", "EINVAL"])
    def test_other_errnos_are_not_outage(self, code):
        assert _is_network_outage(OSError(getattr(errno, code), "x")) is False

    def test_unrecognized_error_is_not_outage(self):
        assert _is_network_outage(requests.exceptions.ChunkedEncodingError("x")) is False

    def test_cyclic_chain_terminates(self):
        a = ValueError("a")
        b = ValueError("b")
        a.__context__ = b
        b.__context__ = a
        assert _is_network_outage(a) is False
        assert len(_causes(a)) == 2

    def test_very_deep_chain_is_bounded(self):
        excs = [ValueError(str(i)) for i in range(500)]
        exc = _chain(*excs)
        assert len(_causes(exc)) == _MAX_CAUSES
        excs[-1].__context__ = None

    def test_status_recovered_from_retry_error(self):
        err = requests.exceptions.RetryError(
            urllib3_exc.MaxRetryError(
                None, "/v1/decide", urllib3_exc.ResponseError("too many 503 error responses")
            )
        )
        assert _status_from_retry_error(err) == 503

    def test_unparseable_retry_error_status_is_none(self):
        err = requests.exceptions.RetryError(
            urllib3_exc.MaxRetryError(None, "/x", urllib3_exc.ResponseError("something else"))
        )
        assert _status_from_retry_error(err) is None


class TestTransportErrorFlags:
    def test_status_means_answered_and_never_outage(self):
        err = TransportError("x", status_code=503, outage=True)
        assert err.answered is True
        assert err.outage is False

    def test_no_status_defaults_to_not_answered(self):
        assert TransportError("x").answered is False

    def test_answered_with_unknown_status_is_not_availability(self):
        """A status the retry adapter consumed and could not be recovered."""
        assert TransportError("x", answered=True).is_availability_failure is False

    def test_unparseable_2xx_is_availability(self):
        err = TransportError("x", status_code=200, unparseable=True)
        assert err.malformed is True
        assert err.is_availability_failure is True

    def test_json_non_object_2xx_is_not_availability(self):
        err = TransportError("x", status_code=200, malformed=True)
        assert err.is_availability_failure is False

    def test_no_answer_needs_outage_evidence(self):
        assert TransportError("x", outage=True).is_availability_failure is True
        assert TransportError("x").is_availability_failure is False


# ── 11. Review round 1 (6 Nov 2026) regressions ───────────────────────


class TestAnsweredThenConnectionDropped:
    """An Edge that sent a status line answered, even if the connection reset
    while the body was being read. Before the fix the body was read inside
    session.post, the reset surfaced as ChunkedEncodingError(ConnectionResetError)
    and was classified as an outage: an Edge 403 became a fail_open allow."""

    @BOTH_MODES
    @pytest.mark.parametrize("status", [401, 403, 404, 422])
    def test_error_status_then_reset_is_refused(self, edge, fail_mode, status):
        edge.status_then_reset(status)
        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, fail_mode))
        assert exc_info.value.status_code == status

    @BOTH_MODES
    def test_ok_status_then_reset_is_a_malformed_reply(self, edge, fail_mode):
        edge.status_then_reset(200)
        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, fail_mode))
        assert exc_info.value.status_code is None
        assert exc_info.value.last_error.unparseable is True

    def test_error_status_then_reset_falls_back_to_aurora(self, edge, aurora):
        edge.status_then_reset(403)
        decision = _decide(_edge_and_aurora(edge.url, aurora.url, "open"))
        assert decision.source == "aurora"

    def test_aurora_ok_status_then_reset_applies_fail_mode(self, aurora):
        """TRUS-2159 unchanged: an Aurora 2xx whose body could not be read is
        'no decision obtained'."""
        aurora.status_then_reset(200)
        decision = _decide(_aurora_only(aurora.url, "open"))
        assert decision.rule_id == "fail_open"
        assert decision.source == "aurora"

    def test_aurora_error_status_then_reset_propagates(self, aurora):
        aurora.status_then_reset(403)
        with pytest.raises(TransportError) as exc_info:
            _decide(_aurora_only(aurora.url, "open"))
        assert exc_info.value.status_code == 403

    def test_aurora_body_cut_off_applies_fail_mode(self, aurora):
        aurora.truncate_body()
        assert _decide(_aurora_only(aurora.url, "open")).rule_id == "fail_open"


class TestEdgeRedirectsAreAnswers:
    @BOTH_MODES
    @pytest.mark.parametrize("status", [301, 302, 307, 308])
    def test_redirect_is_refused_and_not_followed(self, edge, aurora, fail_mode, status):
        """aurora stands in for 'wherever Edge pointed': it must get nothing."""
        edge.redirect(status, aurora.url + "/v1/decide")
        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, fail_mode))
        assert exc_info.value.status_code == status
        assert aurora.requests == []

    def test_unusable_location_falls_back_to_aurora(self, edge, aurora):
        """Before: requests followed the redirect, failed to build the new
        request, and the SDK reported a configuration error instead of
        falling back."""
        edge.redirect(307, "ftp://synthetic.test/x")
        decision = _decide(_edge_and_aurora(edge.url, aurora.url, "open"))
        assert decision.source == "aurora"


class TestUnknownRetriedStatus:
    def test_unrecoverable_status_is_an_http_error_not_malformed(self, edge, monkeypatch):
        from trustmodel.endpoints import _runtime_transport

        monkeypatch.setattr(_runtime_transport, "_status_from_retry_error", lambda exc: None)
        edge.reply(503, {"detail": "synthetic"})
        with pytest.raises(EdgeRefusedError) as exc_info:
            _decide(_edge_only(edge.url, "open"))
        assert exc_info.value.status_code is None
        assert "an HTTP error" in str(exc_info.value)
        assert "malformed" not in str(exc_info.value)


class _Token:
    """A minimal auth provider. ``base_url`` is where it would mint tokens;
    the SDK sends its bearer to Edge only when that origin is Edge's."""

    def __init__(self, value: str, base_url: Optional[str] = None) -> None:
        self.value = value
        self.base_url = base_url

    def authorization_header(self) -> str:
        return self.value


class TestHeaderValuesAndTracebacks:
    @pytest.mark.parametrize(
        "value",
        ["Bearer synthetic-tok\n", "Bearer synthetic-tok\rX: 1", "Bearer synthetic-tok-\u2713"],
        ids=["trailing-newline", "carriage-return", "non-latin-1"],
    )
    def test_invalid_header_value_is_rejected_without_leaking(self, edge, aurora, value):
        client = trustmodel.TrustModelClient(
            api_key=None, edge_url=edge.url, base_url=aurora.url, fail_mode="open"
        )
        client._auth = _Token(value, base_url=edge.url)

        with pytest.raises(ValidationError) as exc_info:
            _decide(client)

        err = exc_info.value
        rendered = "".join(traceback.format_exception(type(err), err, err.__traceback__))
        assert "synthetic-tok" not in rendered
        assert err.__cause__ is None
        assert err.__suppress_context__ is True
        assert edge.requests == []
        assert aurora.requests == []

    def test_unbuildable_aurora_url_has_no_chained_cause(self):
        client = _aurora_only("synthetic-user:synthetic-pass@aurora", "open")
        with pytest.raises(ValidationError) as exc_info:
            _decide(client)
        err = exc_info.value
        rendered = "".join(traceback.format_exception(type(err), err, err.__traceback__))
        assert "synthetic-pass" not in rendered
        assert err.__cause__ is None


class TestErrorBodyIsStreamedNotBuffered:
    def test_error_excerpt_never_decodes_the_whole_body(self, edge):
        edge.reply(403, raw=b"x" * 200_000, ctype="text/plain")
        boom = PropertyMock(side_effect=AssertionError("whole body read"))
        with patch.object(requests.Response, "text", boom), patch.object(
            requests.Response, "content", boom
        ):
            with pytest.raises(EdgeRefusedError) as exc_info:
                _decide(_edge_only(edge.url, "closed"))
        assert exc_info.value.last_error.response_text == "x" * 200

    def test_tls_failure_message_has_no_posix_name_for_an_openssl_code(self, edge):
        with pytest.raises(EdgeUnreachableError) as exc_info:
            _decide(_edge_only(f"https://127.0.0.1:{edge.port}", "open"))
        assert "EPERM" not in str(exc_info.value)
        assert "SSLError" in str(exc_info.value)


# ── 12. Aurora: fail_mode needs outage evidence too ───────────────────


def _aurora_host_fault(fault: BaseException):
    """Fail connections to aurora.synthetic.test only."""
    real = __import__("urllib3.util.connection", fromlist=["x"]).create_connection

    def selective(address, *args, **kwargs):
        if address[0] == "aurora.synthetic.test":
            raise fault
        return real(address, *args, **kwargs)

    return patch("urllib3.util.connection.create_connection", side_effect=selective)


AURORA_HOST = "https://aurora.synthetic.test"


class TestAuroraFailModeNeedsOutageEvidence:
    """Python half of the Aurora question (folded into TRUS-2170): an Aurora
    failure with no answer fails open only on an outage. 3.9.0 allowed every
    call on a mistyped base_url host or a TLS failure."""

    @BOTH_MODES
    @pytest.mark.parametrize("fault", NON_OUTAGE_FAULTS)
    def test_no_outage_evidence_never_allows(self, fail_mode, fault):
        with _aurora_host_fault(fault):
            with pytest.raises(EdgeUnreachableError) as exc_info:
                _decide(_aurora_only(AURORA_HOST, fail_mode))
        assert "Aurora unreachable" in str(exc_info.value)
        if fail_mode == "open":
            assert "without evidence of a network outage" in str(exc_info.value)

    @BOTH_MODES
    def test_tls_verification_failure_never_allows(self, aurora, fail_mode):
        failure = ssl.SSLCertVerificationError(1, "certificate verify failed")
        with patch.object(ssl.SSLContext, "wrap_socket", side_effect=failure):
            with pytest.raises(EdgeUnreachableError):
                _decide(_aurora_only(f"https://127.0.0.1:{aurora.port}", fail_mode))

    @BOTH_MODES
    def test_real_tls_mismatch_never_allows(self, aurora, fail_mode):
        with pytest.raises(EdgeUnreachableError):
            _decide(_aurora_only(f"https://127.0.0.1:{aurora.port}", fail_mode))

    @pytest.mark.parametrize("fault", OUTAGE_FAULTS)
    def test_outage_still_fails_open(self, fault):
        with _aurora_host_fault(fault):
            decision = _decide(_aurora_only(AURORA_HOST, "open"))
        assert decision.rule_id == "fail_open"
        assert decision.source == "aurora"

    @pytest.mark.parametrize("fault", OUTAGE_FAULTS)
    def test_outage_closed_raises(self, fault):
        with _aurora_host_fault(fault):
            with pytest.raises(EdgeUnreachableError):
                _decide(_aurora_only(AURORA_HOST, "closed"))

    def test_read_timeout_still_fails_open(self, aurora, monkeypatch):
        aurora.delay(1.0).reply(200, _aurora_body())
        client = _aurora_only(aurora.url, "open")
        client._timeout = 0.2
        assert _decide(client).rule_id == "fail_open"

    def test_edge_outage_and_aurora_nxdomain_never_allows(self, closed_port):
        client = _edge_and_aurora(f"http://127.0.0.1:{closed_port}", AURORA_HOST, "open")
        with _aurora_host_fault(socket.gaierror(socket.EAI_NONAME, "not known")):
            with pytest.raises(EdgeUnreachableError) as exc_info:
                _decide(client)
        assert "Edge and Aurora unreachable" in str(exc_info.value)

    def test_aurora_failure_log_records_the_classification(self, caplog):
        caplog.set_level(logging.INFO, logger="trustmodel")
        with _aurora_host_fault(socket.gaierror(socket.EAI_NONAME, "not known")):
            with pytest.raises(EdgeUnreachableError):
                _decide(_aurora_only(AURORA_HOST, "open"))
        records = [
            r for r in caplog.records if r.getMessage() == "trustmodel.guardrails.aurora_failed"
        ]
        assert len(records) == 1
        assert records[0].__dict__["network_outage"] is False


# ── 13. Argus review (PR #66): the org API key never reaches Edge ─────


class TestEdgeNeverReceivesTheApiKey:
    """In API-key mode the client's session carries ``Authorization: Bearer
    <api_key>``. Before this fix requests merged it into the Edge call, so the
    org's Aurora credential went to whatever edge_url pointed at."""

    def test_api_key_is_not_sent_to_edge(self, edge):
        edge.reply(200, _edge_body(verdict="deny"))
        client = trustmodel.TrustModelClient(
            api_key=SYNTHETIC_KEY, edge_url=edge.url, fail_mode="closed"
        )
        assert _decide(client).source == "edge"
        sent = {k.lower(): val for k, val in edge.requests[0]["headers"].items()}
        assert "authorization" not in sent
        assert SYNTHETIC_KEY not in repr(edge.requests[0]["headers"])

    def test_api_key_still_reaches_aurora_on_fallback(self, edge, aurora):
        edge.reply(503, {"detail": "synthetic"})
        client = _edge_and_aurora(edge.url, aurora.url, "closed")
        assert _decide(client).source == "aurora"
        edge_sent = {k.lower() for k in edge.requests[0]["headers"]}
        aurora_sent = {k.lower(): val for k, val in aurora.requests[0]["headers"].items()}
        assert "authorization" not in edge_sent
        assert aurora_sent["authorization"] == f"Bearer {SYNTHETIC_KEY}"

    def test_oauth_bearer_is_still_sent_to_edge(self, edge):
        edge.reply(200, _edge_body(verdict="allow"))
        client = trustmodel.TrustModelClient(api_key=None, edge_url=edge.url, fail_mode="closed")
        client._auth = _Token("Bearer synthetic-edge-jwt", base_url=edge.url)
        _decide(client)
        sent = {k.lower(): val for k, val in edge.requests[0]["headers"].items()}
        assert sent["authorization"] == "Bearer synthetic-edge-jwt"

    def test_edge_only_sends_no_authorization(self, edge):
        edge.reply(200, _edge_body(verdict="allow"))
        _decide(_edge_only(edge.url, "closed"))
        assert "authorization" not in {k.lower() for k in edge.requests[0]["headers"]}


# ── 14. Argus review 2 (PR #66): an OAuth bearer goes only to its issuer ──

TOKEN_REPLY = {
    "access_token": "AURORA-MINTED-synthetic",
    "token_type": "Bearer",
    "expires_in": 3600,
}
EDGE_TOKEN_REPLY = {
    "access_token": "EDGE-MINTED-synthetic",
    "token_type": "Bearer",
    "expires_in": 3600,
}


def _oauth(base_url: str):
    from trustmodel.oauth import OAuthClientCredentials, Scopes

    return OAuthClientCredentials(
        client_id="synthetic-id",
        client_secret="synthetic-secret",
        base_url=base_url,
        scopes=[Scopes.GOVERN_ENFORCE],
    )


def _auth_header(request: Dict[str, Any]) -> Optional[str]:
    return {k.lower(): v for k, v in request["headers"].items()}.get("authorization")


class TestOAuthBearerGoesOnlyToItsIssuer:
    def test_aurora_issued_token_is_not_sent_to_edge(self, edge, aurora):
        aurora.route("/oauth/token", 200, TOKEN_REPLY)
        edge.reply(200, _edge_body(verdict="deny"))
        client = trustmodel.TrustModelClient(
            auth=_oauth(aurora.url), edge_url=edge.url, fail_mode="closed"
        )
        assert _decide(client).source == "edge"
        assert _auth_header(edge.requests[0]) is None
        assert "AURORA-MINTED" not in repr(edge.requests[0]["headers"])

    def test_aurora_issued_token_still_reaches_aurora_on_fallback(self, edge, aurora):
        """A real Edge answers 401 without its own JWT; Aurora then decides
        with the Aurora-issued token."""
        aurora.route("/oauth/token", 200, TOKEN_REPLY).route(
            "/guardrails/check", 200, _aurora_body(decision="redact")
        )
        edge.reply(401, {"detail": "missing or malformed Authorization header"})
        client = trustmodel.TrustModelClient(
            auth=_oauth(aurora.url), edge_url=edge.url, fail_mode="closed"
        )
        decision = _decide(client)
        assert decision.source == "aurora"
        assert decision.verdict == "redact"
        assert _auth_header(edge.requests[0]) is None
        check = [r for r in aurora.requests if r["path"].endswith("/guardrails/check")][0]
        assert _auth_header(check) == "Bearer AURORA-MINTED-synthetic"

    def test_edge_issued_token_is_sent_to_edge(self, edge):
        """TRUS-1270: the token minted by Edge's own /mcp/oauth/token."""
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).route(
            "/v1/decide", 200, _edge_body(verdict="allow")
        )
        client = trustmodel.TrustModelClient(
            auth=_oauth(edge.url), edge_url=edge.url, fail_mode="closed"
        )
        assert _decide(client).source == "edge"
        decide = [r for r in edge.requests if r["path"].endswith("/v1/decide")][0]
        assert _auth_header(decide) == "Bearer EDGE-MINTED-synthetic"

    def test_edge_issued_token_with_a_path_prefix_is_sent(self, edge):
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).route(
            "/v1/decide", 200, _edge_body(verdict="allow")
        )
        client = trustmodel.TrustModelClient(
            auth=_oauth(edge.url), edge_url=edge.url + "/sidecar", fail_mode="closed"
        )
        _decide(client)
        decide = [r for r in edge.requests if r["path"].endswith("/v1/decide")][0]
        assert _auth_header(decide) == "Bearer EDGE-MINTED-synthetic"

    def test_provider_without_base_url_is_not_sent_to_edge(self, edge):
        edge.reply(200, _edge_body(verdict="allow"))
        client = _edge_only(edge.url, "closed")
        client._auth = _Token("Bearer synthetic-unknown-issuer")
        _decide(client)
        assert _auth_header(edge.requests[0]) is None


class TestSameOriginUnit:
    @pytest.mark.parametrize(
        "a,b",
        [
            ("http://edge:8080", "http://edge:8080/prefix"),
            ("https://Edge.Example", "https://edge.example:443"),
            ("http://edge", "http://edge:80/"),
            ("HTTP://edge:8080", "http://edge:8080"),
        ],
    )
    def test_same(self, a, b):
        from trustmodel.utils.validation import same_origin

        assert same_origin(a, b) is True

    @pytest.mark.parametrize(
        "a,b",
        [
            ("https://api.trustmodel.ai", "http://edge:8080"),
            ("http://edge:8080", "http://edge:8081"),
            ("http://edge:8080", "https://edge:8080"),
            ("http://edge", "http://edge.evil"),
            (None, "http://edge:8080"),
            ("ftp://edge", "ftp://edge"),
            ("http://edge:99999", "http://edge:99999"),
            ("edge:8080", "edge:8080"),
        ],
    )
    def test_not_same(self, a, b):
        from trustmodel.utils.validation import same_origin

        assert same_origin(a, b) is False


# ── 15. Argus review 3 (PR #66): Aurora's tenant header stays with Aurora ──

SYNTHETIC_ORG = "org-synthetic-0001"


def _org_header(request: Dict[str, Any]) -> Optional[str]:
    return {k.lower(): v for k, v in request["headers"].items()}.get("x-organization-id")


class TestEdgeNeverReceivesTheOrgHeader:
    """``organization_id`` is a session default for Aurora's tenant scoping
    (TRUS-1395). Before this fix requests merged it into the Edge call, so the
    tenant ID went to whatever edge_url pointed at. Edge takes its tenant from
    its own enrollment config."""

    def test_org_header_is_not_sent_to_edge(self, edge):
        edge.reply(200, _edge_body(verdict="deny"))
        client = trustmodel.TrustModelClient(
            edge_url=edge.url, organization_id=SYNTHETIC_ORG, fail_mode="closed"
        )
        assert _decide(client).source == "edge"
        assert _org_header(edge.requests[0]) is None
        assert SYNTHETIC_ORG not in repr(edge.requests[0]["headers"])

    def test_org_header_is_not_sent_with_an_edge_issued_token(self, edge):
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).route(
            "/v1/decide", 200, _edge_body(verdict="allow")
        )
        client = trustmodel.TrustModelClient(
            auth=_oauth(edge.url),
            edge_url=edge.url,
            organization_id=SYNTHETIC_ORG,
            fail_mode="closed",
        )
        _decide(client)
        decide = [r for r in edge.requests if r["path"].endswith("/v1/decide")][0]
        assert _org_header(decide) is None
        assert _auth_header(decide) == "Bearer EDGE-MINTED-synthetic"

    def test_org_header_still_reaches_aurora_on_fallback(self, edge, aurora):
        edge.reply(503, {"detail": "synthetic"})
        client = trustmodel.TrustModelClient(
            api_key=SYNTHETIC_KEY,
            edge_url=edge.url,
            base_url=aurora.url,
            organization_id=SYNTHETIC_ORG,
            fail_mode="closed",
            max_retries=0,
        )
        assert _decide(client).source == "aurora"
        assert _org_header(edge.requests[0]) is None
        assert _org_header(aurora.requests[0]) == SYNTHETIC_ORG

    def test_org_header_is_not_removed_from_the_session(self, edge):
        """Stripping is per Edge request; other endpoints still send it."""
        client = trustmodel.TrustModelClient(
            edge_url=edge.url, organization_id=SYNTHETIC_ORG, fail_mode="closed"
        )
        _decide(client)
        assert client._session.headers["X-Organization-ID"] == SYNTHETIC_ORG


# ── 16. Argus review 3 (PR #66): an Edge-issued token means Edge-only ──


def _edge_issued_client(edge_url: str, fail_mode: str, **kwargs: Any):
    """The README's Edge setup (TRUS-1270): the OAuth provider points at Edge
    and no base_url is given, so the client's base URL is Edge itself."""
    return trustmodel.TrustModelClient(
        auth=_oauth(edge_url), edge_url=edge_url, fail_mode=fail_mode, max_retries=0, **kwargs
    )


class TestEdgeIssuedTokenHasNoAuroraFallback:
    """Before this fix the client treated Edge's own origin as an Aurora, posted
    the fallback to Edge's ``/api/v1/guardrails/check`` (404 on a real Edge) and
    raised the internal ``TransportError`` instead of ``EdgeRefusedError``."""

    @pytest.mark.parametrize("mode", ["open", "closed"])
    @pytest.mark.parametrize("status", [401, 403, 404, 500])
    def test_edge_refusal_raises_edge_refused(self, edge, mode, status):
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).route(
            "/v1/decide", status, {"detail": "synthetic"}
        ).route("/guardrails/check", 404, {"detail": "Not Found"})
        with pytest.raises(EdgeRefusedError) as info:
            _decide(_edge_issued_client(edge.url, mode))
        assert info.value.status_code == status
        assert "no Aurora fallback is configured" in str(info.value)
        assert not [r for r in edge.requests if r["path"].endswith("/guardrails/check")]

    def test_edge_outage_open_fails_open(self, edge):
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).close_without_reply()
        _assert_fail_open_allow(_decide(_edge_issued_client(edge.url, "open")))
        assert not [r for r in edge.requests if r["path"].endswith("/guardrails/check")]

    def test_edge_outage_closed_raises_unreachable(self, edge):
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).close_without_reply()
        with pytest.raises(EdgeUnreachableError):
            _decide(_edge_issued_client(edge.url, "closed"))

    def test_agent_id_is_optional_as_for_any_edge_only_client(self, edge):
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).route(
            "/v1/decide", 200, _edge_body(verdict="allow")
        )
        assert _decide(_edge_issued_client(edge.url, "closed"), agent_id=None).source == "edge"

    def test_a_separate_aurora_base_url_still_falls_back(self, edge, aurora):
        """An explicit Aurora base_url at another origin is a real fallback.
        Aurora gets no bearer: the token is Edge's (section 17)."""
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).route(
            "/v1/decide", 401, {"detail": "synthetic"}
        )
        aurora.route("/guardrails/check", 200, _aurora_body(decision="deny"))
        client = _edge_issued_client(edge.url, "closed", base_url=aurora.url)
        assert _decide(client).source == "aurora"

    def test_api_key_with_base_url_at_edge_origin_has_no_fallback(self, edge):
        edge.reply(403, {"detail": "synthetic"})
        client = trustmodel.TrustModelClient(
            api_key=SYNTHETIC_KEY,
            edge_url=edge.url + "/sidecar",
            base_url=edge.url,
            fail_mode="open",
            max_retries=0,
        )
        with pytest.raises(EdgeRefusedError):
            _decide(client)
        assert len(edge.requests) == 1


# ── 17. Argus review 4 (PR #66): an Edge-issued token never goes to Aurora ──


class TestEdgeIssuedTokenNeverGoesToAurora:
    """The mirror of section 14. With ``auth=<Edge>`` and ``base_url=<Aurora>``
    the fallback sent the Edge-minted bearer to Aurora."""

    def test_edge_issued_token_is_not_sent_to_aurora(self, edge, aurora):
        edge.route("/oauth/token", 200, EDGE_TOKEN_REPLY).route(
            "/v1/decide", 401, {"detail": "synthetic"}
        )
        aurora.route("/guardrails/check", 200, _aurora_body(decision="deny"))
        client = _edge_issued_client(edge.url, "closed", base_url=aurora.url)
        assert _decide(client).source == "aurora"
        check = [r for r in aurora.requests if r["path"].endswith("/guardrails/check")][0]
        assert _auth_header(check) is None
        assert "EDGE-MINTED" not in repr(check["headers"])

    def test_aurora_issued_token_still_reaches_an_explicit_aurora_base_url(self, edge, aurora):
        aurora.route("/oauth/token", 200, TOKEN_REPLY).route(
            "/guardrails/check", 200, _aurora_body(decision="redact")
        )
        edge.reply(401, {"detail": "synthetic"})
        client = trustmodel.TrustModelClient(
            auth=_oauth(aurora.url),
            base_url=aurora.url + "/",
            edge_url=edge.url,
            fail_mode="closed",
            max_retries=0,
        )
        assert _decide(client).source == "aurora"
        check = [r for r in aurora.requests if r["path"].endswith("/guardrails/check")][0]
        assert _auth_header(check) == "Bearer AURORA-MINTED-synthetic"

    def test_aurora_only_oauth_still_sends_its_token(self, aurora):
        aurora.route("/oauth/token", 200, TOKEN_REPLY).route(
            "/guardrails/check", 200, _aurora_body(decision="allow")
        )
        client = trustmodel.TrustModelClient(
            auth=_oauth(aurora.url), edge_url="", fail_mode="closed", max_retries=0
        )
        assert _decide(client).source == "aurora"
        check = [r for r in aurora.requests if r["path"].endswith("/guardrails/check")][0]
        assert _auth_header(check) == "Bearer AURORA-MINTED-synthetic"


# ── 18. Argus review 4 (PR #66): an OAuth token-fetch failure is classified ──


def _token_fault(exc: BaseException):
    """Fail only connections to the synthetic token host, as the OS would."""
    real = __import__("urllib3.util.connection", fromlist=["x"]).create_connection

    def selective(address, *args, **kwargs):
        if address[0] == "token.synthetic.test":
            raise exc
        return real(address, *args, **kwargs)

    return patch("urllib3.util.connection.create_connection", side_effect=selective)


class TestOAuthTokenFetchFailureIsClassified:
    """The provider fetches its token before the decision request. A failure
    there raised ``TrustModelError`` straight out of ``decide()``, past the
    fallback and ``fail_mode``."""

    def test_edge_token_endpoint_down_open_fails_open(self, closed_port):
        url = f"http://127.0.0.1:{closed_port}"
        _assert_fail_open_allow(_decide(_edge_issued_client(url, "open")))

    def test_edge_token_endpoint_down_closed_raises_unreachable(self, closed_port):
        url = f"http://127.0.0.1:{closed_port}"
        with pytest.raises(EdgeUnreachableError) as info:
            _decide(_edge_issued_client(url, "closed"))
        assert "token request failed" in str(info.value)

    def test_edge_token_endpoint_down_falls_back_to_aurora(self, closed_port, aurora):
        aurora.route("/guardrails/check", 200, _aurora_body(decision="deny"))
        url = f"http://127.0.0.1:{closed_port}"
        client = _edge_issued_client(url, "closed", base_url=aurora.url)
        decision = _decide(client)
        assert (decision.source, decision.verdict) == ("aurora", "deny")

    @pytest.mark.parametrize("mode", ["open", "closed"])
    @pytest.mark.parametrize(
        "status,body",
        [
            (401, {"error": "invalid_client"}),
            (400, {"error": "invalid_scope"}),
            (500, {"error": "server_error"}),
            (200, {"not": "a token"}),
        ],
        ids=["401", "400", "500", "2xx-not-a-token"],
    )
    def test_edge_token_endpoint_answered_is_refused(self, edge, mode, status, body):
        edge.route("/oauth/token", status, body)
        with pytest.raises(EdgeRefusedError) as info:
            _decide(_edge_issued_client(edge.url, mode))
        assert "token request refused" in str(info.value)
        assert info.value.status_code is None
        assert not [r for r in edge.requests if r["path"].endswith("/v1/decide")]

    @pytest.mark.parametrize(
        "status,body",
        [(200, ["tok"]), (200, "tok"), (200, None), (401, ["x"]), (500, "x"), (400, 7)],
        ids=["2xx-list", "2xx-string", "2xx-null", "401-list", "500-string", "400-number"],
    )
    def test_edge_token_reply_not_an_object_is_refused(self, edge, status, body):
        """Argus review 5: a non-object JSON reply raised a raw TypeError or
        AttributeError from the provider, past this classification."""
        edge.route("/oauth/token", status, body)
        with pytest.raises(EdgeRefusedError) as info:
            _decide(_edge_issued_client(edge.url, "open"))
        assert "token request refused" in str(info.value)

    def test_edge_token_reply_not_an_object_falls_back_to_aurora(self, edge, aurora):
        edge.route("/oauth/token", 200, ["tok"])
        aurora.route("/guardrails/check", 200, _aurora_body(decision="deny"))
        client = _edge_issued_client(edge.url, "open", base_url=aurora.url)
        decision = _decide(client)
        assert (decision.source, decision.verdict) == ("aurora", "deny")

    @pytest.mark.parametrize("mode", ["open", "closed"])
    def test_aurora_token_reply_not_an_object_never_allows(self, aurora, mode):
        aurora.route("/oauth/token", 200, ["tok"])
        client = trustmodel.TrustModelClient(
            auth=_oauth(aurora.url), edge_url="", fail_mode=mode, max_retries=0
        )
        with pytest.raises(TrustModelError):
            _decide(client)
        assert not [r for r in aurora.requests if r["path"].endswith("/guardrails/check")]

    def test_edge_token_host_nxdomain_open_never_allows(self):
        url = "http://token.synthetic.test:8080"
        with _token_fault(socket.gaierror(socket.EAI_NONAME, "not known")):
            with pytest.raises(EdgeUnreachableError):
                _decide(_edge_issued_client(url, "open"))

    def test_edge_token_host_tls_failure_open_never_allows(self):
        url = "http://token.synthetic.test:8080"
        fault = ssl.SSLCertVerificationError(1, "certificate verify failed")
        with _token_fault(fault):
            with pytest.raises(EdgeUnreachableError):
                _decide(_edge_issued_client(url, "open"))

    def test_aurora_token_host_nxdomain_open_never_allows(self):
        client = trustmodel.TrustModelClient(
            auth=_oauth("http://token.synthetic.test:8080"),
            edge_url="",
            fail_mode="open",
            max_retries=0,
        )
        with _token_fault(socket.gaierror(socket.EAI_NONAME, "not known")):
            with pytest.raises(EdgeUnreachableError):
                _decide(client)

    def test_edge_token_host_eai_again_open_fails_open(self):
        url = "http://token.synthetic.test:8080"
        with _token_fault(socket.gaierror(socket.EAI_AGAIN, "temporary failure")):
            _assert_fail_open_allow(_decide(_edge_issued_client(url, "open")))

    def test_aurora_token_endpoint_down_open_fails_open(self, closed_port):
        client = trustmodel.TrustModelClient(
            auth=_oauth(f"http://127.0.0.1:{closed_port}"),
            edge_url="",
            fail_mode="open",
            max_retries=0,
        )
        decision = _decide(client)
        assert (decision.verdict, decision.rule_id) == ("allow", "fail_open")

    def test_aurora_token_endpoint_down_closed_raises_unreachable(self, closed_port):
        client = trustmodel.TrustModelClient(
            auth=_oauth(f"http://127.0.0.1:{closed_port}"),
            edge_url="",
            fail_mode="closed",
            max_retries=0,
        )
        with pytest.raises(EdgeUnreachableError):
            _decide(client)

    @pytest.mark.parametrize("mode", ["open", "closed"])
    def test_aurora_token_rejected_still_raises_authentication_error(self, aurora, mode):
        """A bad Aurora credential must never become an allow; the public
        AuthenticationError is unchanged."""
        aurora.route("/oauth/token", 401, {"error": "invalid_client"})
        client = trustmodel.TrustModelClient(
            auth=_oauth(aurora.url), edge_url="", fail_mode=mode, max_retries=0
        )
        with pytest.raises(trustmodel.AuthenticationError):
            _decide(client)
        assert not [r for r in aurora.requests if r["path"].endswith("/guardrails/check")]

    def test_token_request_flag_only_on_token_failures(self, edge):
        edge.reply(401, {"detail": "synthetic"})
        with pytest.raises(EdgeRefusedError) as info:
            _decide(_edge_only(edge.url, "closed"))
        assert "token request" not in str(info.value)
        assert info.value.last_error.token_request is False
