"""
Tests for the AgentCert endpoint and the ``trustmodel certify`` CLI.

All tests mock HTTP calls to the AgentCert APIs.

TRUS-1248
"""

from unittest.mock import patch

import pytest

import trustmodel
from trustmodel.cli import main as cli_main
from trustmodel.endpoints.agentcert import AgentCertEndpoint
from trustmodel.models.agentcert import AgentCertificate, AgentCertVerification


class TestAgentCertEndpoint:
    """Test the AgentCertEndpoint class."""

    @pytest.fixture
    def client(self):
        return trustmodel.TrustModelClient(api_key="tm-test-key")

    @pytest.fixture
    def mock_cert_response(self):
        return {
            "cert_id": "tmc-001",
            "agent": "acme.support-bot.ans",
            "trust_score": 87.5,
            "status": "active",
            "format": "w3c-vc",
            "evaluation_id": "eval-123",
            "org_id": "org-9",
            "issued_at": "2026-06-15T12:00:00Z",
            "expires_at": "2026-12-15T12:00:00Z",
            "issuer": "TrustModel AgentCert Intermediate CA",
            "credential": {"type": ["VerifiableCredential", "AgentCert"]},
            "transparency_log_url": "https://trustmodel.ai/leaderboard/tmc-001",
        }

    @pytest.fixture
    def mock_verify_response(self):
        return {
            "agent": "acme.support-bot.ans",
            "verified": True,
            "cert_id": "tmc-001",
            "status": "active",
            "signature_valid": True,
            "revoked": False,
            "trust_score": 87.5,
            "reasons": [],
            "checked_at": "2026-06-15T12:01:00Z",
        }

    # ------------------------------------------------------------------ #
    # Client integration
    # ------------------------------------------------------------------ #

    def test_agentcert_endpoint_on_client(self, client):
        assert hasattr(client, "agentcert")
        assert isinstance(client.agentcert, AgentCertEndpoint)

    # ------------------------------------------------------------------ #
    # issue()
    # ------------------------------------------------------------------ #

    def test_issue_with_evaluation_id(self, client, mock_cert_response):
        with patch.object(client, "post", return_value=mock_cert_response) as mock_post:
            cert = client.agentcert.issue(
                agent="acme.support-bot.ans",
                evaluation_id="eval-123",
            )

            mock_post.assert_called_once_with(
                "/sdk/v1/agentcert/issue/",
                data={
                    "agent": "acme.support-bot.ans",
                    "format": "w3c-vc",
                    "evaluation_id": "eval-123",
                },
            )
            assert isinstance(cert, AgentCertificate)
            assert cert.cert_id == "tmc-001"
            assert cert.status == "active"
            assert cert.trust_score == 87.5
            assert cert.format == "w3c-vc"

    def test_issue_with_trust_score(self, client, mock_cert_response):
        with patch.object(client, "post", return_value=mock_cert_response) as mock_post:
            client.agentcert.issue(agent="acme.support-bot.ans", trust_score=87.5)

            call_data = mock_post.call_args[1]["data"]
            assert call_data["trust_score"] == 87.5
            assert "evaluation_id" not in call_data

    def test_issue_with_all_params(self, client, mock_cert_response):
        with patch.object(client, "post", return_value=mock_cert_response) as mock_post:
            client.agentcert.issue(
                agent="acme.support-bot.ans",
                evaluation_id="eval-123",
                org_id="org-9",
                cert_format="x509",
                expires_in_days=90,
                metadata={"correlation_id": "abc"},
            )

            call_data = mock_post.call_args[1]["data"]
            assert call_data["format"] == "x509"
            assert call_data["org_id"] == "org-9"
            assert call_data["expires_in_days"] == 90
            assert call_data["metadata"] == {"correlation_id": "abc"}

    def test_issue_requires_source(self, client):
        with pytest.raises(ValueError, match="Either evaluation_id or trust_score"):
            client.agentcert.issue(agent="acme.support-bot.ans")

    # ------------------------------------------------------------------ #
    # verify()
    # ------------------------------------------------------------------ #

    def test_verify(self, client, mock_verify_response):
        with patch.object(client, "get", return_value=mock_verify_response) as mock_get:
            result = client.agentcert.verify("acme.support-bot.ans")

            mock_get.assert_called_once_with("/v1/verify/acme.support-bot.ans")
            assert isinstance(result, AgentCertVerification)
            assert result.verified is True
            assert result.cert_id == "tmc-001"
            assert result.signature_valid is True
            assert result.trust_score == 87.5

    def test_verify_failed(self, client):
        with patch.object(
            client,
            "get",
            return_value={
                "agent": "stale.bot.ans",
                "verified": False,
                "status": "revoked",
                "revoked": True,
                "reasons": ["cert revoked on telemetry drift"],
            },
        ):
            result = client.agentcert.verify("stale.bot.ans")
            assert result.verified is False
            assert result.revoked is True
            assert "cert revoked on telemetry drift" in result.reasons

    # ------------------------------------------------------------------ #
    # certify()
    # ------------------------------------------------------------------ #

    def test_certify_flow(self, client, mock_cert_response, mock_verify_response):
        with patch.object(
            client, "post", return_value=mock_cert_response
        ) as mock_post, patch.object(client, "get", return_value=mock_verify_response) as mock_get:
            cert, verification = client.agentcert.certify(
                agent="acme.support-bot.ans",
                evaluation_id="eval-123",
            )

            mock_post.assert_called_once_with(
                "/sdk/v1/agentcert/issue/",
                data={
                    "agent": "acme.support-bot.ans",
                    "format": "w3c-vc",
                    "evaluation_id": "eval-123",
                },
            )
            mock_get.assert_called_once_with("/v1/verify/acme.support-bot.ans")
            assert isinstance(cert, AgentCertificate)
            assert isinstance(verification, AgentCertVerification)
            assert cert.cert_id == "tmc-001"
            assert verification.verified is True


