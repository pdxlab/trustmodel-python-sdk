"""Sign outgoing requests with your AgentCert, for servers behind
:class:`trustmodel.pki.AgentCertGate` (TRUS-1582).

With the MCP Python client (SDK 2.x shown; 1.x takes ``auth=`` directly)::

    from trustmodel.pki import agentcert_httpx_auth

    auth = agentcert_httpx_auth(open("agent.pem").read(), open("agent.key").read())
    http = httpx2.AsyncClient(auth=auth)
    async with streamable_http_client("https://mcp.example.com/mcp", http_client=http) as streams:
        ...

With ``requests``: ``requests.post(url, json=..., auth=AgentCertRequestsAuth(cert, key))``.
"""

from __future__ import annotations

import importlib
from typing import Any, Generator, Sequence, Union

import requests
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .httpsig import sign_request

ChainInput = Union[str, bytes, Sequence[x509.Certificate]]
KeyInput = Union[str, bytes, ec.EllipticCurvePrivateKey]


def _load_key(key: KeyInput) -> ec.EllipticCurvePrivateKey:
    if isinstance(key, ec.EllipticCurvePrivateKey):
        return key
    raw = key.encode("ascii") if isinstance(key, str) else key
    loaded = serialization.load_pem_private_key(raw, password=None)
    if not isinstance(loaded, ec.EllipticCurvePrivateKey):
        raise ValueError("the AgentCert private key must be an EC P-256 key")
    return loaded


class AgentCertRequestsAuth(requests.auth.AuthBase):
    """``requests`` auth that signs each request with an AgentCert key."""

    def __init__(self, certificate_chain: ChainInput, private_key: KeyInput) -> None:
        self.certificate_chain = certificate_chain
        self.private_key = _load_key(private_key)

    def __call__(self, request: requests.PreparedRequest) -> requests.PreparedRequest:
        body = request.body
        if body is None:
            body = b""
        elif isinstance(body, str):
            body = body.encode("utf-8")
        elif not isinstance(body, bytes):
            raise ValueError(
                "AgentCert signing needs the whole body; streamed bodies can't be signed"
            )
        request.headers.update(
            sign_request(
                method=request.method or "GET",
                url=request.url or "",
                body=body,
                certificate_chain=self.certificate_chain,
                private_key=self.private_key,
            )
        )
        return request


def agentcert_httpx_auth(certificate_chain: ChainInput, private_key: KeyInput) -> Any:
    """An ``httpx.Auth`` that signs each request with an AgentCert key.

    MCP Python SDK 1.x uses ``httpx``; 2.x uses ``httpx2``, which has the same
    ``Auth`` interface. The returned object is an ``Auth`` for whichever of the
    two is installed (both, if both are), so it works with either client.
    """
    bases = []
    for name in ("httpx", "httpx2"):
        try:
            bases.append(importlib.import_module(name).Auth)
        except ImportError:
            continue
    if not bases:
        raise ImportError("agentcert_httpx_auth() needs httpx or httpx2 installed")

    key = _load_key(private_key)

    def auth_flow(self: Any, request: Any) -> Generator[Any, Any, None]:
        request.headers.update(
            sign_request(
                method=request.method,
                url=str(request.url),
                body=request.content,
                certificate_chain=certificate_chain,
                private_key=key,
            )
        )
        yield request

    auth_class = type(
        "AgentCertAuth",
        tuple(bases),
        {"requires_request_body": True, "auth_flow": auth_flow},
    )
    return auth_class()
