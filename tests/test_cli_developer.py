"""Developer CLI commands (TRUS-2822: 2824 / 2826 / 2835 / 2836 / 2837).

Scenario -> Preconditions -> Steps -> Expected is in each test's docstring.
No network: ``requests`` and ``TrustModelClient`` are mocked. Synthetic data.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner

from trustmodel import cli as cli_mod

KEY = "tm-test-key"
ORG = "00000000-0000-4000-8000-000000000001"
PEM = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """No real credentials file, no ambient key/org."""
    monkeypatch.setattr(cli_mod, "_CREDENTIALS_FILE", tmp_path / ".trustmodel" / "credentials")
    monkeypatch.delenv(cli_mod.API_KEY_ENV_VAR, raising=False)
    monkeypatch.delenv(cli_mod.ORG_ENV_VAR, raising=False)


def _resp(status=200, body=None):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = body or {}
    r.raise_for_status.return_value = None
    return r


def _run(*args):
    return CliRunner().invoke(cli_mod.cli, list(args))


# --- scan -------------------------------------------------------------------


def test_scan_needs_no_account_and_says_it_is_a_preview():
    """No key, no org -> scan --model gpt-4o -> exit 0, preview label, share link."""
    body = {
        "trust_score": 82,
        "dimensions": {"safety": 84, "accuracy": 86, "fairness": 80, "reliability": 78},
        "source": "heuristic_preview",
        "share_url": "https://app.trustmodel.ai/scan/tok",
    }
    with patch.object(cli_mod.requests, "post", return_value=_resp(200, body)) as post:
        result = _run("scan", "--model", "gpt-4o")
    assert result.exit_code == 0, result.output
    assert "Preview" in result.output
    assert "https://app.trustmodel.ai/scan/tok" in result.output
    assert post.call_args[1]["json"] == {"model": "gpt-4o"}


def test_scan_has_no_full_flag():
    """--full needs an endpoint that does not exist -> option is gone -> usage error."""
    assert _run("scan", "--model", "gpt-4o", "--full").exit_code == 2


# --- login ------------------------------------------------------------------


def test_login_not_available_is_a_clear_error_and_saves_nothing():
    """Gateway answers 501 -> login -> non-zero, says use an API key, no file."""
    with patch.object(cli_mod.requests, "get", return_value=_resp(501)):
        result = _run("login")
    assert result.exit_code != 0
    assert "not available yet" in result.output
    assert not cli_mod._credentials_path().exists()


def test_login_saves_key_and_org_with_0600():
    """Approved device code -> login -> key + org saved, file 0600, dir 0700."""
    start = _resp(200, {"device_code": "d", "verification_url": "https://x/cli-auth"})
    poll = _resp(200, {"status": "complete", "api_key": KEY, "organization_id": ORG})
    with patch.object(cli_mod.requests, "get", side_effect=[start, poll]), patch.object(
        cli_mod.time, "sleep"
    ), patch.object(cli_mod.webbrowser, "open"):
        result = _run("login")
    assert result.exit_code == 0, result.output
    path = cli_mod._credentials_path()
    assert cli_mod._read_credentials() == {"api_key": KEY, "organization_id": ORG}
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


# --- org-scoped commands ------------------------------------------------------


def test_register_without_a_key_tells_you_to_log_in():
    """No key anywhere -> agent register -> exit 2, mentions trustmodel login."""
    result = _run("agent", "register", "--name", "bot")
    assert result.exit_code == 2
    assert "trustmodel login" in result.output


def test_register_without_an_org_is_a_clear_error(monkeypatch):
    """Key but no org -> agent register -> exit 2 naming the env var, no API call."""
    monkeypatch.setenv(cli_mod.API_KEY_ENV_VAR, KEY)
    with patch.object(cli_mod, "TrustModelClient") as client_cls:
        result = _run("agent", "register", "--name", "bot")
    assert result.exit_code == 2
    assert cli_mod.ORG_ENV_VAR in result.output
    client_cls.assert_not_called()


def test_register_sends_the_org_and_points_next_steps_at_the_slug(monkeypatch):
    """Key + org -> agent register -> client built with the org; next steps use
    the slug (what status/badge look up), not the ANS-######## handle."""
    monkeypatch.setenv(cli_mod.API_KEY_ENV_VAR, KEY)
    monkeypatch.setenv(cli_mod.ORG_ENV_VAR, ORG)
    with patch.object(cli_mod, "TrustModelClient") as client_cls:
        client_cls.return_value.post.return_value = {
            "slug": "abc.bot",
            "ans_id": "ANS-00000042",
            "registry_url": "https://app.trustmodel.ai/agents/abc.bot",
            "trust_score": None,
        }
        result = _run("agent", "register", "--name", "bot")
    assert result.exit_code == 0, result.output
    assert client_cls.call_args[1]["organization_id"] == ORG
    assert "--agent abc.bot" in result.output
    assert "--agent ANS-00000042" not in result.output
    assert "not yet evaluated" in result.output


def test_org_falls_back_to_the_credentials_file(monkeypatch):
    """Org only in the credentials file -> agent list -> client gets that org."""
    cli_mod._save_credentials(KEY, ORG)
    with patch.object(cli_mod, "TrustModelClient") as client_cls:
        client_cls.return_value.get.return_value = {"agents": []}
        result = _run("agent", "list")
    assert result.exit_code == 0, result.output
    assert client_cls.call_args[1] == {"api_key": KEY, "organization_id": ORG}


