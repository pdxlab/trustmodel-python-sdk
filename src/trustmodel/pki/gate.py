"""AgentCert verification gate for MCP servers and other ASGI apps (TRUS-1582).

Add one line to an HTTP MCP server and every request must come from an agent
that proves it holds a valid AgentCert, and whose TrustScore and tier meet
your policy::

    from trustmodel.pki import AgentCertGate, GatePolicy

    app = AgentCertGate(app, authority="mcp.example.com", policy=GatePolicy(min_score=70))

For each request the gate:

1. checks the RFC 9421 request signature (see :mod:`trustmodel.pki.httpsig`),
   which proves the caller holds the certificate's private key;
2. rejects a reused nonce, so a captured request can't be replayed;
3. verifies the certificate with :func:`trustmodel.pki.verify_agentcert`:
   chain to the TrustModel root, CRL, trust extensions, transparency log;
4. applies the :class:`GatePolicy`.

A request that passes reaches the app with the caller's identity in
``scope["state"]["agentcert"]`` (``request.state.agentcert`` in Starlette and
FastMCP), as an :class:`AgentIdentity`. Anything else gets a JSON 401 or 403
and never reaches the app.

stdio MCP servers have no remote caller to check; this gate is for the
HTTP transports.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from typing import (
    Any,
    Awaitable,
    Callable,
    Dict,
    FrozenSet,
    Iterable,
    List,
    MutableMapping,
    Optional,
    Sequence,
    Tuple,
)

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from .httpsig import (
    ACCEPT_SIGNATURE,
    DEFAULT_MAX_AGE,
    SignatureError,
    normalize_authority,
    verify_request_signature,
)
from .verify import DEFAULT_API_BASE_URL, DEFAULT_OID_ARC, CertificateVerification, CertsInput
from .verify import verify_agentcert as _verify_agentcert

ALLOW = "allow"
CHALLENGE = "challenge"
BLOCK = "block"

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

_DEFAULT_MAX_BODY = 10 * 1024 * 1024


# --------------------------------------------------------------------------- #
# Policy
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class GatePolicy:
    """What a calling agent needs to get in.

    Defaults: allow at TrustScore 70 or above, challenge from 40 to 70, block
    below 40. The shape follows Karl's policy core in python-sdk#35 (TRUS-1589)
    so the MCP gate and the web/CDN gate make the same decision.

    Attributes:
        min_score: Lowest TrustScore that is allowed outright.
        block_below: Scores below this are blocked; scores from here up to
            ``min_score`` are challenged.
        allowed_tiers: Validation levels accepted, e.g. ``{"OV", "EV"}``.
            ``None`` accepts any. A tier outside the set is challenged.
        allowed_agents: ANS names accepted. ``None`` accepts any agent that
            meets the other rules. A name outside the set is blocked.
    """

    min_score: float = 70.0
    block_below: float = 40.0
    allowed_tiers: Optional[FrozenSet[str]] = None
    allowed_agents: Optional[FrozenSet[str]] = None

    def __post_init__(self) -> None:
        if self.block_below > self.min_score:
            raise ValueError("GatePolicy: block_below must not exceed min_score")
        if self.allowed_tiers is not None:
            object.__setattr__(self, "allowed_tiers", frozenset(self.allowed_tiers))
        if self.allowed_agents is not None:
            object.__setattr__(self, "allowed_agents", frozenset(self.allowed_agents))


@dataclass(frozen=True)
class GateDecision:
    """The gate's verdict on one certificate."""

    action: str
    reason: str
    verification: CertificateVerification

    @property
    def allowed(self) -> bool:
        return self.action == ALLOW


def evaluate(verification: CertificateVerification, policy: GatePolicy) -> GateDecision:
    """Apply ``policy`` to a certificate verification result."""
    if not verification.valid:
        return GateDecision(BLOCK, "certificate_invalid", verification)
    if policy.allowed_agents is not None and verification.ans_name not in policy.allowed_agents:
        return GateDecision(BLOCK, "agent_not_allowed", verification)
    if policy.allowed_tiers is not None and (
        verification.validation_level not in policy.allowed_tiers
    ):
        return GateDecision(CHALLENGE, "tier_not_allowed", verification)
    score = verification.trust_score
    if score is None or score < policy.block_below:
        return GateDecision(BLOCK, "low_trust_score", verification)
    if score < policy.min_score:
        return GateDecision(CHALLENGE, "medium_trust_score", verification)
    return GateDecision(ALLOW, "ok", verification)


