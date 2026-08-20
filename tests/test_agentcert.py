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
from trustmodel.exceptions import (
    AgentCertInvalidRunTypeError,
    AgentCertRunNotCompletedError,
    APIError,
    EvaluationNotFoundError,
)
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
        client.agent_id = None  # model the real client default (no fallback)
        client.post.return_value = _cert()
        endpoint = AgentCertEndpoint(client)
        endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        sent = client.post.call_args[1]["data"]
        assert set(sent.keys()) == {"evaluation_run_id", "ans_name"}

    def test_issue_requires_ans_name(self):
        endpoint = AgentCertEndpoint(MagicMock())
        with pytest.raises(ValueError):
            endpoint.issue(ans_name="", evaluation_run_id=1)

    def test_issue_falls_back_to_client_default_agent_id(self):
        # TRUS-1694 story 6 — omitting subject_agent_id uses the client default.
        client = MagicMock()
        client.agent_id = "sophia-agent"
        client.post.return_value = _cert()
        AgentCertEndpoint(client).issue(ans_name="a.b", evaluation_run_id=1)
        assert client.post.call_args[1]["data"]["subject_agent_id"] == "sophia-agent"

    def test_issue_per_call_agent_id_overrides_client_default(self):
        client = MagicMock()
        client.agent_id = "sophia-agent"
        client.post.return_value = _cert()
        AgentCertEndpoint(client).issue(
            ans_name="a.b", evaluation_run_id=1, subject_agent_id="explicit"
        )
        assert client.post.call_args[1]["data"]["subject_agent_id"] == "explicit"


class TestIssueValidationLevel:
    """TRUS-1673 — ``validation_level`` kwarg on ``agentcert.issue()``.

    Optional; omitting keeps the wire body byte-identical to pre-1673 so
    existing callers get DV (the backend default) unchanged. When set to
    ``"OV"`` the kwarg lands in the POST body for the BE gate to
    authorize.
    """

    def test_issue_omits_validation_level_when_not_supplied(self):
        client = MagicMock()
        client.post.return_value = _cert()
        endpoint = AgentCertEndpoint(client)

        endpoint.issue(ans_name="helpbot.cisco.com", evaluation_run_id=1)

        sent = client.post.call_args[1]["data"]
        assert "validation_level" not in sent, (
            "Omitting validation_level must NOT put it on the wire — "
            "otherwise pre-1673 callers see a non-byte-identical body."
        )

    def test_issue_sends_ov_when_requested(self):
        client = MagicMock()
        client.post.return_value = _cert()
        endpoint = AgentCertEndpoint(client)

        endpoint.issue(
            ans_name="helpbot.cisco.com",
            evaluation_run_id=1,
            validation_level="OV",
        )

        sent = client.post.call_args[1]["data"]
        assert sent["validation_level"] == "OV"

    def test_issue_sends_dv_when_explicitly_requested(self):
        """Explicit ``DV`` still travels — some callers may want to be
        explicit rather than rely on the BE default."""
        client = MagicMock()
        client.post.return_value = _cert()
        endpoint = AgentCertEndpoint(client)

        endpoint.issue(
            ans_name="helpbot.cisco.com",
            evaluation_run_id=1,
            validation_level="DV",
        )

        sent = client.post.call_args[1]["data"]
        assert sent["validation_level"] == "DV"


class TestIssueOVGateErrorRouting:
    """TRUS-1673 — the three OV-gate 4xx/5xx codes emitted by the BE flow
    through as ``APIError`` with ``error_code`` preserved. No typed subclass
    for these codes today (unlike the run-type gate in TRUS-1643) because
    the FE-facing branch is a toast, not a typed exception path.
    """

    def _raise_apierror(self, *, code, response, status=403, message="denied"):
        return APIError(message, status_code=status, response=response, error_code=code)

    def test_unentitled_for_ov_propagates_error_code(self):
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code="unentitled_for_ov",
            response={
                "error": "Your organization's plan doesn't include OV",
                "code": "unentitled_for_ov",
                "validation_level": ["Your organization's plan doesn't include OV"],
            },
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(APIError) as exc:
            endpoint.issue(
                ans_name="acme.bot",
                evaluation_run_id=1,
                validation_level="OV",
            )
        assert exc.value.error_code == "unentitled_for_ov"
        assert exc.value.status_code == 403

    def test_validation_required_propagates_error_code(self):
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code="validation_required",
            response={
                "error": "This ANS name is not organization-validated",
                "code": "validation_required",
            },
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(APIError) as exc:
            endpoint.issue(
                ans_name="acme.bot",
                evaluation_run_id=1,
                validation_level="OV",
            )
        assert exc.value.error_code == "validation_required"

    def test_assurance_lookup_failed_propagates_as_502(self):
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code="assurance_lookup_failed",
            response={
                "error": "Could not verify org validation with ANS registry",
                "code": "assurance_lookup_failed",
            },
            status=502,
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(APIError) as exc:
            endpoint.issue(
                ans_name="acme.bot",
                evaluation_run_id=1,
                validation_level="OV",
            )
        assert exc.value.error_code == "assurance_lookup_failed"
        assert exc.value.status_code == 502


