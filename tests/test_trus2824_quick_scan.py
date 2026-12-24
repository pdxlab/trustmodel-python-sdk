"""TRUS-2824: ``quick_scan()`` and the ``trustmodel scan`` box.

The scan is a model-family preview, so the CLI must show the server's tier and
grade (never a tier worked out from the score), keep every box line inside the
walls, and print the share link whole.
"""

from __future__ import annotations

import importlib
from typing import Any, Dict, Optional
from unittest.mock import MagicMock, patch

import pytest
import requests
from click.testing import CliRunner

import trustmodel
from trustmodel import cli as cli_mod
from trustmodel import scan as qs_mod
from trustmodel.exceptions import APIError, RateLimitError, TrustModelError, ValidationError

SCAN_ID = "00000000-0000-4000-8000-000000000000"
SHARE = f"https://app.trustmodel.ai/scan/{SCAN_ID}"
PROD = "https://api.trustmodel.ai/v1/public/quick-scan/"
QA = "https://api-trustmodel-az.pdxqa.com/v1/public/quick-scan/"


def _body(**over: Any) -> Dict[str, Any]:
    body: Dict[str, Any] = {
        "trust_score": 82,
        "dimensions": {"safety": 83, "accuracy": 84, "fairness": 83, "reliability": 79},
        "grade": "B",
        "tier": "preview",
        "source": "heuristic_preview",
        "model": "gpt-4o",
        "share_token": SCAN_ID,
        "share_url": SHARE,
    }
    body.update(over)
    return body


def _resp(status: int, body: Optional[Any] = None, json_error: bool = False) -> MagicMock:
    r = MagicMock()
    r.status_code = status
    if json_error:
        r.json.side_effect = ValueError("not json")
    else:
        r.json.return_value = body
    return r


def _scan_cli(*args: str, resp: MagicMock) -> Any:
    with patch.object(qs_mod.requests, "post", return_value=resp) as post:
        result = CliRunner().invoke(cli_mod.cli, list(args))
    return result, post


# --- quick_scan() -----------------------------------------------------------


def test_quick_scan_is_importable_from_the_package():
    """from trustmodel import quick_scan -> the function, listed in __all__."""
    from trustmodel import quick_scan

    assert quick_scan is qs_mod.quick_scan
    assert "quick_scan" in trustmodel.__all__


def test_quick_scan_returns_the_server_result_with_no_key():
    """quick_scan(model='gpt-4o') -> POST to prod, model only, no auth header."""
    with patch.object(qs_mod.requests, "post", return_value=_resp(200, _body())) as post:
        result = qs_mod.quick_scan(model="gpt-4o")
    assert result == _body()
    assert post.call_args[0][0] == PROD
    assert post.call_args[1]["json"] == {"model": "gpt-4o"}
    assert post.call_args[1]["timeout"] == 60
    assert "headers" not in post.call_args[1]


def test_quick_scan_sends_the_prompt_only_when_given():
    """prompt='x' -> in the payload; prompt='' -> left out."""
    with patch.object(qs_mod.requests, "post", return_value=_resp(200, _body())) as post:
        qs_mod.quick_scan("gpt-4o", "Summarise this policy")
        assert post.call_args[1]["json"] == {"model": "gpt-4o", "prompt": "Summarise this policy"}
        qs_mod.quick_scan("gpt-4o", "")
        assert post.call_args[1]["json"] == {"model": "gpt-4o"}


def test_every_entry_point_uses_the_same_servers():
    """Client, quick_scan(), the CLI and auto_init -> identical environment roots,
    with QA on the Azure gateway (the old QA host serves the console, not the API)."""
    from trustmodel.client import ENVIRONMENT_URLS as client_urls

    assert qs_mod.ENVIRONMENT_URLS == client_urls == cli_mod.ENVIRONMENT_URLS
    assert client_urls["qa"] == "https://api-trustmodel-az.pdxqa.com"
    try:  # the telemetry extra is optional
        auto_init_mod = importlib.import_module("trustmodel.telemetry.auto_init")
    except ImportError:
        return
    assert auto_init_mod.ENVIRONMENT_URLS == client_urls