@dataclass(frozen=True)
class AgentIdentity:
    """The verified caller, as the app sees it in ``scope["state"]["agentcert"]``."""

    ans_name: str
    trust_score: float
    validation_level: str
    dimension_scores: Dict[str, float]
    certificate_sha256: str
    verification: CertificateVerification = field(repr=False)


# --------------------------------------------------------------------------- #
# Replay protection and caching
# --------------------------------------------------------------------------- #


class NonceStore:
    """Remembers nonces until they expire, so a signed request can't be replayed.

    The default keeps them in this process's memory. If the server runs as more
    than one process or replica, give every instance a shared store (for
    example one backed by Redis ``SET NX EX``) by subclassing this and
    overriding :meth:`add`.
    """

    def __init__(self) -> None:
        self._seen: Dict[str, float] = {}
        self._lock = threading.Lock()

    def add(self, key: str, ttl: float) -> bool:
        """Record ``key`` for ``ttl`` seconds. False if it was already recorded."""
        now = time.monotonic()
        with self._lock:
            if len(self._seen) > 1024:
                self._seen = {k: exp for k, exp in self._seen.items() if exp > now}
            expiry = self._seen.get(key)
            if expiry is not None and expiry > now:
                return False
            self._seen[key] = now + ttl
            return True


class _VerificationCache:
    def __init__(self, ttl: float, max_entries: int = 4096) -> None:
        self.ttl = ttl
        self.max_entries = max_entries
        self._entries: Dict[str, Tuple[float, CertificateVerification]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[CertificateVerification]:
        with self._lock:
            hit = self._entries.get(key)
            if hit is None or hit[0] <= time.monotonic():
                return None
            return hit[1]

    def put(self, key: str, value: CertificateVerification) -> None:
        if self.ttl <= 0 or not value.valid:
            return
        with self._lock:
            if len(self._entries) >= self.max_entries:
                now = time.monotonic()
                self._entries = {k: v for k, v in self._entries.items() if v[0] > now}
                if len(self._entries) >= self.max_entries:
                    self._entries.clear()
            self._entries[key] = (time.monotonic() + self.ttl, value)


def _chain_key(leaf: x509.Certificate, chain: Sequence[x509.Certificate]) -> str:
    digest = hashlib.sha256()
    for cert in (leaf, *chain):
        digest.update(hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).digest())
    return digest.hexdigest()


# --------------------------------------------------------------------------- #
# ASGI middleware
# --------------------------------------------------------------------------- #


class _Reject(Exception):
    def __init__(self, status: int, body: Dict[str, Any]) -> None:
        super().__init__(body.get("error"))
        self.status = status
        self.body = body


