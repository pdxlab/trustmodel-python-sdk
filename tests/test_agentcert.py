"""Tests for the AgentCert endpoint (TRUS-1228).

Client mocked (MagicMock) — no network. Shapes mirror the deployed gateway
mock views (agentcert/views_mock.py). Covers issue, verify (200/404),
and the certify convenience flow.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import trustmodel
from trustmodel.endpoints.agentcert import AgentCertEndpoint
from trustmodel.exceptions import APIError
from trustmodel.models.agentcert import AgentCertificate, AgentCertVerification


def _cert(**overrides):
    base = {
        "id": "550e8400-e29b-41d4-a716-446655440000",
        "serial": "TM-2026-0000000000000142",
        "subject_agent_id": "helpbot",
        "ans_name": "helpbot.cisco.com",
        "organization": "bc19d9fb-1609-4251-ac07-208de78578ca",
        "issuer_name": "TrustModel Root CA",
        "trust_score_snapshot": 87.0,
        "dimension_scores": {"safety": 92.0, "fairness": 85.0},
        "status": "active",
        "validation_level": "DV",
        "issued_at": "2026-06-16T09:30:00Z",
        "expires_at": "2026-09-13T09:30:00Z",
        "revoked_at": None,
        "revocation_reason": None,
        "vc_jsonld": {"type": ["VerifiableCredential", "AgentCertCredential"]},
        "x509_pem": "-----BEGIN CERTIFICATE-----\n...",
    }
    base.update(overrides)
    return base


def _verify_ok(**overrides):
    base = {
        "found": True,
        "verified": True,
        "status": "active",
        "signature_valid": True,
        "serial": "TM-2026-0000000000000142",
        "agent": "helpbot.cisco.com",
        "ans_name": "helpbot.cisco.com",
        "subject_agent_id": "helpbot",
        "trust_score": 85.0,
        "trust_score_snapshot": 87.0,
        "dimension_scores": {"safety": 92.0, "fairness": 85.0},
        "issued_at": "2026-06-16T09:30:00Z",
        "expires_at": "2026-09-13T09:30:00Z",
        "revocation_reason": None,
        "liveness": {
            "is_live": True,
            "fresh": True,
            "last_seen_at": "2026-06-16T17:42:00Z",
            "freshness_window_hours": 24,
        },
        "continuous": True,
    }
    base.update(overrides)
    return base


class TestEndpointWiring:
    def test_client_exposes_agentcert(self):
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert isinstance(client.agentcert, AgentCertEndpoint)


class TestIssue:
    def test_issue_posts_expected_payload(self):
        client = MagicMock()
        client.post.return_value = _cert()
        endpoint = AgentCertEndpoint(client)

        cert = endpoint.issue(
            ans_name="helpbot.cisco.com",
            evaluation_run_id=12345,
            subject_agent_id="helpbot",
            validity_days=90,
        )

        args, kwargs = client.post.call_args[0], client.post.call_args[1]
        assert args[0] == "/sdk/v1/agentcert/issue/"
        sent = kwargs["data"]
        assert sent["evaluation_run_id"] == 12345
        assert sent["ans_name"] == "helpbot.cisco.com"
        assert sent["subject_agent_id"] == "helpbot"
        assert sent["validity_days"] == 90

        assert isinstance(cert, AgentCertificate)
        assert cert.id == "550e8400-e29b-41d4-a716-446655440000"
        assert cert.serial == "TM-2026-0000000000000142"
        assert cert.trust_score_snapshot == 87.0
        assert cert.dimension_scores["safety"] == 92.0
        assert cert.status == "active"
        assert cert.validation_level == "DV"
        assert cert.vc_jsonld["type"] == ["VerifiableCredential", "AgentCertCredential"]

    def test_issue_omits_optionals_when_absent(self):
        client = MagicMock()
        client.post.return_value = _cert()
        endpoint = AgentCertEndpoint(client)
        endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        sent = client.post.call_args[1]["data"]
        assert set(sent.keys()) == {"evaluation_run_id", "ans_name"}

    def test_issue_requires_ans_name(self):
        endpoint = AgentCertEndpoint(MagicMock())
        with pytest.raises(ValueError):
            endpoint.issue(ans_name="", evaluation_run_id=1)


class TestVerify:
    def test_verify_active(self):
        client = MagicMock()
        client.get.return_value = _verify_ok()
        endpoint = AgentCertEndpoint(client)

        result = endpoint.verify("helpbot.cisco.com")
        client.get.assert_called_once_with("/v1/verify/helpbot.cisco.com/")
        assert isinstance(result, AgentCertVerification)
        assert result.found is True
        assert result.verified is True
        assert result.trust_score == 85.0
        assert result.liveness.is_live is True
        assert result.continuous is True

    def test_verify_revoked_is_200_not_an_error(self):
        # Revoked cert now returns HTTP 200 (not 410) with verified=False.
        client = MagicMock()
        client.get.return_value = _verify_ok(
            verified=False, status="revoked", revocation_reason="drift", trust_score=42.0
        )
        endpoint = AgentCertEndpoint(client)
        result = endpoint.verify("helpbot.cisco.com")
        assert result.verified is False
        assert result.status == "revoked"
        assert result.revocation_reason == "drift"

    def test_verify_404_becomes_found_false(self):
        client = MagicMock()
        client.get.side_effect = APIError(
            "not found",
            status_code=404,
            response={"found": False, "verified": False, "reason": "no_certificate", "agent": "x"},
        )
        endpoint = AgentCertEndpoint(client)
        result = endpoint.verify("x")
        assert isinstance(result, AgentCertVerification)
        assert result.found is False
        assert result.verified is False
        assert result.reason == "no_certificate"

    def test_verify_other_error_propagates(self):
        client = MagicMock()
        client.get.side_effect = APIError("rate limited", status_code=429, response={})
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(APIError) as exc:
            endpoint.verify("x")
        assert exc.value.status_code == 429

    def test_verify_requires_agent(self):
        endpoint = AgentCertEndpoint(MagicMock())
        with pytest.raises(ValueError):
            endpoint.verify("")


class TestCertify:
    def test_certify_issues_then_verifies(self):
        client = MagicMock()
        client.post.return_value = _cert()
        client.get.return_value = _verify_ok()
        endpoint = AgentCertEndpoint(client)

        cert, verification = endpoint.certify(ans_name="helpbot.cisco.com", evaluation_run_id=12345)
        assert isinstance(cert, AgentCertificate)
        assert isinstance(verification, AgentCertVerification)
        # verify uses subject_agent_id from the issued cert
        client.get.assert_called_once_with("/v1/verify/helpbot/")
        assert verification.verified is True
