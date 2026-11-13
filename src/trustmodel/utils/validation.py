"""
Input validation utilities.
"""

from __future__ import annotations

import re
from typing import List, Optional
from urllib.parse import urlsplit

from ..exceptions import ValidationError


def validate_api_key(api_key: str) -> None:
    """
    Validate API key format.

    Args:
        api_key: The API key to validate

    Raises:
        ValidationError: If the API key format is invalid
    """
    if not api_key:
        raise ValidationError("API key cannot be empty")

    if not api_key.startswith("tm-"):
        raise ValidationError("API key must start with 'tm-'")

    if len(api_key) < 10:
        raise ValidationError("API key is too short")


def validate_model_identifier(model_identifier: str) -> None:
    """
    Validate model identifier format.

    Args:
        model_identifier: The model identifier to validate

    Raises:
        ValidationError: If the model identifier format is invalid
    """
    if not model_identifier:
        raise ValidationError("Model identifier cannot be empty")

    if not re.match(r"^[a-zA-Z0-9._-]+$", model_identifier):
        raise ValidationError(
            "Model identifier can only contain letters, numbers, dots, underscores, and hyphens"
        )


def validate_categories(categories: Optional[List]) -> None:
    """
    Validate evaluation categories.

    Args:
        categories: List of category names

    Raises:
        ValidationError: If categories are invalid
    """
    if categories is not None:
        if not isinstance(categories, list):
            raise ValidationError("Categories must be a list")

        if len(categories) == 0:
            raise ValidationError("Categories list cannot be empty")

        for category in categories:
            if not isinstance(category, str):
                raise ValidationError("All categories must be strings")

            if not category.strip():
                raise ValidationError("Category names cannot be empty")


# Django's ``<slug:slug>`` path converter — the only shape the server routes
# accept. ASCII-only: ``\w`` / ``str.isalnum`` would admit Unicode letters.
_SLUG_RE = re.compile(r"[-a-zA-Z0-9_]+")


def validate_slug(slug: object) -> str:
    """
    Validate a slug before it is placed in a URL path (TRUS-2342).

    An unchecked slug can redirect the request: ``urljoin`` resolves ``..``,
    and ``/``, ``?`` or ``#`` add path segments, a query or a fragment. The
    rejected value is deliberately not repeated in the message.

    Args:
        slug: The slug to validate

    Returns:
        The slug, unchanged

    Raises:
        ValidationError: If the slug is not a non-empty string of ASCII
            letters, digits, hyphens and underscores
    """
    # ``fullmatch``, not ``match`` with ``$``: ``$`` also matches before a
    # trailing newline.
    if not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug):
        raise ValidationError(
            "Slug must be non-empty and contain only letters, numbers, underscores, and hyphens"
        )
    return slug


_EDGE_URL_MESSAGE = (
    "edge_url (or TRUSTMODEL_EDGE_URL) must be an absolute http(s) URL with no "
    "credentials, query, fragment or whitespace, e.g. http://trustmodel-edge:8080"
)


def validate_edge_url(edge_url: object) -> None:
    """
    Validate the Edge sidecar URL before ``guardrails.decide()`` uses it (TRUS-2170).

    A URL that cannot be requested as-is (no scheme, a typo, an unparseable
    port) failed every call before any I/O, and under ``fail_mode="open"``
    each failure became an allow: one configuration value disabled the
    guardrail for a whole deployment. Credentials in the URL would make
    ``requests`` send Basic auth in place of the Edge Bearer token, and a
    query or fragment would make ``{edge_url}/v1/decide`` hit the wrong
    path. Same rule as the Node SDK's ``resolveEdgeUrl``.

    Called from ``decide()``, not the client constructor, so an Edge setting
    cannot break evaluations, credits or the CLI. The rejected value is
    deliberately not repeated in the message: it can carry credentials.

    Raises:
        ValidationError: If the URL is not usable as described above.
    """
    if not isinstance(edge_url, str) or any(ch.isspace() for ch in edge_url):
        raise ValidationError(_EDGE_URL_MESSAGE)
    try:
        parts = urlsplit(edge_url)
        parts.port  # noqa: B018 - raises ValueError for a non-numeric or out-of-range port
    except ValueError:
        raise ValidationError(_EDGE_URL_MESSAGE) from None
    if (
        parts.scheme.lower() not in ("http", "https")
        or not parts.hostname
        or "@" in parts.netloc
        or "?" in edge_url
        or "#" in edge_url
    ):
        raise ValidationError(_EDGE_URL_MESSAGE)


_DEFAULT_PORTS = {"http": 80, "https": 443}


def same_origin(url_a: object, url_b: object) -> bool:
    """True when both are http(s) URLs with the same scheme, host and port (TRUS-2170).

    Used to decide whether an OAuth bearer may be sent to a URL: a token goes
    only to the origin that issued it. Default ports are normalized
    (``https://h`` equals ``https://h:443``); paths are ignored. Anything
    unparseable is not the same origin.
    """
    if not isinstance(url_a, str) or not isinstance(url_b, str):
        return False
    try:
        a, b = urlsplit(url_a), urlsplit(url_b)
        port_a = a.port or _DEFAULT_PORTS.get(a.scheme.lower())
        port_b = b.port or _DEFAULT_PORTS.get(b.scheme.lower())
    except ValueError:
        return False
    if not a.hostname or not b.hostname or a.scheme.lower() not in _DEFAULT_PORTS:
        return False
    return (a.scheme.lower(), a.hostname.lower(), port_a) == (
        b.scheme.lower(),
        b.hostname.lower(),
        port_b,
    )
