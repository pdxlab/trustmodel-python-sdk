"""TRUS-2158 — an audited call is readable from a public ``Decision`` field.

An ``audit`` rule permits the call and records it as a governance event.
Before this fix the SDK reported it as a bare ``verdict == "allow"`` from
Aurora (the action lived only in ``evidence``, which the SDK dropped), and as
an undocumented ``verdict == "audit"`` from Edge. Recovering the audit fact
needed a private transport hook.

``verdict`` is the enforcement outcome and stays in allow/deny/redact;
``policy_action`` carries the governance action.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

import trustmodel
from trustmodel import Decision

from .test_guardrails import _aurora_response, _edge_response, _http_response


def _aurora_client():
    return trustmodel.TrustModelClient(
        api_key="tm-test-key_12345", base_url="https://aurora.example"
    )


def _edge_client():
    return trustmodel.TrustModelClient(
        api_key="tm-test-key_12345", edge_url="http://edge.local:8080"
    )


def _decide(client, body):
    with patch.object(client._session, "post", return_value=_http_response(200, body)):
        return client.guardrails.decide(
            tool="patient.lookup",
            args={"patient_id": "synthetic-001"},
            agent_id="my-agent",
            policy_name="audit-demo",
        )


class TestAuroraAudit:
    def test_audit_is_permitted_and_exposed(self):
        decision = _decide(
            _aurora_client(),
            _aurora_response(
                decision="allow",
                policy_action="audit",
                evidence={
                    "rails_action": "audit",
                    "rule_id": "demo-patient-lookup-audit",
                    "redactions": [],
                },
            ),
        )

        assert decision.verdict == "allow"  # regression: still executes
        assert decision.policy_action == "audit"
        assert decision.rule_id == "demo-patient-lookup-audit"

    def test_older_aurora_without_policy_action_is_read_from_evidence(self):
        """Pre-TRUS-2158 Aurora only carried the action in evidence."""
        decision = _decide(
            _aurora_client(),
            _aurora_response(
                decision="allow",
                evidence={"rails_action": "audit", "rule_id": "r", "redactions": []},
            ),
        )

        assert decision.verdict == "allow"
        assert decision.policy_action == "audit"

    def test_audit_evidence_never_relabels_a_deny(self):
        decision = _decide(
            _aurora_client(),
            _aurora_response(
                decision="deny",
                evidence={"rails_action": "audit", "rule_id": "r", "redactions": []},
            ),
        )

        assert decision.verdict == "deny"
        assert decision.policy_action == "deny"

    def test_plain_allow_is_not_audited(self):
        decision = _decide(_aurora_client(), _aurora_response())

        assert decision.verdict == "allow"
        assert decision.policy_action == "allow"

    def test_redact_unaffected(self):
        decision = _decide(
            _aurora_client(),
            _aurora_response(
                decision="redact",
                policy_action="redact",
                evidence={"rails_action": "redact", "rule_id": "r", "redactions": ["ssn"]},
            ),
        )

        assert decision.verdict == "redact"
        assert decision.policy_action == "redact"
        assert decision.redactions == ["ssn"]
        assert decision.applied_args({"ssn": "000-00-0000"}) == {"ssn": None}


class TestEdgeAudit:
    def test_edge_audit_verdict_normalizes_to_allow(self):
        """Edge sends ``verdict: "audit"`` — outside the documented vocabulary."""
        decision = _decide(_edge_client(), _edge_response(verdict="audit", rule_id="aud"))

        assert decision.source == "edge"
        assert decision.verdict == "allow"
        assert decision.policy_action == "audit"
        assert decision.rule_id == "aud"

    @pytest.mark.parametrize("verdict", ["allow", "deny", "redact"])
    def test_other_edge_verdicts_unchanged(self, verdict):
        decision = _decide(_edge_client(), _edge_response(verdict=verdict))

        assert decision.verdict == verdict
        assert decision.policy_action == verdict


class TestDecisionModel:
    def test_policy_action_defaults_to_verdict(self):
        assert Decision(verdict="deny").policy_action == "deny"

    def test_explicit_policy_action_is_kept(self):
        assert Decision(verdict="allow", policy_action="audit").policy_action == "audit"

    def test_fail_open_synthetic_decision_reports_allow(self):
        """Synthetic decisions built without the field stay self-consistent."""
        decision = Decision(verdict="allow", rule_id="fail_open", stale=True)
        assert decision.policy_action == "allow"
