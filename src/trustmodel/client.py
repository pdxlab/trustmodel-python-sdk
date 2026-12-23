"""
Main client class for the TrustModel SDK.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional, Union, cast
from urllib.parse import urljoin

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .endpoints.agentcert import AgentCertEndpoint
from .endpoints.agentic import AgenticEndpoint
from .endpoints.batch_jobs import BatchJobsEndpoint
from .endpoints.config import ConfigEndpoint
from .endpoints.credits import CreditsEndpoint
from .endpoints.evaluations import EvaluationsEndpoint
from .endpoints.frameworks import FrameworksEndpoint
from .endpoints.galileo import GalileoEndpoint
from .endpoints.guardrails import GuardrailsEndpoint
from .endpoints.mcp_scanner import McpScannerEndpoint
from .endpoints.models import ModelsEndpoint
from .exceptions import (
    APIError,
    AuthenticationError,
    ConnectionValidationError,
    InsufficientCreditsError,
    RateLimitError,
    TrustModelError,
    ValidationError,
)
from .oauth.auth import OAuthClientCredentials
from .utils.validation import validate_api_key
from .utils.version import get_user_agent, get_version

logger = logging.getLogger(__name__)

# QA is the Azure gateway. api-trustmodel.pdxqa.com no longer serves the API
# (it answers with the console's static site), so environment="qa" failed
# against it (TRUS-2824). cli.ENVIRONMENT_URLS names the same roots.
ENVIRONMENT_URLS = {
    "local": "http://localhost:8000",
    "qa": "https://api-trustmodel-az.pdxqa.com",
    "production": "https://api.trustmodel.ai",
}

# Environment variable that populates ``edge_url`` when the constructor
# arg is not provided. Namespaced — generic ``EDGE_URL`` would collide
# with too many other tools in customer environments.
EDGE_URL_ENV_VAR = "TRUSTMODEL_EDGE_URL"

# Valid values for ``fail_mode``. ``"closed"`` is the default — policy
# enforcement should fail safe. ``"open"`` is opt-in for customers who
# would rather take the action than block on Edge unavailability.
VALID_FAIL_MODES = ("closed", "open")


class TrustModelClient:
    """
    Main client for interacting with the TrustModel API.

    This client provides access to all TrustModel SDK endpoints for evaluating
    AI models and retrieving results.

    Authentication is selected by which credential you pass:

    * Static API key — pass ``api_key`` (the default, unchanged behaviour).
    * OAuth 2.1 — pass an ``auth`` provider (e.g. ``OAuthClientCredentials``),
      or use :meth:`from_oauth_client_credentials`. The provider supplies a
      fresh ``Authorization: Bearer <token>`` header per request and refreshes
      tokens transparently. Its ``base_url`` becomes the client's base URL
      unless one is given explicitly.

    Exactly one of ``api_key`` / ``auth`` must be supplied.

    Args:
        api_key: Your TrustModel API key (starts with 'tm-'). Mutually
            exclusive with ``auth``. Pass ``None`` only when you intend to
            call ``client.guardrails.decide()`` with an Edge sidecar
            exclusively (and never want a SaaS fallback), or when using
            OAuth ``auth=`` for the SaaS path instead.
        auth: An OAuth auth provider (e.g. ``OAuthClientCredentials``).
            Mutually exclusive with ``api_key``.
        base_url: Base URL for the TrustModel API. Takes precedence over ``environment``.
        environment: Environment name ('local', 'qa', 'production'). Ignored if ``base_url`` is provided.
            Defaults to 'production'.
        timeout: Request timeout in seconds (default: 60)
        max_retries: Maximum number of retry attempts (default: 3)
        edge_url: Optional TrustModel Edge sidecar URL (e.g.
            ``"http://localhost:8080"`` or
            ``"http://trustmodel-edge.default.svc.cluster.local:8080"``).
            When set, ``client.guardrails.decide()`` calls Edge first and
            falls back to Aurora on transport failure. Reads
            ``TRUSTMODEL_EDGE_URL`` from the environment when this arg is
            not provided. Pass an empty string to explicitly disable Edge.
            Must be an absolute http(s) URL with no credentials, query or
            fragment; ``guardrails.decide()`` raises ``ValidationError``
            otherwise (TRUS-2170).
        fail_mode: Behavior when no transport could be reached.
            ``"closed"`` (default) raises
            :class:`~trustmodel.exceptions.EdgeUnreachableError`.
            ``"open"`` returns a synthetic
            ``Decision(verdict="allow", rule_id="fail_open", ...)``, but
            only for a genuine network outage. An Edge that answered with
            an HTTP error or a malformed reply raises
            :class:`~trustmodel.exceptions.EdgeRefusedError` in both modes.
            Policy enforcement should fail safe by default — flip to
            ``"open"`` only when availability outranks correctness.

    Example:
        >>> import trustmodel
        >>> client = trustmodel.TrustModelClient(api_key="tm-your_key_here")
        >>> client = trustmodel.TrustModelClient(api_key="tm-your_key_here", environment="qa")
        >>> # OAuth 2.1 client-credentials:
        >>> from trustmodel.oauth import OAuthClientCredentials, Scopes
        >>> auth = OAuthClientCredentials(
        ...     client_id="abc", client_secret="shh",
        ...     base_url="https://api.trustmodel.ai",
        ...     scopes=[Scopes.TRUSTSCORE_READ],
        ... )
        >>> client = trustmodel.TrustModelClient(auth=auth)
        >>> # Runtime enforcement against an Edge sidecar (Aurora fallback):
        >>> client = trustmodel.TrustModelClient(
        ...     api_key="tm-your_key_here",
        ...     edge_url="http://localhost:8080",
        ... )
        >>> decision = client.guardrails.decide(
        ...     tool="email.send", args={"to": "x@y.z"},
        ... )
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        environment: str = "production",
        timeout: int = 60,
        max_retries: int = 3,
        user_agent: Optional[str] = None,
        auth: Optional[OAuthClientCredentials] = None,
        edge_url: Optional[str] = None,
        fail_mode: str = "closed",
        organization_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> None:
        # api_key and auth are mutually exclusive. Either / both / neither
        # may be combined with edge_url (the at-least-one check happens
        # below after edge_url is resolved).
        if api_key is not None and auth is not None:
            raise ValidationError("Provide either api_key or auth, not both")

        # Validate api_key when provided. Edge-only and OAuth-only
        # configurations have no api_key to validate.
        if api_key is not None:
            validate_api_key(api_key)

        self._auth = auth
        self._api_key: Optional[str] = api_key

        # Resolve base URL: explicit base_url > auth provider's base_url > environment
        if base_url:
            self._base_url = base_url.rstrip("/")
        elif auth is not None:
            self._base_url = auth.base_url
        else:
            if environment not in ENVIRONMENT_URLS:
                raise ValueError(
                    f"Invalid environment '{environment}'. "
                    f"Must be one of: {', '.join(ENVIRONMENT_URLS)}"
                )
            self._base_url = ENVIRONMENT_URLS[environment]
        self._timeout = timeout

        # Edge URL — explicit arg wins; otherwise consult env var. Empty
        # string is "explicitly disabled" so callers can suppress an
        # env-injected value without unsetting it globally.
        if edge_url is None:
            edge_url = os.environ.get(EDGE_URL_ENV_VAR, "")
        # TRUS-2170: surrounding whitespace (a trailing newline from a mounted
        # secret, say) is trimmed, so a whitespace-only value disables Edge as an
        # empty string does, instead of producing an Edge URL that fails every
        # call. Any other unusable value is reported by guardrails.decide().
        edge_url = edge_url.strip()
        self.edge_url: Optional[str] = edge_url.rstrip("/") if edge_url else None

        if fail_mode not in VALID_FAIL_MODES:
            raise ValueError(
                f"Invalid fail_mode '{fail_mode}'. "
                f"Must be one of: {', '.join(VALID_FAIL_MODES)}"
            )
        self.fail_mode = fail_mode

        # At least one of (api_key, auth, edge_url) must be present,
        # otherwise there is nothing for guardrails.decide() to call.
        # Other endpoints (evaluations, agentic, …) require api_key OR
        # auth, but that's caught at request time by Aurora returning 401.
        # The decide() path needs an earlier signal.
        if self._api_key is None and self._auth is None and not self.edge_url:
            raise ValidationError(
                "TrustModelClient needs api_key, OAuth auth, or edge_url "
                "(or the TRUSTMODEL_EDGE_URL env var)"
            )

        # Set up session with retries
        self._session = requests.Session()

        # Configure retry strategy
        retry_strategy = Retry(
            total=max_retries,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS", "POST"],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)

        # Set default headers. For static API-key auth the Authorization
        # header is set once here; for OAuth it is injected per-request in
        # ``_request`` so the (possibly refreshed) token is always current.
        # Edge-only configurations have api_key=None — the EdgeTransport
        # must not piggyback on a stray Bearer header meant for Aurora.
        self._session.headers.update(
            {
                "Content-Type": "application/json",
                "User-Agent": get_user_agent(user_agent),
                "Accept": "application/json",
                "X-SDK-Version": get_version(),
            }
        )
        if self._api_key is not None:
            self._session.headers["Authorization"] = f"Bearer {self._api_key}"

        # Aurora requires ``X-Organization-ID`` on every request to resolve
        # the caller's org context (post-TRUS-1395 tenant scoping). Prefer
        # the explicit constructor arg; fall back to ``TRUSTMODEL_ORGANIZATION_ID``
        # env var so callers can set it once at process start without
        # threading it through every construction site.
        org_id = organization_id or os.environ.get("TRUSTMODEL_ORGANIZATION_ID")
        self._organization_id: Optional[str] = org_id
        if org_id:
            self._session.headers["X-Organization-ID"] = org_id

        # TRUS-1694 story 6 — one canonical ``agent_id`` for the whole client.
        # Set it once (constructor arg or ``TRUSTMODEL_AGENT_ID`` env, same
        # precedence as ``organization_id``) and every agent-aware call —
        # ``guardrails.decide``, ``agentcert.issue``/``verify``/``certify``,
        # ``agentic.evaluate`` — falls back to it when its per-call ``agent_id``
        # is omitted. Use the SAME string you pass to ``auto_init(agent_id=...)``
        # so telemetry, eval, govern, and cert all resolve to one identity.
        self._agent_id: Optional[str] = agent_id or os.environ.get("TRUSTMODEL_AGENT_ID")

        # Initialize endpoint handlers
        self.models = ModelsEndpoint(self)
        self.evaluations = EvaluationsEndpoint(self)
        self.credits = CreditsEndpoint(self)
        self.config = ConfigEndpoint(self)
        self.batch_jobs = BatchJobsEndpoint(self)
        self.agentic = AgenticEndpoint(self)
        self.galileo = GalileoEndpoint(self)
        self.frameworks = FrameworksEndpoint(self)
        # Runtime guardrails (P4 / v2.3.0). Edge primary with Aurora
        # fallback — see ``client.guardrails.decide()``.
        self.guardrails = GuardrailsEndpoint(self)
        # AgentCert (TRUS-1228): issue + verify certificates for AI agents.
        # issue is org-authenticated (any API key); verify is public.
        self.agentcert = AgentCertEndpoint(self)
        # MCP Scanner (TRUS-847): CRUD over AGT scan reports produced by
        # trustmodel-mcp-server and persisted by the aurora-gateway
        # `mcp_scanner` app. Not gated behind an extra — pure HTTP, no
        # local AGT import needed.
        self.mcp = McpScannerEndpoint(self)

    @property
    def agent_id(self) -> Optional[str]:
        """The client-wide default agent identifier (TRUS-1694 story 6).

        Threaded into ``guardrails.decide``, ``agentcert.issue``/``verify``/
        ``certify`` and ``agentic.evaluate`` whenever their per-call ``agent_id``
        is omitted, so one agent identity flows through govern, cert and eval.
        ``None`` when neither the constructor arg nor ``TRUSTMODEL_AGENT_ID`` was
        set. Match it to ``auto_init(agent_id=...)`` for telemetry consistency.
        """
        return self._agent_id

    @classmethod
    def from_oauth_client_credentials(
        cls,
        client_id: str,
        client_secret: str,
        base_url: str,
        scopes: Optional[list] = None,
        resource: Optional[str] = None,
        timeout: int = 60,
        max_retries: int = 3,
        user_agent: Optional[str] = None,
        organization_id: Optional[str] = None,
        agent_id: Optional[str] = None,
    ) -> TrustModelClient:
        """Build a client authenticated via the OAuth 2.1 client-credentials grant.

        Convenience wrapper around constructing an
        :class:`~trustmodel.oauth.OAuthClientCredentials` provider and
        passing it as ``auth``.

        Args:
            client_id: OAuth client id issued by the TrustModel provider.
            client_secret: OAuth client secret.
            base_url: API root, e.g. ``https://api.trustmodel.ai``.
            scopes: Optional list of requested scopes (see ``Scopes``).
            resource: Optional RFC 8707 resource indicator.
            timeout: Request timeout in seconds.
            max_retries: Maximum number of retry attempts.
            user_agent: Optional custom User-Agent prefix.

        Returns:
            A configured :class:`TrustModelClient`.

        Example:
            >>> from trustmodel import TrustModelClient
            >>> from trustmodel.oauth import Scopes
            >>> client = TrustModelClient.from_oauth_client_credentials(
            ...     client_id="abc",
            ...     client_secret="shh",
            ...     base_url="https://api.trustmodel.ai",
            ...     scopes=[Scopes.TRUSTSCORE_READ, Scopes.EVALUATE_RUN],
            ... )
        """
        auth = OAuthClientCredentials(
            client_id=client_id,
            client_secret=client_secret,
            base_url=base_url,
            scopes=scopes,
            resource=resource,
            timeout=timeout,
        )
        return cls(
            auth=auth,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            user_agent=user_agent,
            organization_id=organization_id,
            agent_id=agent_id,
        )

    def _request(
        self,
        method: str,
        endpoint: str,
        data: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Union[Dict[str, Any], List[Any]]:
        """
        Make an HTTP request to the TrustModel API.

        Args:
            method: HTTP method (GET, POST, etc.)
            endpoint: API endpoint (without base URL)
            data: Request body data
            params: Query parameters

        Returns:
            Response data as dictionary

        Raises:
            Various TrustModelError subclasses based on the error type
        """
        url = urljoin(f"{self._base_url}/", endpoint.lstrip("/"))

        logger.debug(f"Making {method} request to {url}")

        # For OAuth auth, attach a fresh bearer token per request. The
        # provider returns a cached token and only re-fetches near expiry.
        headers: Dict[str, str] = {}
        if self._auth is not None:
            headers["Authorization"] = self._auth.authorization_header()
        # TRUS-1556 P4c: force Accept: application/json on every request
        # so a session-header monkeypatch or middleware can't cause
        # browsable-HTML content negotiation to win. Session default
        # already sets this; this is belt-and-suspenders.
        headers["Accept"] = "application/json"

        try:
            response = self._session.request(
                method=method,
                url=url,
                json=data,
                params=params,
                timeout=self._timeout,
                headers=headers,
            )
        except requests.exceptions.Timeout as e:
            raise TrustModelError("Request timed out") from e
        except requests.exceptions.ConnectionError as e:
            raise TrustModelError("Connection error - please check your internet connection") from e
        except requests.exceptions.RequestException as e:
            raise TrustModelError(f"Request failed: {str(e)}") from e

        return self._handle_response(response)

    def _handle_response(self, response: requests.Response) -> Union[Dict[str, Any], List[Any]]:
        """
        Handle the API response and raise appropriate exceptions for errors.

        Args:
            response: The HTTP response object

        Returns:
            Parsed response data. Endpoints that return JSON objects yield a
            ``dict``; endpoints that return JSON arrays (e.g. paginated list
            endpoints without an envelope, such as ``/api/agent-evaluation/
            frameworks/``) yield a ``list``. The previous ``dict(response_data)``
            coercion silently broke array responses with ``ValueError``.

        Raises:
            Various TrustModelError subclasses based on the error type
        """
        # TRUS-1556 P4c: detect HTML responses (e.g. Django default 404 /
        # 500 error pages, or a browsable-API renderer picked because the
        # session ``Accept`` header got stripped by a middleware). Instead
        # of returning a confusing ``ValueError`` on json.loads, surface a
        # clear APIError so the caller knows the server sent the wrong
        # content-type.
        # ``headers`` may be absent on Mock responses used by tests — guard
        # every step so this diagnostic never masks the real assertion.
        raw_headers = getattr(response, "headers", None) or {}
        try:
            content_type_raw = (
                raw_headers.get("Content-Type") if hasattr(raw_headers, "get") else ""
            )
        except Exception:
            content_type_raw = ""
        content_type = str(content_type_raw or "").lower()
        if content_type.startswith("text/html") or content_type.startswith("application/xhtml"):
            raw_text = getattr(response, "text", "") or ""
            snippet = str(raw_text)[:300] if isinstance(raw_text, (str, bytes)) else ""
            logger.error(
                "trustmodel.client.html_response",
                extra={
                    "status_code": response.status_code,
                    "url": getattr(getattr(response, "request", None), "url", ""),
                    "content_type": content_type,
                },
            )
            raise APIError(
                (
                    "Server returned HTML instead of JSON — the SDK cannot "
                    f"parse this. HTTP {response.status_code}, "
                    f"Content-Type={content_type!r}. First 300 chars: {snippet!r}"
                ),
                status_code=response.status_code,
                response={"content_type": content_type, "snippet": snippet},
                error_code="html_response",
            )

        try:
            response_data = response.json()
        except json.JSONDecodeError:
            response_data = {"detail": response.text or "Unknown error"}

        # Handle successful responses — pass through the shape the server sent.
        if 200 <= response.status_code < 300:
            if isinstance(response_data, list):
                return list(response_data)
            if isinstance(response_data, dict):
                return dict(response_data)
            # Primitives (bare bool / int / str) are rare but valid JSON; wrap
            # in a stable envelope so callers can still `.get(...)` safely.
            return {"data": response_data}

        # Error paths below assume a dict body (server contract for errors).
        # A non-dict error body is degenerate — coerce so downstream .get()
        # calls don't AttributeError before we raise APIError.
        if not isinstance(response_data, dict):
            response_data = {"detail": str(response_data)}

        # Handle error responses
        error_message = response_data.get("detail", f"HTTP {response.status_code}")
        error_code = response_data.get("code")

        # Authentication errors
        if response.status_code == 401:
            raise AuthenticationError(
                "Invalid API key. Please check your API key and try again.", response=response_data
            )

        # Rate limiting
        if response.status_code == 429:
            raise RateLimitError(
                "Rate limit exceeded. Please wait and try again.",
                status_code=response.status_code,
                response=response_data,
                error_code=error_code,
            )

        # Insufficient credits
        if response.status_code == 402 or error_code == "insufficient_credits":
            credits_required = response_data.get("credits_required", 0)
            credits_remaining = response_data.get("credits_remaining", 0)
            raise InsufficientCreditsError(
                error_message,
                credits_required=credits_required,
                credits_remaining=credits_remaining,
                response=response_data,
            )

        # Connection validation failed (BYOK or custom endpoint)
        if error_code == "connection_validation_failed":
            validation_details = response_data.get("validation_details", {})
            raise ConnectionValidationError(
                error_message,
                status_code=response.status_code,
                response=response_data,
                validation_details=validation_details,
            )

        # Other client errors (4xx)
        if 400 <= response.status_code < 500:
            raise APIError(
                error_message,
                status_code=response.status_code,
                response=response_data,
                error_code=error_code,
            )

        # Server errors (5xx)
        if response.status_code >= 500:
            raise APIError(
                f"Server error: {error_message}",
                status_code=response.status_code,
                response=response_data,
                error_code=error_code,
            )

        # Fallback for unexpected status codes
        raise APIError(
            f"Unexpected response: {error_message}",
            status_code=response.status_code,
            response=response_data,
            error_code=error_code,
        )

    # ── public HTTP wrappers ──────────────────────────────────────────────
    #
    # ``_request`` / ``_handle_response`` return ``Union[Dict, List]`` so
    # top-level array bodies (fleet listings, decisions feed) survive
    # deserialization. Every caller of the four wrappers below (see
    # ``endpoints/*.py``) still assumes a dict — they use ``**client.get(...)``
    # or ``.get(field)`` chains — so we keep the wrapper signature as
    # ``Dict[str, Any]`` and cast at this boundary. Endpoints that need
    # array shapes should call ``_request`` directly (or a future
    # ``.get_list()`` helper) instead of round-tripping through here.
    def get(self, endpoint: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Make a GET request. Returns the JSON body as a dict."""
        return cast(Dict[str, Any], self._request("GET", endpoint, params=params))

    def post(self, endpoint: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Make a POST request. Returns the JSON body as a dict."""
        return cast(Dict[str, Any], self._request("POST", endpoint, data=data))

    def put(self, endpoint: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Make a PUT request. Returns the JSON body as a dict."""
        return cast(Dict[str, Any], self._request("PUT", endpoint, data=data))

    def delete(self, endpoint: str) -> Dict[str, Any]:
        """Make a DELETE request. Returns the JSON body as a dict."""
        return cast(Dict[str, Any], self._request("DELETE", endpoint))

    def ping(self) -> bool:
        """
        Validate the API key by calling the ping endpoint.

        Returns:
            True if the API key is valid.

        Raises:
            AuthenticationError: If the API key is invalid.
        """
        self.get("/sdk/v1/ping/")
        return True

    def close(self) -> None:
        """Close the underlying HTTP session."""
        if self._session:
            self._session.close()

    def __enter__(self) -> TrustModelClient:
        """Support for context manager."""
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Support for context manager."""
        self.close()
