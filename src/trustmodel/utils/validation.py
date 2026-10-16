"""
Input validation utilities.
"""

from __future__ import annotations

import re
from typing import List, Optional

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