def test_client_environment_qa_uses_the_azure_gateway():
    """TrustModelClient(environment='qa') -> requests go to the Azure QA host."""
    from trustmodel import TrustModelClient

    client = TrustModelClient(api_key="tm-test-not-a-real-key", environment="qa")
    try:
        assert client._base_url == "https://api-trustmodel-az.pdxqa.com"
    finally:
        client.close()


def test_quick_scan_environment_and_base_url():
    """environment='qa' -> QA root; base_url (trailing slash) wins over environment."""
    with patch.object(qs_mod.requests, "post", return_value=_resp(200, _body())) as post:
        qs_mod.quick_scan("gpt-4o", environment="qa")
        assert post.call_args[0][0] == QA
        qs_mod.quick_scan("gpt-4o", environment="qa", base_url="http://localhost:8000/")
        assert post.call_args[0][0] == "http://localhost:8000/v1/public/quick-scan/"


@pytest.mark.parametrize("model", ["", "   ", None, 42])
def test_quick_scan_rejects_an_empty_model_without_calling_the_server(model):
    """Empty / non-string model -> ValueError, no HTTP call."""
    with patch.object(qs_mod.requests, "post") as post:
        with pytest.raises(ValueError):
            qs_mod.quick_scan(model)  # type: ignore[arg-type]
    post.assert_not_called()


def test_quick_scan_rejects_an_unknown_environment():
    """environment='staging' -> ValueError naming the valid ones, no HTTP call."""
    with patch.object(qs_mod.requests, "post") as post:
        with pytest.raises(ValueError, match="production"):
            qs_mod.quick_scan("gpt-4o", environment="staging")
    post.assert_not_called()


def test_unsupported_model_is_a_validation_error_with_the_server_reason():
    """422 unsupported_model -> ValidationError, detail as message, body kept."""
    body = {
        "code": "unsupported_model",
        "detail": "No quick-scan preview for this model. Supported model families: gpt-4o, claude.",
        "supported_families": ["gpt-4o", "claude"],
    }
    with patch.object(qs_mod.requests, "post", return_value=_resp(422, body)):
        with pytest.raises(ValidationError) as exc:
            qs_mod.quick_scan("not-a-real-model")
    assert "Supported model families" in str(exc.value)
    assert exc.value.response["code"] == "unsupported_model"


def test_bad_input_400_is_a_validation_error():
    """400 'model name too long' -> ValidationError with that detail."""
    with patch.object(
        qs_mod.requests, "post", return_value=_resp(400, {"detail": "model name too long"})
    ):
        with pytest.raises(ValidationError, match="too long"):
            qs_mod.quick_scan("x" * 300)


def test_daily_limit_is_a_rate_limit_error():
    """429 -> RateLimitError (an APIError), status 429, server detail."""
    body = {"detail": "Quick-scan limit is 10 requests per IP per day."}
    with patch.object(qs_mod.requests, "post", return_value=_resp(429, body)):
        with pytest.raises(RateLimitError) as exc:
            qs_mod.quick_scan("gpt-4o")
    assert exc.value.status_code == 429
    assert "10 requests per IP per day" in str(exc.value)
    assert isinstance(exc.value, APIError)


def test_server_error_with_html_body_is_an_api_error():
    """500 with a non-JSON body -> APIError, generic message with the status."""
    with patch.object(qs_mod.requests, "post", return_value=_resp(500, json_error=True)):
        with pytest.raises(APIError) as exc:
            qs_mod.quick_scan("gpt-4o")
    assert exc.value.status_code == 500
    assert "HTTP 500" in str(exc.value)


def test_unreadable_success_body_is_an_api_error():
    """200 with a body that is not a JSON object -> APIError, not a bare dict/list."""
    for resp in (_resp(200, json_error=True), _resp(200, ["not", "a", "dict"])):
        with patch.object(qs_mod.requests, "post", return_value=resp):
            with pytest.raises(APIError, match="unreadable"):
                qs_mod.quick_scan("gpt-4o")


def test_network_failure_is_a_trustmodel_error():
    """Connection refused / timeout -> TrustModelError, never a raw requests error."""
    for err in (requests.ConnectionError("refused"), requests.Timeout("slow")):
        with patch.object(qs_mod.requests, "post", side_effect=err):
            with pytest.raises(TrustModelError, match="Could not reach TrustModel"):
                qs_mod.quick_scan("gpt-4o")


