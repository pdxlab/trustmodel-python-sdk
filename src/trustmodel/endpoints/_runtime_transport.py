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

import errno
import json
import re
import socket
import ssl
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Set, Tuple, Type

import requests
import urllib3.exceptions as _urllib3_exc

from ..exceptions import TrustModelError, ValidationError

# TRUS-2170. How much of a server reply ``TransportError.response_text`` keeps.
# Never part of the message: an error body is server free text that can echo
# request values, and exception messages end up in caller logs. Sliced from the
# raw bytes so a large body is never decoded (or charset-sniffed) in full.
_EXCERPT_BYTES = 200

# Upper bound on how many linked exceptions the classifier walks. Real chains
# from requests/urllib3 are 3–6 deep; the bound only guards against a pathological
# or cyclic chain on the error path.
_MAX_CAUSES = 32

# TRUS-2170. Positive evidence that the peer or the network was unavailable — the
# only failures ``fail_mode="open"`` may turn into an allow. Mirrors the Node SDK's
# ``OUTAGE_CAUSE_CODES`` / ``isNetworkOutage`` (trustmodel-node-sdk ``src/http.ts``):
# a refused, reset or aborted connection, a timeout, an unreachable host or network,
# and a temporary DNS failure (``EAI_AGAIN``, handled in ``_is_network_outage``).
_OUTAGE_ERRNOS = frozenset(
    code
    for code in (
        getattr(errno, name, None)
        for name in (
            "ECONNREFUSED",
            "ECONNRESET",
            "ECONNABORTED",
            "ETIMEDOUT",
            "EPIPE",
            "EHOSTUNREACH",
            "ENETUNREACH",
        )
    )
    if code is not None
)
_OUTAGE_EXCEPTIONS: Tuple[Type[BaseException], ...] = (
    ConnectionRefusedError,
    ConnectionResetError,  # includes http.client.RemoteDisconnected
    ConnectionAbortedError,
    BrokenPipeError,
    socket.timeout,  # an alias of TimeoutError from Python 3.10
    TimeoutError,
    requests.exceptions.Timeout,  # ConnectTimeout and ReadTimeout
    _urllib3_exc.ReadTimeoutError,
)
# A TLS failure is never outage evidence: a certificate that fails verification may
# mean interception. Checked before anything else in the chain.
_TLS_EXCEPTIONS: Tuple[Type[BaseException], ...] = (
    ssl.SSLError,  # includes ssl.SSLCertVerificationError
    requests.exceptions.SSLError,
    _urllib3_exc.SSLError,
)
# A request that could not be built never left this process. It is the caller's
# configuration or input, identical on every path, so it surfaces as
# ``ValidationError``: never an allow, never a fallback. ``InvalidJSONError``
# (requests >= 2.27) covers args json.dumps rejects with ValueError, e.g. NaN.
_REQUEST_BUILD_ERRORS: Tuple[Type[BaseException], ...] = tuple(
    getattr(requests.exceptions, name)
    for name in (
        "MissingSchema",
        "InvalidSchema",
        "InvalidURL",  # includes InvalidProxyURL
        "InvalidHeader",
        "InvalidJSONError",
        "URLRequired",
    )
    if hasattr(requests.exceptions, name)
)
# urllib3's message when a status retry runs out (``ResponseError.SPECIFIC_ERROR``,
# the same in urllib3 1.26 and 2.x). The only place the HTTP status survives once
# the client's retry adapter turns a repeated 429/5xx into ``RetryError``.
_RETRY_STATUS = re.compile(r"too many (\d{3}) error responses")

_EAI_NAMES = {
    getattr(socket, name): name
    for name in dir(socket)
    if name.startswith("EAI_") and isinstance(getattr(socket, name), int)
}