# --- cert -----------------------------------------------------------------------


def test_cert_issue_pending_writes_no_pem(monkeypatch):
    """Gateway stub answers pending with cert_pem null -> cert issue -> exit 1,
    no certs/ file."""
    monkeypatch.setenv(cli_mod.API_KEY_ENV_VAR, KEY)
    monkeypatch.setenv(cli_mod.ORG_ENV_VAR, ORG)
    runner = CliRunner()
    with runner.isolated_filesystem(), patch.object(cli_mod, "TrustModelClient") as client_cls:
        client_cls.return_value.post.return_value = {
            "status": "pending",
            "cert_pem": None,
            "detail": "AgentCert issuance via Azure Key Vault is not enabled yet (TRUS-1613).",
        }
        result = runner.invoke(cli_mod.cli, ["cert", "issue", "--agent", "abc.bot"])
        assert result.exit_code == 1
        assert "not enabled yet" in result.output
        assert not Path("certs").exists()


def test_cert_issue_saves_a_real_pem(monkeypatch):
    """A real PEM comes back -> cert issue -> saved to certs/<slug>.pem."""
    monkeypatch.setenv(cli_mod.API_KEY_ENV_VAR, KEY)
    monkeypatch.setenv(cli_mod.ORG_ENV_VAR, ORG)
    runner = CliRunner()
    with runner.isolated_filesystem(), patch.object(cli_mod, "TrustModelClient") as client_cls:
        client_cls.return_value.post.return_value = {"cert_pem": PEM}
        result = runner.invoke(cli_mod.cli, ["cert", "issue", "--agent", "abc.bot"])
        assert result.exit_code == 0, result.output
        assert Path("certs/abc.bot.pem").read_text() == PEM


def test_cert_verify_unknown_agent_exits_1():
    """No cert for the agent (404) -> cert verify -> exit 1, says not found."""
    with patch.object(cli_mod.requests, "get", return_value=_resp(404)) as get:
        result = _run("cert", "verify", "--agent", "abc.bot")
    assert result.exit_code == 1
    assert "No cert found" in result.output
    assert get.call_args[0][0].endswith("/v1/verify/abc.bot/")


# --- badge ------------------------------------------------------------------------


def test_badge_uses_the_url_the_gateway_returns(monkeypatch):
    """Gateway returns badge_url -> badge -> markdown embeds exactly that URL."""
    monkeypatch.setenv(cli_mod.API_KEY_ENV_VAR, KEY)
    monkeypatch.setenv(cli_mod.ORG_ENV_VAR, ORG)
    badge = "https://api.trustmodel.ai/v1/public/badge/abc.bot.svg"
    with patch.object(cli_mod, "TrustModelClient") as client_cls:
        client_cls.return_value.get.return_value = {
            "slug": "abc.bot",
            "badge_url": badge,
            "registry_url": "https://app.trustmodel.ai/agents/abc.bot",
        }
        result = _run("badge", "--agent", "abc.bot")
    assert result.exit_code == 0, result.output
    assert f"[![TrustScore]({badge})](https://app.trustmodel.ai/agents/abc.bot)" in result.output


def test_agent_list_fetches_all_pages(monkeypatch):
    monkeypatch.setenv(cli_mod.API_KEY_ENV_VAR, KEY)
    monkeypatch.setenv(cli_mod.ORG_ENV_VAR, ORG)
    with patch.object(cli_mod, "TrustModelClient") as clients:
        clients.return_value.get.side_effect = [
            {"agents": [{"slug": "first", "ans_id": "ANS-00000001"}], "total": 2},
            {"agents": [{"slug": "second", "ans_id": "ANS-00000002"}], "total": 2},
        ]
        result = _run("agent", "list")
    assert result.exit_code == 0, result.output
    assert "first" in result.output and "second" in result.output
    assert clients.return_value.get.call_args_list[1].kwargs["params"]["offset"] == 1


def test_qa_org_commands_use_qa(monkeypatch):
    monkeypatch.setenv(cli_mod.API_KEY_ENV_VAR, KEY)
    monkeypatch.setenv(cli_mod.ORG_ENV_VAR, ORG)
    with patch.object(cli_mod, "TrustModelClient") as clients:
        clients.return_value.get.return_value = {"agents": []}
        result = _run("--environment", "qa", "agent", "list")
    assert result.exit_code == 0, result.output
    assert clients.call_args.kwargs["base_url"] == cli_mod.ENVIRONMENT_URLS["qa"]


def test_explicit_root_overrides_environment_for_scan():
    with patch.object(
        cli_mod.requests, "post", return_value=_resp(200, {"trust_score": 0})
    ) as post:
        result = _run(
            "--environment",
            "qa",
            "--base-url",
            "http://localhost:8123/",
            "scan",
            "--model",
            "test",
            "--json-output",
        )
    assert result.exit_code == 0, result.output
    assert post.call_args.args[0] == "http://localhost:8123/v1/public/quick-scan/"


def test_qa_login_and_verify_use_qa():
    with patch.object(cli_mod.requests, "get", return_value=_resp(501)) as get:
        _run("--environment", "qa", "login")
        assert get.call_args.args[0].startswith(cli_mod.ENVIRONMENT_URLS["qa"])
    with patch.object(cli_mod.requests, "get", return_value=_resp(404)) as get:
        _run("--environment", "qa", "cert", "verify", "--agent", "agent.test")
        assert get.call_args.args[0].startswith(cli_mod.ENVIRONMENT_URLS["qa"])