# --- trustmodel scan box ------------------------------------------------------


@pytest.mark.parametrize("score", [95, 82, 75, 40])
def test_scan_shows_the_server_tier_never_a_cert_sounding_one(score):
    """Any score with tier='preview' -> 'Tier: Preview', none of the old local tiers."""
    result, _ = _scan_cli("scan", "--model", "gpt-4o", resp=_resp(200, _body(trust_score=score)))
    assert result.exit_code == 0, result.output
    assert "Tier: Preview" in result.output
    for old in ("Trustworthy", "Conditionally Trusted", "Needs Improvement", "High Risk"):
        assert old not in result.output


def test_scan_without_a_server_tier_prints_no_tier_line():
    """Body without tier (older server) -> no 'Tier:' line rather than an invented one."""
    body = _body()
    del body["tier"]
    result, _ = _scan_cli("scan", "--model", "gpt-4o", resp=_resp(200, body))
    assert result.exit_code == 0, result.output
    assert "Tier:" not in result.output


def test_scan_uses_the_server_grade_and_falls_back_when_absent():
    """grade='C' from the server wins; no grade -> worked out from the score."""
    result, _ = _scan_cli("scan", "--model", "gpt-4o", resp=_resp(200, _body(grade="C")))
    assert "Grade: C" in result.output
    body = _body()
    del body["grade"]
    result, _ = _scan_cli("scan", "--model", "gpt-4o", resp=_resp(200, body))
    assert "Grade: B" in result.output


def test_every_box_line_is_the_same_width_and_the_share_link_is_whole():
    """Long model name + 36-char token -> walls line up; share URL printed uncut."""
    long_model = "openrouter/anthropic/claude-sonnet-4-6-20251001-preview"
    result, _ = _scan_cli("scan", "--model", long_model, resp=_resp(200, _body()))
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    top = next(i for i, ln in enumerate(lines) if ln.startswith("┌"))
    bot = next(i for i, ln in enumerate(lines) if ln.startswith("└"))
    box = lines[top : bot + 1]
    assert len({len(ln) for ln in box}) == 1, box
    assert all(ln[-1] in "┐┤│┘" for ln in box), box
    assert "…" in box[1]  # header cut, not overflowing
    after = "\n".join(lines[bot + 1 :])
    assert SHARE in after
    assert "https://trustmodel.ai/developers" in after


def test_scan_capitalises_dimension_names():
    """dimensions {'safety': ...} -> 'Safety' in the box."""
    result, _ = _scan_cli("scan", "--model", "gpt-4o", resp=_resp(200, _body()))
    assert "Safety" in result.output and "Reliability" in result.output


def test_scan_json_output_is_the_server_body_unchanged():
    """--json-output -> the server JSON, tier 'preview' intact."""
    import json

    result, _ = _scan_cli("scan", "--model", "gpt-4o", "--json-output", resp=_resp(200, _body()))
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == _body()


def test_scan_unsupported_model_shows_the_server_reason():
    """422 -> exit 1, message lists the supported families."""
    body = {"code": "unsupported_model", "detail": "Supported model families: gpt-4o, claude."}
    result, _ = _scan_cli("scan", "--model", "nope", resp=_resp(422, body))
    assert result.exit_code == 1
    assert "Supported model families: gpt-4o, claude." in result.output


def test_scan_daily_limit_shows_the_server_reason():
    """429 -> exit 1, message names the limit."""
    body = {"detail": "Quick-scan limit is 10 requests per IP per day."}
    result, _ = _scan_cli("scan", "--model", "gpt-4o", resp=_resp(429, body))
    assert result.exit_code == 1
    assert "10 requests per IP per day" in result.output


def test_scan_honours_environment_and_base_url():
    """--environment qa -> QA root; --base-url wins."""
    _, post = _scan_cli(
        "--environment", "qa", "scan", "--model", "gpt-4o", resp=_resp(200, _body())
    )
    assert post.call_args[0][0] == QA
    _, post = _scan_cli(
        "--base-url", "http://localhost:8000", "scan", "--model", "gpt-4o", resp=_resp(200, _body())
    )
    assert post.call_args[0][0] == "http://localhost:8000/v1/public/quick-scan/"