class TestCertifyCLI:
    """Test the ``trustmodel certify`` CLI command."""

    def test_certify_command(self, capsys):
        cert = AgentCertificate(
            cert_id="tmc-001",
            agent="acme.support-bot.ans",
            status="active",
            format="w3c-vc",
        )
        verification = AgentCertVerification(agent="acme.support-bot.ans", verified=True)

        with patch.object(
            AgentCertEndpoint, "certify", return_value=(cert, verification)
        ) as mock_certify:
            rc = cli_main(
                [
                    "certify",
                    "acme.support-bot.ans",
                    "--evaluation-id",
                    "eval-123",
                    "--api-key",
                    "tm-test-key",
                ]
            )

            assert rc == 0
            assert mock_certify.call_args[1]["agent"] == "acme.support-bot.ans"
            assert mock_certify.call_args[1]["evaluation_id"] == "eval-123"
            out = capsys.readouterr().out
            assert "tmc-001" in out
            assert "certificate" in out

    def test_certify_verify_only(self, capsys):
        verification = AgentCertVerification(agent="acme.support-bot.ans", verified=True)
        with patch.object(AgentCertEndpoint, "verify", return_value=verification) as mock_verify:
            rc = cli_main(
                ["certify", "acme.support-bot.ans", "--verify-only", "--api-key", "tm-test-key"]
            )

            assert rc == 0
            mock_verify.assert_called_once_with("acme.support-bot.ans")

    def test_certify_failed_verification_returns_nonzero(self):
        verification = AgentCertVerification(agent="bad.bot.ans", verified=False)
        with patch.object(AgentCertEndpoint, "verify", return_value=verification):
            rc = cli_main(["certify", "bad.bot.ans", "--verify-only", "--api-key", "tm-test-key"])
            assert rc == 1

    def test_certify_requires_api_key(self, monkeypatch):
        monkeypatch.delenv("TRUSTMODEL_API_KEY", raising=False)
        with pytest.raises(SystemExit):
            cli_main(["certify", "acme.support-bot.ans", "--evaluation-id", "eval-123"])

    def test_certify_requires_source_without_verify_only(self, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-test-key")
        with pytest.raises(SystemExit):
            cli_main(["certify", "acme.support-bot.ans"])
