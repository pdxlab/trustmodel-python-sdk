"""Tests for AgentCert request signing and the ASGI gate (TRUS-1582).

Reuses the CAS-shaped test PKI from ``test_pki_verify``, rebuilt at the real
current time because the gate checks signatures and certificates against the
clock. ASGI apps are driven directly; no web framework or network is needed.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from typing import Any, Dict, List, Optional

import pytest

pytest.importorskip("cryptography.x509.verification")

import requests  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402

import trustmodel.pki._sf as _sf  # noqa: E402
from tests import test_pki_verify as fixtures  # noqa: E402
from trustmodel.pki import (  # noqa: E402
    AgentCertGate,
    AgentCertRequestsAuth,
    GatePolicy,
    NonceStore,
    SignatureError,
    sign_request,
    verify_request_signature,
)

AUTHORITY = "mcp.example.test"
URL = f"https://{AUTHORITY}/mcp?session=abc"
BODY = b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"delete_repo"}}'


@pytest.fixture
def pki(monkeypatch):
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    monkeypatch.setattr(fixtures, "NOW", now)
    return fixtures.PKI()


@pytest.fixture
def agent(pki):
    key = fixtures._key()
    return pki.leaf(key=key), key


def _ext(score: str = "76.00", level: str = "DV") -> Dict[int, bytes]:
    return {
        1: fixtures._utf8(score),
        2: fixtures._utf8(level),
        3: fixtures._utf8(
            f"https://api.trustmodel.ai/v1/agentcert/transparency/{fixtures.LOG_SERIAL}"
        ),
    }


def _sign(pki, leaf, key, *, url=URL, body=BODY, method="POST", **kwargs) -> Dict[str, str]:
    return sign_request(
        method=method,
        url=url,
        body=body,
        certificate_chain=[leaf, pki.issuing],
        private_key=key,
        **kwargs,
    )


def _verify_sig(
    headers: Dict[str, str], *, body=BODY, method="POST", path="/mcp", query="session=abc", **kw
):
    return verify_request_signature(
        method=method,
        authority=kw.pop("authority", AUTHORITY),
        path=path,
        query=query,
        headers={k.lower(): v for k, v in headers.items()},
        body=body,
        **kw,
    )


# --------------------------------------------------------------------------- #
# Request signatures
# --------------------------------------------------------------------------- #


def test_signature_round_trip(pki, agent):
    leaf, key = agent
    signed = _verify_sig(_sign(pki, leaf, key))
    assert signed.leaf == leaf
    assert signed.chain == [pki.issuing]
    assert signed.nonce


@pytest.mark.parametrize(
    "change",
    [
        {"body": BODY.replace(b"delete_repo", b"read_file")},
        {"method": "PUT"},
        {"path": "/other"},
        {"query": "session=xyz"},
        {"authority": "evil.example.test"},
    ],
)
def test_signature_binds_the_request(pki, agent, change):
    leaf, key = agent
    with pytest.raises(SignatureError) as err:
        _verify_sig(_sign(pki, leaf, key), **change)
    assert err.value.code in ("signature_invalid", "digest_mismatch")


def test_default_port_is_ignored(pki, agent):
    leaf, key = agent
    headers = _sign(pki, leaf, key, url=f"https://{AUTHORITY}:443/mcp?session=abc")
    _verify_sig(headers)


def test_swapping_the_certificate_breaks_the_signature(pki, agent):
    leaf, key = agent
    other = pki.leaf(ans="helpbot.cisco.com")
    headers = _sign(pki, leaf, key)
    headers["AgentCert-Chain"] = ", ".join(
        _sf.serialize_bare_item(c.public_bytes(serialization.Encoding.DER))
        for c in (other, pki.issuing)
    )
    with pytest.raises(SignatureError, match="signature_invalid"):
        _verify_sig(headers)


def test_stale_future_and_expired_signatures(pki, agent):
    leaf, key = agent
    now = int(time.time())
    with pytest.raises(SignatureError, match="signature_stale"):
        _verify_sig(_sign(pki, leaf, key, created=now - 120, expires_in=None))
    with pytest.raises(SignatureError, match="signature_stale"):
        _verify_sig(_sign(pki, leaf, key, created=now + 60))
    with pytest.raises(SignatureError, match="signature_stale"):
        _verify_sig(_sign(pki, leaf, key, created=now - 30, expires_in=10))


def test_missing_headers(pki, agent):
    leaf, key = agent
    headers = _sign(pki, leaf, key)
    del headers["Signature"]
    with pytest.raises(SignatureError, match="signature_missing"):
        _verify_sig(headers)


def test_missing_content_digest(pki, agent):
    leaf, key = agent
    headers = _sign(pki, leaf, key)
    del headers["Content-Digest"]
    with pytest.raises(SignatureError, match="digest_mismatch"):
        _verify_sig(headers)


@pytest.mark.parametrize(
    "rewrite",
    [
        lambda s: s.replace('"@query" ', ""),  # drops a required component
        lambda s: s.replace(")", ' "date")'),  # adds an unexpected one
        lambda s: s.replace('tag="trustmodel-agentcert"', 'tag="other"'),
        lambda s: s.replace('alg="ecdsa-p256-sha256"', 'alg="ed25519"'),
        lambda s: s.replace(";nonce=", ";x=1;nonce="),
        lambda s: s.replace("agentcert=", "other="),
        lambda s: s + ",",
    ],
)
def test_malformed_signature_input(pki, agent, rewrite):
    leaf, key = agent
    headers = _sign(pki, leaf, key)
    headers["Signature-Input"] = rewrite(headers["Signature-Input"])
    with pytest.raises(SignatureError):
        _verify_sig(headers)


def test_der_encoded_signature_is_rejected(pki, agent):
    leaf, key = agent
    headers = _sign(pki, leaf, key)
    headers["Signature"] = "agentcert=" + _sf.serialize_bare_item(b"\x30" + b"\x00" * 70)
    with pytest.raises(SignatureError, match="signature_invalid"):
        _verify_sig(headers)


def test_sign_request_refuses_a_mismatched_key(pki, agent):
    leaf, _ = agent
    with pytest.raises(ValueError, match="does not match"):
        _sign(pki, leaf, fixtures._key())


def test_requests_auth_signs_the_prepared_request(pki, agent):
    leaf, key = agent
    pem = b"".join(c.public_bytes(serialization.Encoding.PEM) for c in (leaf, pki.issuing))
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    prepared = requests.Request("POST", URL, data=BODY).prepare()
    AgentCertRequestsAuth(pem, key_pem)(prepared)
    _verify_sig(dict(prepared.headers))


def test_httpx_auth_signs_the_request(pki, agent):
    httpx = pytest.importorskip("httpx")
    from trustmodel.pki import agentcert_httpx_auth

    leaf, key = agent
    request = httpx.Request("POST", URL, content=BODY)
    flow = agentcert_httpx_auth([leaf, pki.issuing], key).auth_flow(request)
    signed = next(flow)
    _verify_sig(dict(signed.headers))


@pytest.mark.parametrize(
    "text",
    ['a=("x"', "a=:!!:", 'a="unterminated', "A=1", "a=1.5", 'a="\\x"', "a=1,", "a=?2"],
)
def test_structured_field_parser_rejects_malformed(text):
    with pytest.raises(ValueError):
        _sf.parse_dictionary(text)


def test_structured_field_round_trip():
    text = 'sig=("@method" "x");created=1;nonce="a\\"b";flag;tok=abc/d'
    parsed = _sf.parse_dictionary(text)
    assert _sf.serialize_member(parsed["sig"]) == text[len("sig=") :]


# --------------------------------------------------------------------------- #
# The ASGI gate
# --------------------------------------------------------------------------- #


class App:
    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            self.calls.append({"type": "lifespan"})
            return
        message = await receive()
        self.calls.append({"scope": scope, "body": message.get("body", b"")})
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


def _scope(
    headers: Dict[str, str], *, path="/mcp", query=b"session=abc", method="POST", host=AUTHORITY
):
    raw = [(b"host", host.encode())] + [
        (k.lower().encode(), v.encode()) for k, v in headers.items()
    ]
    return {
        "type": "http",
        "method": method,
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "headers": raw,
    }


def _run(gate, scope, body=BODY, chunk: Optional[int] = None):
    pieces = (
        [body]
        if chunk is None
        else [body[i : i + chunk] for i in range(0, len(body), chunk)] or [b""]
    )
    messages = [
        {"type": "http.request", "body": p, "more_body": i < len(pieces) - 1}
        for i, p in enumerate(pieces)
    ] + [{"type": "http.disconnect"}]
    sent: List[Dict[str, Any]] = []

    async def receive():
        return messages.pop(0)

    async def send(message):
        sent.append(message)

    asyncio.run(gate(scope, receive, send))
    status = next((m["status"] for m in sent if m["type"] == "http.response.start"), None)
    headers = dict(next((m["headers"] for m in sent if m["type"] == "http.response.start"), []))
    payload = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, headers, payload


def _gate(pki, app=None, **kwargs):
    session = kwargs.pop("session", None) or fixtures._session(pki)
    return (
        AgentCertGate(
            app or App(),
            authority=AUTHORITY,
            trust_roots=[pki.root],
            api_base_url=fixtures.API,
            session=session,
            **kwargs,
        ),
        session,
    )


def test_gate_lets_a_good_agent_through_with_its_identity(pki, agent):
    leaf, key = agent
    app = App()
    gate, _ = _gate(pki, app)

    status, _, payload = _run(gate, _scope(_sign(pki, leaf, key)), chunk=10)

    assert status == 200 and payload == b"ok"
    assert app.calls[0]["body"] == BODY
    identity = app.calls[0]["scope"]["state"]["agentcert"]
    assert identity.ans_name == fixtures.ANS
    assert identity.trust_score == 76.0
    assert identity.validation_level == "DV"


def test_gate_refuses_unsigned_requests(pki):
    app = App()
    gate, session = _gate(pki, app)

    status, headers, payload = _run(gate, _scope({}))

    assert status == 401
    assert json.loads(payload)["error"] == "signature_missing"
    assert b"agentcert=" in headers[b"accept-signature"]
    assert app.calls == [] and session.requested == []


def test_gate_refuses_a_replayed_request(pki, agent):
    leaf, key = agent
    gate, _ = _gate(pki)
    headers = _sign(pki, leaf, key)

    assert _run(gate, _scope(headers))[0] == 200
    status, _, payload = _run(gate, _scope(headers))

    assert status == 401
    assert json.loads(payload)["error"] == "signature_replayed"


def test_gate_uses_its_own_authority_not_the_host_header(pki, agent):
    leaf, key = agent
    gate, _ = _gate(pki)
    headers = _sign(pki, leaf, key, url="https://other-server.example.test/mcp?session=abc")

    status, _, payload = _run(gate, _scope(headers, host="other-server.example.test"))

    assert status == 401
    assert json.loads(payload)["error"] == "signature_invalid"


@pytest.mark.parametrize(
    "score, level, policy, action, reason",
    [
        ("30.00", "DV", GatePolicy(), "block", "low_trust_score"),
        ("55.00", "DV", GatePolicy(), "challenge", "medium_trust_score"),
        (
            "90.00",
            "DV",
            GatePolicy(allowed_tiers=frozenset({"OV", "EV"})),
            "challenge",
            "tier_not_allowed",
        ),
        (
            "90.00",
            "EV",
            GatePolicy(allowed_agents=frozenset({"someone-else"})),
            "block",
            "agent_not_allowed",
        ),
    ],
)
def test_gate_enforces_policy(pki, score, level, policy, action, reason):
    key = fixtures._key()
    leaf = pki.leaf(key=key, extensions=_ext(score, level))
    app = App()
    gate, _ = _gate(pki, app, policy=policy)

    status, _, payload = _run(gate, _scope(_sign(pki, leaf, key)))

    body = json.loads(payload)
    assert status == 403 and app.calls == []
    assert (body["action"], body["error"]) == (action, reason)


def test_gate_allows_a_policy_match(pki):
    key = fixtures._key()
    leaf = pki.leaf(key=key, extensions=_ext("90.00", "EV"))
    policy = GatePolicy(
        min_score=80, allowed_tiers=frozenset({"EV"}), allowed_agents=frozenset({fixtures.ANS})
    )
    gate, _ = _gate(pki, policy=policy)
    assert _run(gate, _scope(_sign(pki, leaf, key)))[0] == 200


def test_gate_blocks_a_revoked_agent(pki, agent):
    leaf, key = agent
    gate, _ = _gate(pki, session=fixtures._session(pki, crl=pki.crl((leaf,))))

    status, _, payload = _run(gate, _scope(_sign(pki, leaf, key)))

    body = json.loads(payload)
    assert status == 403
    assert body["error"] == "certificate_invalid"
    assert any(line.startswith("revocation:") for line in body["detail"])


def test_gate_blocks_a_certificate_from_another_pki(pki):
    other = fixtures.PKI()
    key = fixtures._key()
    leaf = other.leaf(key=key)
    gate, _ = _gate(pki)
    headers = sign_request(
        method="POST", url=URL, body=BODY, certificate_chain=[leaf, other.issuing], private_key=key
    )
    status, _, payload = _run(gate, _scope(headers))
    assert status == 403 and json.loads(payload)["error"] == "certificate_invalid"


def test_gate_caches_verification_but_checks_every_signature(pki, agent):
    leaf, key = agent
    gate, session = _gate(pki)

    assert _run(gate, _scope(_sign(pki, leaf, key)))[0] == 200
    fetched = len(session.requested)
    assert _run(gate, _scope(_sign(pki, leaf, key)))[0] == 200
    assert len(session.requested) == fetched  # no new CRL/log fetches

    tampered = _sign(pki, leaf, key)
    assert _run(gate, _scope(tampered), body=b"{}")[0] == 401


def test_gate_without_cache_reverifies(pki, agent):
    leaf, key = agent
    gate, session = _gate(pki, cache_ttl=0)
    _run(gate, _scope(_sign(pki, leaf, key)))
    fetched = len(session.requested)
    _run(gate, _scope(_sign(pki, leaf, key)))
    assert len(session.requested) == 2 * fetched


def test_gate_refuses_large_bodies(pki, agent):
    leaf, key = agent
    gate, _ = _gate(pki, max_body_bytes=10)
    assert _run(gate, _scope(_sign(pki, leaf, key)))[0] == 413


def test_gate_exempt_paths_and_lifespan_pass_through(pki):
    app = App()
    gate, _ = _gate(pki, app, exempt_paths=["/healthz"])

    assert _run(gate, _scope({}, path="/healthz"), body=b"")[0] == 200

    async def receive():
        return {"type": "lifespan.startup"}

    async def send(message):
        pass

    asyncio.run(gate({"type": "lifespan"}, receive, send))
    assert app.calls[-1] == {"type": "lifespan"}


def test_gate_closes_websockets(pki):
    app = App()
    gate, _ = _gate(pki, app)
    sent: List[Dict[str, Any]] = []

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent.append(message)

    asyncio.run(gate({"type": "websocket", "path": "/mcp", "headers": []}, receive, send))
    assert sent == [{"type": "websocket.close", "code": 1008}] and app.calls == []


def test_gate_passes_disconnects_through_after_the_body(pki, agent):
    leaf, key = agent
    seen: List[str] = []

    async def streaming_app(scope, receive, send):
        seen.append((await receive())["type"])
        seen.append((await receive())["type"])
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    gate, _ = _gate(pki, streaming_app)
    assert _run(gate, _scope(_sign(pki, leaf, key)))[0] == 200
    assert seen == ["http.request", "http.disconnect"]


def test_gate_requires_an_authority():
    with pytest.raises(ValueError):
        AgentCertGate(App(), authority="https://mcp.example.test/")


def test_policy_thresholds_must_be_ordered():
    with pytest.raises(ValueError):
        GatePolicy(min_score=40, block_below=70)


def test_nonce_store_expires_entries():
    store = NonceStore()
    assert store.add("a", ttl=60)
    assert not store.add("a", ttl=60)
    assert store.add("b", ttl=-1)
    assert store.add("b", ttl=60)
