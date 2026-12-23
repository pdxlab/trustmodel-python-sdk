"""``quick_scan()`` — the zero-account preview score, from Python.

Usage::

    from trustmodel import quick_scan

    result = quick_scan(model="gpt-4o")
    result["trust_score"], result["share_url"]

Same public endpoint as ``trustmodel scan`` (``POST /v1/public/quick-scan/``):
no API key, rate-limited per IP by the server. The result is a model-family
heuristic preview (``tier == "preview"``), not an evaluation. TRUS-2824.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import requests

from .exceptions import APIError, RateLimitError, TrustModelError, ValidationError

QUICK_SCAN_PATH = "/v1/public/quick-scan/"

# The same roots as ``trustmodel scan`` (``cli.ENVIRONMENT_URLS``), so the
# function and the command hit the same server. QA is the Azure gateway, which
# serves this endpoint; ``client.ENVIRONMENT_URLS`` still names the older QA
# host. A test keeps this in step with the CLI.
ENVIRONMENT_URLS = {
    "local": "http://localhost:8000",
    "qa": "https://api-trustmodel-az.pdxqa.com",
    "production": "https://api.trustmodel.ai",
}


def quick_scan(
    model: str,
    prompt: Optional[str] = None,
    *,
    environment: str = "production",
    base_url: Optional[str] = None,
    timeout: float = 60,
) -> Dict[str, Any]:
    """Return a preview TrustScore for ``model``. No account needed.

    Args:
        model: Model name, e.g. ``"gpt-4o"`` or ``"claude-sonnet-4-6"``.
        prompt: Optional prompt, sent with the scan.
        environment: One of ``'local'``, ``'qa'``, ``'production'``.
        base_url: Explicit API root; overrides ``environment``.
        timeout: Seconds to wait for the server.

    Returns:
        The server's result: ``trust_score``, ``grade``, ``tier``
        (``"preview"``), ``dimensions``, ``share_url`` and the rest.

    Raises:
        ValueError: ``model`` is empty, or ``environment`` is unknown.
        ValidationError: The server refused the input, e.g. a model it has no
            preview for (``error.response["code"] == "unsupported_model"``).
        RateLimitError: The daily quick-scan limit for this IP is used up.
        APIError: Any other error answer from the server.
        TrustModelError: The server could not be reached.
    """
    if not isinstance(model, str) or not model.strip():
        raise ValueError("quick_scan() requires a non-empty model name.")
    if base_url:
        root = base_url.rstrip("/")
    elif environment in ENVIRONMENT_URLS:
        root = ENVIRONMENT_URLS[environment]
    else:
        raise ValueError(
            f"Invalid environment '{environment}'. Must be one of: {', '.join(ENVIRONMENT_URLS)}"
        )

    payload: Dict[str, Any] = {"model": model}
    if prompt:
        payload["prompt"] = prompt

    try:
        resp = requests.post(root + QUICK_SCAN_PATH, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise TrustModelError(f"Could not reach TrustModel: {exc}") from exc

    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        body = {}

    if resp.status_code == 200:
        if not body:
            raise APIError("Quick scan returned an unreadable response.", resp.status_code)
        return body

    detail = str(body.get("detail") or f"Quick scan failed (HTTP {resp.status_code}).")
    if resp.status_code == 429:
        raise RateLimitError(detail, resp.status_code, body)
    if resp.status_code in (400, 422):
        raise ValidationError(detail, body)
    raise APIError(detail, resp.status_code, body, body.get("code"))
