"""Tests for the ``trustmodel`` CLI (TRUS-1228).

The client is patched at ``trustmodel.cli.TrustModelClient`` so no network
happens; we assert args → SDK call → output + exit code.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from trustmodel.cli import main
from trustmodel.exceptions import APIError
from trustmodel.models.agentcert import AgentCertificate, AgentCertVerification


def _cert() -> AgentCertificate:
    return AgentCertificate(
        id="cert-1",
        serial="TM-2026-1",
        subject_agent_id="helpbot",
        ans_name="helpbot.cisco.com",
        status="active",
        trust_score_snapshot=0.87,
    )


def _verification(verified=True) -> AgentCertVerification:
    return AgentCertVerification(
        found=True,
        verified=verified,
        status="active" if verified else "revoked",
        agent="helpbot.cisco.com",
        trust_score=0.85,
    )


class TestCertify:
    @patch("trustmodel.cli.TrustModelClient")
    def test_certify_happy_path(self, mock_client_cls, capsys, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-key")
        client = MagicMock()
        client.agentcert.certify.return_value = (_cert(), _verification(True))
        mock_client_cls.return_value = client

        rc = main(
            [
                "certify",
                "helpbot.cisco.com",
                "--evaluation-run-id",
                "12345",
                "--environment",
                "local",
            ]
        )
        assert rc == 0
        kwargs = client.agentcert.certify.call_args[1]
        assert kwargs["ans_name"] == "helpbot.cisco.com"
        assert kwargs["evaluation_run_id"] == 12345
        out = json.loads(capsys.readouterr().out)
        assert out["certificate"]["serial"] == "TM-2026-1"
        assert out["verification"]["verified"] is True

    @patch("trustmodel.cli.TrustModelClient")
    def test_certify_not_verified_exit_1(self, mock_client_cls, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-key")
        client = MagicMock()
        client.agentcert.certify.return_value = (_cert(), _verification(False))
        mock_client_cls.return_value = client
        rc = main(["certify", "helpbot.cisco.com", "--evaluation-run-id", "1"])
        assert rc == 1

    @patch("trustmodel.cli.TrustModelClient")
    def test_verify_only(self, mock_client_cls, capsys, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-key")
        client = MagicMock()
        client.agentcert.verify.return_value = _verification(True)
        mock_client_cls.return_value = client
        rc = main(["certify", "helpbot.cisco.com", "--verify-only"])
        assert rc == 0
        client.agentcert.verify.assert_called_once_with("helpbot.cisco.com")
        out = json.loads(capsys.readouterr().out)
        assert out["verified"] is True

    def test_missing_api_key_exit_2(self, capsys, monkeypatch):
        monkeypatch.delenv("TRUSTMODEL_API_KEY", raising=False)
        rc = main(["certify", "helpbot.cisco.com", "--evaluation-run-id", "1"])
        assert rc == 2
        assert "no API key" in capsys.readouterr().err

    @patch("trustmodel.cli.TrustModelClient")
    def test_missing_eval_run_id_exit_2(self, mock_client_cls, capsys, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-key")
        mock_client_cls.return_value = MagicMock()
        rc = main(["certify", "helpbot.cisco.com"])
        assert rc == 2
        assert "evaluation-run-id" in capsys.readouterr().err

    @patch("trustmodel.cli.TrustModelClient")
    def test_api_error_exit_1(self, mock_client_cls, capsys, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-key")
        client = MagicMock()
        client.agentcert.certify.side_effect = APIError("boom", status_code=400)
        mock_client_cls.return_value = client
        rc = main(["certify", "helpbot.cisco.com", "--evaluation-run-id", "1"])
        assert rc == 1
        assert "error:" in capsys.readouterr().err
