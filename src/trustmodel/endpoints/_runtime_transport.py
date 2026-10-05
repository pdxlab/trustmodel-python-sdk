"""Runtime transport abstraction for ``guardrails.decide()``.

Two concrete transports today — ``EdgeTransport`` (in-VPC sidecar,
``POST /v1/decide``) and ``AuroraTransport`` (SaaS fallback,
``POST /api/v1/guardrails/check`` with API-key Bearer).

The abstraction exists to keep ``GuardrailsEndpoint.decide()`` agnostic
of how each side authenticates today and how it will authenticate
tomorrow. Edge currently accepts unauthenticated requests because it
trusts the in-cluster network — that assumption is **not** hardcoded
into the public SDK API. Future SVID / JWT / mTLS / service-token
flavours plug in as new ``RuntimeTransport`` subclasses (or by
extending ``EdgeTransport.get_auth_headers``) without touching the
public ``decide()`` signature.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

import requests


class TransportError(Exception):
    """Wraps a transport-layer failure (connect, timeout, 5xx, bad JSON).

    Callers in :mod:`trustmodel.endpoints.guardrails` use this to decide
    whether to fall back. Carries the underlying exception (if any) and
    the HTTP status code (if a response was received). Distinct from
    ``trustmodel.exceptions.TrustModelError`` because transport failures
    are an internal signal for the fallback engine — the public SDK
    surface translates them into ``EdgeUnreachableError`` (closed mode)
    or a synthetic allow Decision (open mode).
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        cause: Optional[BaseException] = None,
    ) -> None:
        self.status_code = status_code
        self.cause = cause
        super().__init__(message)

    @property
    def is_availability_failure(self) -> bool:
        """True when this failure means "the service could not answer".

        TRUS-2159. ``fail_mode`` is an availability trade-off: a caller who
        sets ``fail_open`` is saying "keep my agent running if TrustModel is
        unreachable". It is NOT a blanket "turn every error into an allow" —
        so only failures that genuinely mean *we could not get a decision*
        may be absorbed by it.

        Availability (fail_mode may apply):
          * no ``status_code`` at all — connect error, timeout, or a 2xx
            whose body would not parse. Nothing was decided.
          * 5xx — the service accepted the request and broke.

        Everything else propagates, deliberately:
          * 400 / 404 / 422 — the request itself is wrong. Allowing it would
            convert a caller's bug into a permit.
          * 401 / 403 — bad or expired credentials. A misconfigured key must
            never silently become "allow everything"; that is the one failure
            mode where failing open is most dangerous and least expected.
          * 429 — rate limited. Treating this as availability would let a
            caller exceed their limit *by* exceeding it.
          * 3xx — unexpected here (redirects are followed by default), so it
            is not evidence the service was unavailable.

        Consulted only on the Aurora path. Edge deliberately falls back on
        *any* transport error, including 4xx — see
        ``test_edge_400_falls_back_to_aurora``; the SDK does not interpret
        Edge's 4xx semantics, and TRUS-2159 did not change that.
        """
        if self.status_code is None:
            return True
        return 500 <= self.status_code <= 599


class RuntimeTransport(ABC):
    """Abstract HTTP transport for runtime decide() calls."""

    @property
    @abstractmethod
    def name(self) -> str:
        """``"edge"`` or ``"aurora"`` — used by the fallback engine and
        the ``Decision.source`` field."""

    @abstractmethod
    def get_auth_headers(self) -> Dict[str, str]:
        """Per-call auth headers. Empty for unauthenticated transports.

        Extension points for future Edge auth (SVID / JWT / mTLS /
        service tokens) override this. The public ``decide()`` API never
        sees the headers — that's the whole point of the abstraction.
        """

    @abstractmethod
    def post(
        self,
        path: str,
        body: Dict[str, Any],
        *,
        timeout: float,
    ) -> Dict[str, Any]:
        """POST ``body`` to ``path`` on this transport's base URL.

        Returns the parsed JSON body on 2xx.

        Raises ``TransportError`` on:
          * network errors (connect, timeout, generic)
          * any non-2xx response (the caller decides what to do with
            specific status codes)
          * malformed response body (not JSON)
        """