class AgentCertGate:
    """ASGI middleware: only agents with a valid AgentCert that meets ``policy`` get in.

    Args:
        app: The ASGI app to protect.
        authority: This server's public host[:port], as agents address it,
            e.g. ``"mcp.example.com"``. Signatures must name it. Required,
            because taking it from the ``Host`` header would let a request
            signed for another server be replayed here.
        policy: The :class:`GatePolicy` to enforce. Defaults to
            ``GatePolicy()``.
        exempt_paths: Paths that skip the gate, e.g. ``["/healthz"]``.
        max_age: Oldest acceptable signature, in seconds.
        cache_ttl: Seconds to reuse a certificate's verification result
            (chain, CRL, log) across requests. The signature is still checked
            on every request. ``0`` verifies every time.
        nonce_store: Replay protection. Share one across replicas; see
            :class:`NonceStore`.
        max_body_bytes: Larger request bodies are refused (413), since the
            body must be read to check its digest.
        trust_roots, check_revocation, check_transparency, api_base_url,
        oid_arc, session, timeout: Passed to
            :func:`trustmodel.pki.verify_agentcert`.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        authority: str,
        policy: Optional[GatePolicy] = None,
        exempt_paths: Iterable[str] = (),
        max_age: int = DEFAULT_MAX_AGE,
        cache_ttl: float = 300.0,
        nonce_store: Optional[NonceStore] = None,
        max_body_bytes: int = _DEFAULT_MAX_BODY,
        trust_roots: Optional[CertsInput] = None,
        check_revocation: bool = True,
        check_transparency: bool = True,
        api_base_url: str = DEFAULT_API_BASE_URL,
        oid_arc: str = DEFAULT_OID_ARC,
        session: Any = None,
        timeout: float = 10.0,
    ) -> None:
        if not authority or "/" in authority:
            raise ValueError("AgentCertGate: authority must be a host[:port], e.g. mcp.example.com")
        self.app = app
        self.authority = normalize_authority(authority)
        self.policy = policy or GatePolicy()
        self.exempt_paths = frozenset(exempt_paths)
        self.max_age = max_age
        self.nonce_store = nonce_store or NonceStore()
        self.max_body_bytes = max_body_bytes
        self._cache = _VerificationCache(cache_ttl)
        self._verify = functools.partial(
            _verify_agentcert,
            trust_roots=trust_roots,
            check_revocation=check_revocation,
            check_transparency=check_transparency,
            api_base_url=api_base_url,
            oid_arc=oid_arc,
            session=session,
            timeout=timeout,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            # No body to sign and no way to send a JSON error: refuse.
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http" or scope.get("path") in self.exempt_paths:
            await self.app(scope, receive, send)
            return

        try:
            body = await self._read_body(receive)
            identity = await self._check(scope, body)
        except _Reject as reject:
            await self._send_json(send, reject.status, reject.body)
            return

        state = scope.setdefault("state", {})
        state["agentcert"] = identity
        await self.app(scope, _replay(body, receive), send)

    async def _read_body(self, receive: Receive) -> bytes:
        chunks: List[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                raise _Reject(400, {"error": "client_disconnected"})
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_body_bytes:
                raise _Reject(413, {"error": "body_too_large"})
            chunks.append(chunk)
            if not message.get("more_body", False):
                return b"".join(chunks)

    async def _check(self, scope: Scope, body: bytes) -> AgentIdentity:
        headers: Dict[str, str] = {}
        for raw_name, raw_value in scope.get("headers", []):
            name = raw_name.decode("latin-1").lower()
            value = raw_value.decode("latin-1")
            headers[name] = f"{headers[name]}, {value}" if name in headers else value
        raw_path = scope.get("raw_path")
        path = raw_path.decode("latin-1") if raw_path else scope.get("path", "/")
        query = scope.get("query_string", b"").decode("latin-1")

        try:
            signed = verify_request_signature(
                method=scope.get("method", "GET"),
                authority=self.authority,
                path=path,
                query=query,
                headers=headers,
                body=body,
                max_age=self.max_age,
            )
        except SignatureError as exc:
            raise _Reject(401, {"error": exc.code, "detail": exc.detail}) from None

        key = _chain_key(signed.leaf, signed.chain)
        if not self.nonce_store.add(f"{key}:{signed.nonce}", self.max_age + 10):
            raise _Reject(401, {"error": "signature_replayed", "detail": "nonce already used"})

        verification = self._cache.get(key)
        if verification is None:
            loop = asyncio.get_running_loop()
            verification = await loop.run_in_executor(
                None, functools.partial(self._verify, signed.leaf, chain=signed.chain)
            )
            self._cache.put(key, verification)

        decision = evaluate(verification, self.policy)
        if not decision.allowed:
            body_out: Dict[str, Any] = {"error": decision.reason, "action": decision.action}
            if decision.reason == "certificate_invalid":
                body_out["detail"] = verification.errors
            else:
                body_out["ans_name"] = verification.ans_name
                body_out["trust_score"] = verification.trust_score
                body_out["validation_level"] = verification.validation_level
            raise _Reject(403, body_out)

        ans_name = verification.ans_name
        score = verification.trust_score
        level = verification.validation_level
        if ans_name is None or score is None or level is None:  # pragma: no cover
            # A valid verification always has all three; refuse rather than guess.
            raise _Reject(403, {"error": "certificate_invalid", "action": BLOCK})
        return AgentIdentity(
            ans_name=ans_name,
            trust_score=score,
            validation_level=level,
            dimension_scores=dict(verification.dimension_scores or {}),
            certificate_sha256=hashlib.sha256(
                signed.leaf.public_bytes(serialization.Encoding.DER)
            ).hexdigest(),
            verification=verification,
        )

    @staticmethod
    async def _send_json(send: Send, status: int, body: Dict[str, Any]) -> None:
        payload = json.dumps(body).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode("ascii")),
        ]
        if status == 401:
            headers.append((b"accept-signature", ACCEPT_SIGNATURE.encode("ascii")))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": payload})


def _replay(body: bytes, receive: Receive) -> Receive:
    """Hand the app the body we already read, then the real ``receive``.

    The real ``receive`` has no body left to give, so after the replay it only
    reports the client disconnecting, which streaming responses rely on.
    """
    sent = False

    async def replay() -> Message:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await receive()

    return replay