class TransportError(Exception):
    """Wraps a transport-layer failure (connect, timeout, HTTP error, bad body).

    Callers in :mod:`trustmodel.endpoints.guardrails` use this to decide
    whether to fall back. Distinct from ``trustmodel.exceptions.TrustModelError``
    because transport failures are an internal signal for the fallback
    engine — the public SDK surface translates them into
    ``EdgeRefusedError``, ``EdgeUnreachableError`` or a synthetic allow
    Decision.

    Attributes:
        status_code: The HTTP status, when the server answered and the status
            is known. A status the retry adapter consumed is recovered from
            the retry error (TRUS-2170).
        answered: True when the server sent an HTTP response — any status, or
            a 2xx whose body was unusable. An answer is a decision about this
            call, never evidence of an outage.
        outage: True only with positive evidence that the peer or network was
            unavailable (see ``_is_network_outage``). Never True when
            ``answered`` is.
        malformed: True for a 2xx without a usable decision: a body that could
            not be read or parsed, a JSON value that is not an object, or
            (Edge) no valid verdict.
        unparseable: True for the subset of ``malformed`` where the body could
            not be read in full or is not JSON at all. Aurora treats only this
            subset as unavailability (TRUS-2159); valid JSON that is not an
            object is an answer and propagates.
        response_text: Up to 200 bytes of the server's reply, decoded. Kept
            off the message on purpose (TRUS-2170): it is server free text.
        token_request: True when the failure came from the OAuth provider's
            token request, not the decision request (TRUS-2170).
        cause: The underlying exception, if any.

    The message holds only fixed text, the HTTP status, and exception class
    and error-code names — never a server body or a URL.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        cause: Optional[BaseException] = None,
        answered: Optional[bool] = None,
        outage: bool = False,
        malformed: bool = False,
        unparseable: bool = False,
        response_text: Optional[str] = None,
        token_request: bool = False,
    ) -> None:
        self.status_code = status_code
        self.token_request = token_request
        self.cause = cause
        self.answered = (status_code is not None) if answered is None else answered
        self.outage = outage and not self.answered
        self.unparseable = unparseable
        self.malformed = malformed or unparseable
        self.response_text = response_text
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
          * no answer, with positive evidence of an outage — a refused, reset
            or aborted connection, a timeout, an unreachable host or network,
            a temporary DNS failure (``EAI_AGAIN``). TRUS-2170: a host name
            that does not resolve, a TLS failure or an unrecognized error is
            not an outage, so it no longer fails open.
          * a 2xx whose body could not be read in full or is not JSON.
            Nothing was decided.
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
          * an answer whose status is unknown (a retried status that could
            not be recovered).
          * a 2xx whose JSON is not an object (``null``, a number, a list).
            Aurora answered; it just did not send a decision.

        Consulted only on the Aurora path. Edge uses ``answered`` and
        ``outage`` instead (TRUS-2170): any Edge failure still falls back to
        Aurora, and with no Aurora only an Edge outage reaches ``fail_mode``.
        """
        if not self.answered:
            return self.outage
        if self.unparseable:
            return True
        return self.status_code is not None and 500 <= self.status_code <= 599