class EdgeTransport(RuntimeTransport):
    """In-VPC Edge sidecar transport.

    Pre-TRUS-1270: unauthenticated — Edge trusted in-cluster network.

    TRUS-1270: Edge's ``POST /v1/decide`` now requires an OAuth Bearer
    JWT minted by the same Edge at ``POST /mcp/oauth/token``. Callers
    pass the OAuth provider (typically ``client._auth``) as
    ``auth_provider``; ``get_auth_headers`` asks it for a fresh
    Authorization header per request so the provider's cache + refresh
    cycle stay transparent. ``auth_provider=None`` preserves the legacy
    no-auth behavior for pre-TRUS-1270 Edge deployments.
    """

    def __init__(
        self,
        base_url: str,
        *,
        session: Optional[requests.Session] = None,
        auth_provider: Optional[Any] = None,
    ):
        self.base_url = base_url.rstrip("/")
        # Reuse the SDK's main session by default so retries and pooling
        # match the rest of the client. Callers can pass a dedicated
        # session if they need different timeouts / no-retry semantics.
        self._session = session if session is not None else requests.Session()
        self._auth_provider = auth_provider

    @property
    def name(self) -> str:
        return "edge"

    def get_auth_headers(self) -> Dict[str, str]:
        if self._auth_provider is not None:
            return {"Authorization": self._auth_provider.authorization_header()}
        return {}

    def post(
        self,
        path: str,
        body: Dict[str, Any],
        *,
        timeout: float,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            response = self._session.post(
                url,
                json=body,
                headers={"Content-Type": "application/json", **self.get_auth_headers()},
                timeout=timeout,
            )
        except requests.exceptions.Timeout as exc:
            raise TransportError(f"edge timeout: {exc}", cause=exc) from exc
        except requests.exceptions.ConnectionError as exc:
            raise TransportError(f"edge connection error: {exc}", cause=exc) from exc
        except requests.exceptions.RequestException as exc:
            raise TransportError(f"edge request failed: {exc}", cause=exc) from exc

        if response.status_code < 200 or response.status_code >= 300:
            raise TransportError(
                f"edge returned HTTP {response.status_code}: {response.text[:200]}",
                status_code=response.status_code,
            )
        try:
            return dict(response.json())
        except ValueError as exc:
            raise TransportError(
                f"edge returned non-JSON body: {response.text[:200]}", cause=exc
            ) from exc


class AuroraTransport(RuntimeTransport):
    """Aurora SaaS fallback transport.

    Two auth modes:
    * **API-key:** the client's session already has ``Authorization:
      Bearer <tm-...>`` set in ``TrustModelClient.__init__``; nothing
      extra is needed per request.
    * **OAuth (TRUS-840):** OAuth-authed clients (``auth=
      OAuthClientCredentials(...)``) have no static session header —
      the bearer must be injected per request. Pass the client's
      ``_auth`` provider as ``auth_provider``; ``get_auth_headers``
      then asks it for a fresh ``Authorization`` value on every call,
      so token refresh inside the provider stays transparent.
    """

    def __init__(
        self,
        base_url: str,
        session: requests.Session,
        *,
        auth_provider: Optional[Any] = None,
    ):
        self.base_url = base_url.rstrip("/")
        self._session = session
        self._auth_provider = auth_provider

    @property
    def name(self) -> str:
        return "aurora"

    def get_auth_headers(self) -> Dict[str, str]:
        # OAuth mode: ask the provider for a fresh bearer per call. The
        # provider caches + refreshes near expiry; calling each time is
        # cheap when cached and correct when refresh is due.
        # API-key mode: the session-default Authorization header (set in
        # TrustModelClient.__init__) carries the bearer; returning {}
        # lets it flow through requests' header merge.
        if self._auth_provider is not None:
            return {"Authorization": self._auth_provider.authorization_header()}
        return {}

    def post(
        self,
        path: str,
        body: Dict[str, Any],
        *,
        timeout: float,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            response = self._session.post(
                url,
                json=body,
                headers={"Content-Type": "application/json", **self.get_auth_headers()},
                timeout=timeout,
            )
        except requests.exceptions.Timeout as exc:
            raise TransportError(f"aurora timeout: {exc}", cause=exc) from exc
        except requests.exceptions.ConnectionError as exc:
            raise TransportError(f"aurora connection error: {exc}", cause=exc) from exc
        except requests.exceptions.RequestException as exc:
            raise TransportError(f"aurora request failed: {exc}", cause=exc) from exc

        if response.status_code < 200 or response.status_code >= 300:
            raise TransportError(
                f"aurora returned HTTP {response.status_code}: {response.text[:200]}",
                status_code=response.status_code,
            )
        try:
            return dict(response.json())
        except ValueError as exc:
            raise TransportError(
                f"aurora returned non-JSON body: {response.text[:200]}", cause=exc
            ) from exc
