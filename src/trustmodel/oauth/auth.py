"""
OAuth 2.1 client support for the TrustModel SDK.

This module provides two ways for an application to obtain TrustModel API
access tokens from the aurora-gateway Connected Apps provider:

* :class:`OAuthClientCredentials` — a non-interactive auth provider for
  server-to-server / machine clients. Hand it to ``TrustModelClient(auth=...)``
  (or use ``TrustModelClient.from_oauth_client_credentials(...)``) and it
  fetches a token from ``/mcp/oauth/token``, caches it, and transparently
  re-fetches once it nears expiry.

* :class:`PKCEAuthorizationCode` — helpers for interactive apps that drive a
  browser through the Authorization Code + PKCE (S256) flow: build the
  ``/mcp/oauth/authorize`` URL, then exchange the returned ``code`` for a
  token (and later ``refresh()`` it).

All token endpoints take ``application/x-www-form-urlencoded`` bodies per
RFC 6749 / RFC 7636. Token fetches go out over a dedicated ``requests``
session so they never carry (or depend on) the caller's existing
``Authorization`` header.

TRUS-1187 — EPIC TRUS-1183 (Connected Apps)
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from typing import Dict, List, Optional
from urllib.parse import urlencode, urljoin

import requests

from ..exceptions import AuthenticationError, TrustModelError
from ..models.oauth import TokenResponse
from .scopes import Scopes

logger = logging.getLogger(__name__)

# Path of the OAuth endpoints on the aurora-gateway Connected Apps provider.
# Served at the API root, e.g. https://api.trustmodel.ai/mcp/oauth/token.
OAUTH_TOKEN_PATH = "/mcp/oauth/token"
OAUTH_AUTHORIZE_PATH = "/mcp/oauth/authorize"

# Re-fetch a client-credentials token this many seconds before it actually
# expires, so an in-flight request never races the expiry boundary.
_EXPIRY_SAFETY_MARGIN_SECONDS = 30

# How long, in seconds, to wait on the token endpoint before giving up.
_TOKEN_REQUEST_TIMEOUT = 30


def _post_token(base_url: str, data: Dict[str, str], timeout: int) -> TokenResponse:
    """POST a form body to the token endpoint and parse the response.

    Args:
        base_url: API root, e.g. ``https://api.trustmodel.ai``.
        data: Form fields (``grant_type`` and grant-specific params).
        timeout: Request timeout in seconds.

    Returns:
        The parsed :class:`TokenResponse`.

    Raises:
        AuthenticationError: If the provider rejects the request (4xx).
        TrustModelError: For network failures or unexpected responses.
    """
    url = urljoin(f"{base_url.rstrip('/')}/", OAUTH_TOKEN_PATH.lstrip("/"))
    try:
        # A bare session — token fetches must not inherit any caller auth.
        response = requests.post(
            url,
            data=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            timeout=timeout,
        )
    except requests.exceptions.Timeout as e:
        raise TrustModelError("OAuth token request timed out") from e
    except requests.exceptions.ConnectionError as e:
        raise TrustModelError(
            "Connection error during OAuth token request - please check your network"
        ) from e
    except requests.exceptions.RequestException as e:
        raise TrustModelError(f"OAuth token request failed: {str(e)}") from e

    try:
        payload = response.json()
    except ValueError:
        payload = {"error": response.text or "unknown_error"}

    # TRUS-2170: valid JSON that is not an object (a list, string, number or
    # null) raised a raw TypeError (2xx) or AttributeError (error status) here,
    # outside the SDK's exception types. A 2xx without a token object is a
    # failed token request; an error status keeps its status as the error.
    if not isinstance(payload, dict):
        if 200 <= response.status_code < 300:
            raise TrustModelError(
                f"OAuth token response is a JSON {type(payload).__name__}, not an object"
            )
        payload = {}

    if 200 <= response.status_code < 300:
        return TokenResponse(**payload)

    # OAuth error responses use ``error`` / ``error_description`` (RFC 6749).
    error = payload.get("error", f"HTTP {response.status_code}")
    description = payload.get("error_description", "")
    message = f"OAuth token request rejected: {error}"
    if description:
        message += f" — {description}"

    if 400 <= response.status_code < 500:
        raise AuthenticationError(message, response=payload)
    raise TrustModelError(message)


class OAuthClientCredentials:
    """Client-credentials auth provider for ``TrustModelClient``.

    Fetches an access token from ``/mcp/oauth/token`` using the
    ``client_credentials`` grant, caches it in memory, and re-fetches
    transparently once it nears expiry. The provider exposes
    :meth:`authorization_header`, which ``TrustModelClient`` calls before
    each request to obtain a fresh ``Authorization`` value.

    Args:
        client_id: OAuth client id issued by the TrustModel provider.
        client_secret: OAuth client secret.
        base_url: API root, e.g. ``https://api.trustmodel.ai``.
        scopes: Optional list of requested scopes (see :class:`Scopes`).
        resource: Optional RFC 8707 resource indicator.
        timeout: Token-request timeout in seconds.

    Example:
        >>> from trustmodel import TrustModelClient
        >>> from trustmodel.oauth import OAuthClientCredentials, Scopes
        >>> auth = OAuthClientCredentials(
        ...     client_id="abc",
        ...     client_secret="shh",
        ...     base_url="https://api.trustmodel.ai",
        ...     scopes=[Scopes.TRUSTSCORE_READ, Scopes.EVALUATE_RUN],
        ... )
        >>> client = TrustModelClient(auth=auth)
    """

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        base_url: str,
        scopes: Optional[List[str]] = None,
        resource: Optional[str] = None,
        timeout: int = _TOKEN_REQUEST_TIMEOUT,
    ) -> None:
        if not client_id:
            raise ValueError("client_id is required")
        if not client_secret:
            raise ValueError("client_secret is required")
        if not base_url:
            raise ValueError("base_url is required")

        self._client_id = client_id
        self._client_secret = client_secret
        self._base_url = base_url.rstrip("/")
        self._scopes = list(scopes) if scopes else []
        self._resource = resource
        self._timeout = timeout

        # Cached token + monotonic expiry timestamp (seconds).
        self._access_token: Optional[str] = None
        self._expires_at: float = 0.0

    @property
    def base_url(self) -> str:
        """API root this provider authenticates against."""
        return self._base_url

    def _is_expired(self) -> bool:
        """True if there is no cached token, or it is within the safety margin."""
        if self._access_token is None:
            return True
        return time.monotonic() >= (self._expires_at - _EXPIRY_SAFETY_MARGIN_SECONDS)

    def _fetch(self) -> None:
        """Fetch a fresh token via the client_credentials grant and cache it."""
        data: Dict[str, str] = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        if self._scopes:
            data["scope"] = Scopes.as_string(self._scopes)
        if self._resource:
            data["resource"] = self._resource

        token = _post_token(self._base_url, data, self._timeout)
        self._access_token = token.access_token
        # Anchor expiry to a monotonic clock so wall-clock changes can't
        # make a live token look expired (or vice-versa).
        self._expires_at = time.monotonic() + token.expires_in
        # Never log the token itself — only its lifetime.
        logger.debug(
            "Fetched client-credentials token (expires_in=%ss, scopes=%s)",
            token.expires_in,
            token.scope or "",
        )

    def get_token(self, force_refresh: bool = False) -> str:
        """Return a valid access token, fetching/refreshing as needed.

        Args:
            force_refresh: Fetch a new token even if the cached one is valid.

        Returns:
            A valid bearer access token.
        """
        if force_refresh or self._is_expired():
            self._fetch()
        assert self._access_token is not None  # _fetch() guarantees this
        return self._access_token

    def authorization_header(self) -> str:
        """Return the ``Authorization`` header value (``Bearer <token>``)."""
        return f"Bearer {self.get_token()}"


class PKCEChallenge:
    """A generated PKCE ``code_verifier`` / ``code_challenge`` pair (S256)."""

    def __init__(self, verifier: str, challenge: str) -> None:
        self.code_verifier = verifier
        self.code_challenge = challenge
        self.code_challenge_method = "S256"


def generate_pkce_pair() -> PKCEChallenge:
    """Generate a PKCE ``code_verifier`` and S256 ``code_challenge``.

    The verifier is a 43–128 char URL-safe string (RFC 7636 §4.1); the
    challenge is the base64url-encoded SHA-256 of the verifier, with
    padding stripped.

    Returns:
        A :class:`PKCEChallenge` carrying both values and the method.
    """
    # 32 random bytes → 43-char base64url string (within the 43..128 range).
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return PKCEChallenge(verifier, challenge)


class PKCEAuthorizationCode:
    """Authorization Code + PKCE (S256) helpers for interactive apps.

    Drives the public-client flow against the TrustModel provider:

    1. :meth:`create_authorization_url` — build the ``/mcp/oauth/authorize``
       URL (and the PKCE pair) to send the user's browser to.
    2. :meth:`exchange_code` — swap the returned ``code`` (plus the
       ``code_verifier``) for a :class:`TokenResponse`.
    3. :meth:`refresh` — exchange a refresh token for a rotated one.

    Args:
        client_id: OAuth public client id (RFC 7591 DCR, no secret).
        base_url: API root, e.g. ``https://api.trustmodel.ai``.
        redirect_uri: The client's registered redirect URI.
        timeout: Token-request timeout in seconds.
    """

    def __init__(
        self,
        client_id: str,
        base_url: str,
        redirect_uri: str,
        timeout: int = _TOKEN_REQUEST_TIMEOUT,
    ) -> None:
        if not client_id:
            raise ValueError("client_id is required")
        if not base_url:
            raise ValueError("base_url is required")
        if not redirect_uri:
            raise ValueError("redirect_uri is required")

        self._client_id = client_id
        self._base_url = base_url.rstrip("/")
        self._redirect_uri = redirect_uri
        self._timeout = timeout

    def create_authorization_url(
        self,
        scopes: Optional[List[str]] = None,
        state: Optional[str] = None,
        resource: Optional[str] = None,
        pkce: Optional[PKCEChallenge] = None,
    ) -> Dict[str, str]:
        """Build the ``/mcp/oauth/authorize`` URL for the browser redirect.

        Args:
            scopes: Optional list of requested scopes (see :class:`Scopes`).
            state: Optional opaque CSRF/state value. A random one is
                generated if not supplied.
            resource: Optional RFC 8707 resource indicator.
            pkce: An existing PKCE pair to reuse. A fresh one is generated
                if not supplied.

        Returns:
            A dict with ``authorization_url``, ``code_verifier``, and
            ``state`` — persist ``code_verifier`` and ``state`` until the
            redirect comes back, then pass ``code_verifier`` to
            :meth:`exchange_code`.
        """
        challenge = pkce or generate_pkce_pair()
        state_value = state or secrets.token_urlsafe(16)

        params: Dict[str, str] = {
            "response_type": "code",
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "code_challenge": challenge.code_challenge,
            "code_challenge_method": challenge.code_challenge_method,
            "state": state_value,
        }
        if scopes:
            params["scope"] = Scopes.as_string(scopes)
        if resource:
            params["resource"] = resource

        base = urljoin(f"{self._base_url}/", OAUTH_AUTHORIZE_PATH.lstrip("/"))
        return {
            "authorization_url": f"{base}?{urlencode(params)}",
            "code_verifier": challenge.code_verifier,
            "state": state_value,
        }

    def exchange_code(
        self,
        code: str,
        code_verifier: str,
        redirect_uri: Optional[str] = None,
    ) -> TokenResponse:
        """Exchange an authorization ``code`` for tokens.

        Args:
            code: The authorization code returned to the redirect URI.
            code_verifier: The PKCE verifier from
                :meth:`create_authorization_url`.
            redirect_uri: Redirect URI to send (defaults to the one this
                helper was constructed with). Must match the authorize call.

        Returns:
            A :class:`TokenResponse` including a ``refresh_token``.
        """
        data: Dict[str, str] = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri or self._redirect_uri,
            "client_id": self._client_id,
        }
        return _post_token(self._base_url, data, self._timeout)

    def refresh(self, refresh_token: str) -> TokenResponse:
        """Exchange a refresh token for a new (rotated) token pair.

        Args:
            refresh_token: The current refresh token.

        Returns:
            A :class:`TokenResponse` with a fresh access token and a
            rotated ``refresh_token``.
        """
        data: Dict[str, str] = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": self._client_id,
        }
        return _post_token(self._base_url, data, self._timeout)


__all__ = [
    "OAuthClientCredentials",
    "PKCEAuthorizationCode",
    "PKCEChallenge",
    "generate_pkce_pair",
]