class RuntimeTransport(ABC):
    """Abstract HTTP transport for runtime decide() calls."""

    @property
    @abstractmethod
    def name(self) -> str:
        """``"edge"`` or ``"aurora"`` — used by the fallback engine and
        the ``Decision.source`` field."""

    @abstractmethod
    def get_auth_headers(self) -> Dict[str, Optional[str]]:
        """Per-call auth headers. Empty for unauthenticated transports.

        A ``None`` value removes a header the shared session would otherwise
        add (``requests`` drops ``None``-valued headers when merging).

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

        Returns the parsed JSON object on 2xx.

        Raises:
            ValidationError: the request could not be built (bad URL or
                header, args that cannot be serialized). Nothing was sent.
            TransportError: on
              * network errors (connect, timeout, DNS, TLS)
              * any non-2xx response, including one the retry adapter
                consumed (the caller decides what to do with the status)
              * a 2xx body that is not a JSON object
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

    def get_auth_headers(self) -> Dict[str, Optional[str]]:
        # TRUS-2170: the shared session carries Aurora-only headers, and requests
        # would merge them into this call, sending them to whatever edge_url
        # points at. A None value removes a session header:
        # * ``Authorization: Bearer <api_key>`` in API-key mode is the org's
        #   Aurora credential. Edge authenticates with its own JWT (or nothing,
        #   pre-TRUS-1270).
        # * ``X-Organization-ID`` is Aurora's tenant scoping (TRUS-1395). Edge
        #   takes its tenant from its own enrollment config and never reads it.
        headers: Dict[str, Optional[str]] = {"Authorization": None, "X-Organization-ID": None}
        if self._auth_provider is not None:
            headers["Authorization"] = _bearer(self.name, self._auth_provider, edge=True)
        return headers

    def post(
        self,
        path: str,
        body: Dict[str, Any],
        *,
        timeout: float,
    ) -> Dict[str, Any]:
        # TRUS-2170: a redirect from Edge is an answer, not a new destination.
        # Following it would send the tool args to wherever Edge pointed, and
        # an unusable Location would surface as a configuration error.
        return _post_json(
            self._session,
            self.name,
            f"{self.base_url}/{path.lstrip('/')}",
            body,
            {"Content-Type": "application/json", **self.get_auth_headers()},
            timeout,
            follow_redirects=False,
        )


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

    def get_auth_headers(self) -> Dict[str, Optional[str]]:
        # OAuth mode: ask the provider for a fresh bearer per call. The
        # provider caches + refreshes near expiry; calling each time is
        # cheap when cached and correct when refresh is due.
        # API-key mode: the session-default Authorization header (set in
        # TrustModelClient.__init__) carries the bearer; returning {}
        # lets it flow through requests' header merge.
        if self._auth_provider is not None:
            return {"Authorization": _bearer(self.name, self._auth_provider, edge=False)}
        return {}

    def post(
        self,
        path: str,
        body: Dict[str, Any],
        *,
        timeout: float,
    ) -> Dict[str, Any]:
        return _post_json(
            self._session,
            self.name,
            f"{self.base_url}/{path.lstrip('/')}",
            body,
            {"Content-Type": "application/json", **self.get_auth_headers()},
            timeout,
            follow_redirects=True,
        )


def _bearer(transport: str, provider: Any, *, edge: bool) -> str:
    """The provider's ``Authorization`` value, with a token-fetch failure classified.

    TRUS-2170. The OAuth provider fetches its token over the network on first
    use and near expiry. Before this, a failure there raised straight out of
    ``decide()``, past the Aurora fallback and ``fail_mode``.

    * **The token endpoint did not answer.** The provider chains the
      ``requests`` exception; it is classified like any other request failure.
      An outage reaches the fallback and ``fail_mode``; NXDOMAIN and TLS
      failures do not.
    * **The token endpoint answered:** a rejected client, a 5xx, or a 2xx body
      that is not a token.
      - Edge: Edge answered, so this is a refusal, like a 401 from
        ``/v1/decide``.
      - Aurora: the provider's error propagates unchanged, as before. A bad
        credential must never become an allow, and ``AuthenticationError``
        is public.
    """
    try:
        return str(provider.authorization_header())
    except (TrustModelError, ValueError) as exc:  # pydantic's ValidationError is a ValueError
        cause = exc.__cause__
        if isinstance(cause, requests.exceptions.RequestException):
            raise TransportError(
                f"{transport} token request failed ({_failure_summary(cause)})",
                cause=exc,
                outage=_is_network_outage(cause),
                token_request=True,
            ) from exc
        if not edge:
            raise
        raise TransportError(
            f"{transport} token request was refused ({type(exc).__name__})",
            answered=True,
            cause=exc,
            token_request=True,
        ) from exc


def _post_json(
    session: requests.Session,
    transport: str,
    url: str,
    body: Dict[str, Any],
    headers: Dict[str, Optional[str]],
    timeout: float,
    *,
    follow_redirects: bool,
) -> Dict[str, Any]:
    """POST and classify the outcome. Shared by both transports (TRUS-2170).

    The response is streamed so the HTTP status is known before any body byte
    is read: a connection that drops mid-body after an error status is still
    an answer, never an outage.
    """
    _check_request(transport, body, headers)
    try:
        response = session.post(
            url,
            json=body,
            headers=headers,
            timeout=timeout,
            stream=True,
            allow_redirects=follow_redirects,
        )
    except _REQUEST_BUILD_ERRORS as exc:
        # ``from None``: requests' own message can repeat a header value or a
        # URL with credentials, and a chained traceback would log it.
        raise ValidationError(
            f"guardrails.decide(): the {transport} request could not be built "
            f"({_failure_summary(exc)}). Check the configured URL."
        ) from None
    except requests.exceptions.RetryError as exc:
        # The client's retry adapter retried a 429/5xx until it ran out. The
        # server answered every time; only the status needs recovering.
        status = _status_from_retry_error(exc)
        raise TransportError(
            f"{transport} returned "
            + (f"HTTP {status}" if status is not None else "an error status")
            + " on every attempt",
            status_code=status,
            answered=True,
            cause=exc,
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise TransportError(
            f"{transport} request failed ({_failure_summary(exc)})",
            cause=exc,
            outage=_is_network_outage(exc),
        ) from exc

    try:
        status = response.status_code
        if status < 200 or status >= 300:
            raise TransportError(
                f"{transport} returned HTTP {status}",
                status_code=status,
                response_text=_excerpt(response),
            )
        try:
            response.content  # noqa: B018 - reads the whole 2xx body
        except requests.exceptions.RequestException as exc:
            raise TransportError(
                f"{transport} reply was cut off (HTTP {status}, {_failure_summary(exc)})",
                status_code=status,
                unparseable=True,
                cause=exc,
            ) from exc
        try:
            parsed = response.json()
        except ValueError as exc:
            raise TransportError(
                f"{transport} returned a non-JSON body (HTTP {status})",
                status_code=status,
                unparseable=True,
                response_text=_excerpt(response),
                cause=exc,
            ) from exc
        if not isinstance(parsed, dict):
            raise TransportError(
                f"{transport} returned a JSON {type(parsed).__name__}, not an object "
                f"(HTTP {status})",
                status_code=status,
                malformed=True,
                response_text=_excerpt(response),
            )
        return parsed
    finally:
        response.close()


def _check_request(transport: str, body: Dict[str, Any], headers: Dict[str, Optional[str]]) -> None:
    """Reject a request that cannot be sent as-is, before any I/O (TRUS-2170).

    Done here rather than left to ``requests``: older ``requests`` (< 2.27)
    sends ``NaN`` as bare text and lets some header values through to
    ``http.client``, whose error repeats the value. The rejected value is
    never repeated in the message, and nothing is chained to the exception.
    """
    try:
        json.dumps(body, allow_nan=False)
    except (TypeError, ValueError):
        raise ValidationError(
            f"guardrails.decide(): the {transport} request body is not valid JSON. "
            "args must be JSON-serializable, with no NaN or Infinity."
        ) from None
    for name, value in headers.items():
        if value is None:
            continue  # removes a session default; nothing is sent
        valid = isinstance(value, str) and "\r" not in value and "\n" not in value
        if valid:
            try:
                value.encode("latin-1")
            except UnicodeEncodeError:
                valid = False
        if not valid:
            raise ValidationError(
                f"guardrails.decide(): the {name} header for {transport} is not a "
                "valid HTTP header value."
            ) from None


def _causes(exc: BaseException) -> List[BaseException]:
    """``exc`` and every exception linked to it, outermost first.

    requests and urllib3 link the root cause in several ways: ``__cause__``
    (``raise … from``), ``__context__`` (urllib3 1.26 re-raises inside
    ``except``), ``MaxRetryError.reason``, and exceptions passed as args
    (``requests.ConnectionError(MaxRetryError)``,
    ``ProtocolError("Connection aborted.", ConnectionResetError())``).
    Cycle-safe and bounded.
    """
    found: List[BaseException] = []
    seen: Set[int] = set()
    stack: List[BaseException] = [exc]
    while stack and len(found) < _MAX_CAUSES:
        current = stack.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        found.append(current)
        linked = [
            getattr(current, "reason", None),
            current.__cause__,
            current.__context__,
            *getattr(current, "args", ()),
        ]
        stack.extend(e for e in reversed(linked) if isinstance(e, BaseException))
    return found


def _is_network_outage(exc: BaseException) -> bool:
    """Positive evidence that the peer or network was unavailable (TRUS-2170).

    Only these may become a ``fail_mode="open"`` allow. Everything else — a TLS
    failure, a host name that does not exist, an error with no recognizable
    cause — may never have reached Edge, so it is not evidence of an outage.
    """
    chain = _causes(exc)
    if any(isinstance(e, _TLS_EXCEPTIONS) for e in chain):
        return False
    for e in chain:
        if isinstance(e, socket.gaierror):
            # EAI_AGAIN: the resolver could not answer right now. Anything
            # else (EAI_NONAME is NXDOMAIN) is what a mistyped host name
            # produces on every call.
            return e.errno == getattr(socket, "EAI_AGAIN", object())
    for e in chain:
        if isinstance(e, _OUTAGE_EXCEPTIONS):
            return True
        # urllib3's NewConnectionError and NameResolutionError subclass
        # ConnectTimeoutError for backwards compatibility. Neither is a timeout.
        if isinstance(e, _urllib3_exc.ConnectTimeoutError) and not isinstance(
            e, _urllib3_exc.NewConnectionError
        ):
            return True
        if isinstance(e, OSError) and e.errno in _OUTAGE_ERRNOS:
            return True
    return False


def _status_from_retry_error(exc: BaseException) -> Optional[int]:
    for e in _causes(exc):
        if isinstance(e, _urllib3_exc.ResponseError):
            match = _RETRY_STATUS.search(str(e))
            if match:
                return int(match.group(1))
    return None


def _failure_summary(exc: BaseException) -> str:
    """Exception class names and error-code names, never messages.

    Messages from requests/urllib3 repeat the URL (with any credentials in it)
    and the host; class names and codes such as ``ECONNREFUSED`` or
    ``EAI_NONAME`` are enough to act on. The full exception stays on
    ``TransportError.cause``.
    """
    names: List[str] = []
    codes: List[str] = []
    for e in _causes(exc):
        name = type(e).__name__
        if name not in names:
            names.append(name)
        code = _code_name(e)
        if code and code not in codes:
            codes.append(code)
    summary = " < ".join(names)
    return f"{summary} [{', '.join(codes)}]" if codes else summary


def _code_name(e: BaseException) -> Optional[str]:
    if isinstance(e, ssl.SSLError):
        return None  # its errno is an OpenSSL code, not a POSIX one
    if isinstance(e, socket.gaierror):
        return _EAI_NAMES.get(e.errno) if isinstance(e.errno, int) else None
    if isinstance(e, OSError) and isinstance(e.errno, int):
        return errno.errorcode.get(e.errno)
    return None


def _excerpt(response: requests.Response) -> str:
    """Up to ``_EXCERPT_BYTES`` of the reply body, decoded.

    Read from the stream when the body has not been consumed, so a large error
    body is never buffered or charset-sniffed in full. A body that fails to
    read yields an empty excerpt: the status already says what happened.
    """
    if not getattr(response, "_content_consumed", True):
        try:
            chunk = response.raw.read(_EXCERPT_BYTES, decode_content=True)
        except Exception:  # noqa: BLE001 - diagnostic only, never fatal
            return ""
        if isinstance(chunk, (bytes, bytearray)):
            return bytes(chunk).decode("utf-8", "replace")
    content = getattr(response, "_content", None)
    if isinstance(content, (bytes, bytearray)):
        return bytes(content[:_EXCERPT_BYTES]).decode("utf-8", "replace")
    text = getattr(response, "text", None)
    return text[:_EXCERPT_BYTES] if isinstance(text, str) else ""