class TestIssueMintErrorRouting:
    """TRUS-1643 — stable mint 400 codes route to typed exceptions.

    The gateway emits both a legacy flat ``code`` string and, from the
    DRF serializer path, a flattened ``{"field": [...], "code": [...]}``.
    Both shapes are covered here.
    """

    def _raise_apierror(self, *, code, response, status=400, message="bad request"):
        # error_code is what the client-side ``_handle_response`` extracts
        # from ``response_data["code"]`` — could be str OR list, depending
        # on whether the body came from the legacy handler or the DRF
        # serializer path. Mirror both.
        return APIError(message, status_code=status, response=response, error_code=code)

    def test_invalid_run_type_flat_code_shape(self):
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code="invalid_run_type_for_agentcert",
            response={
                "error": "That run type cannot be certified as an agent.",
                "code": "invalid_run_type_for_agentcert",
            },
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(AgentCertInvalidRunTypeError) as exc:
            endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        assert exc.value.status_code == 400
        assert exc.value.error_code == "invalid_run_type_for_agentcert"
        # Still catchable as APIError (backwards-compat).
        assert isinstance(exc.value, APIError)

    def test_invalid_run_type_drf_flattened_list_shape(self):
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code=["invalid_run_type_for_agentcert"],
            response={
                "evaluation_run_id": ["That run type cannot be certified."],
                "code": ["invalid_run_type_for_agentcert"],
            },
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(AgentCertInvalidRunTypeError) as exc:
            endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        # Normalised to the plain-string code even though the client
        # passed a list.
        assert exc.value.error_code == "invalid_run_type_for_agentcert"

    def test_run_not_completed(self):
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code=["run_not_completed_for_agentcert"],
            response={
                "evaluation_run_id": ["Run has not completed yet."],
                "code": ["run_not_completed_for_agentcert"],
            },
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(AgentCertRunNotCompletedError) as exc:
            endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        assert exc.value.error_code == "run_not_completed_for_agentcert"

    def test_evaluation_run_not_found_from_400(self):
        # TRUS-1643 emits this as a 400 (validator-level), not a 404 —
        # cover the 400 path explicitly.
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code=["evaluation_run_not_found"],
            response={
                "evaluation_run_id": ["Not visible in this organization."],
                "code": ["evaluation_run_not_found"],
            },
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(EvaluationNotFoundError) as exc:
            endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        assert exc.value.error_code == "evaluation_run_not_found"

    def test_unmapped_code_falls_through_as_apierror(self):
        # e.g. legacy ``issuance_failed`` — no typed class, should still
        # raise a plain APIError.
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code="issuance_failed",
            response={"error": "boom", "code": "issuance_failed"},
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(APIError) as exc:
            endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        # Should NOT be one of the typed subclasses.
        assert not isinstance(exc.value, AgentCertInvalidRunTypeError)
        assert not isinstance(exc.value, AgentCertRunNotCompletedError)
        assert exc.value.error_code == "issuance_failed"

    def test_apierror_without_code_falls_through(self):
        client = MagicMock()
        client.post.side_effect = self._raise_apierror(
            code=None, response={"detail": "Server error"}, status=500, message="Server error"
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(APIError) as exc:
            endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        assert not isinstance(exc.value, AgentCertInvalidRunTypeError)

    def test_typed_exception_preserves_response_body(self):
        # Consumers may want to inspect the DRF field-level error list.
        client = MagicMock()
        body = {
            "evaluation_run_id": ["Run has not completed yet."],
            "code": ["run_not_completed_for_agentcert"],
        }
        client.post.side_effect = self._raise_apierror(
            code=["run_not_completed_for_agentcert"], response=body
        )
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(AgentCertRunNotCompletedError) as exc:
            endpoint.issue(ans_name="a.b", evaluation_run_id=1)
        assert exc.value.response == body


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
        client = MagicMock()
        client.agent_id = None  # no client default to fall back to
        endpoint = AgentCertEndpoint(client)
        with pytest.raises(ValueError):
            endpoint.verify("")

    def test_verify_falls_back_to_client_default_agent_id(self):
        # TRUS-1694 story 6 — verify() with no arg uses the client default.
        client = MagicMock()
        client.agent_id = "sophia-agent"
        client.get.return_value = _verify_ok()
        AgentCertEndpoint(client).verify()
        client.get.assert_called_once_with("/v1/verify/sophia-agent/")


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
