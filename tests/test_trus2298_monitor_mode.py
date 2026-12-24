"""TRUS-2298 — a monitor-mode allow is distinguishable from an enforced one.

In monitor mode (TRUS-1903) Aurora applies ``allow`` and puts the policy's own
verdict in ``evidence.would_be_decision``. The SDK dropped both fields, so a
caller could not tell the call was allowed only because nothing was enforced.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

import trustmodel
from trustmodel import Decision

from .test_guardrails import _aurora_response, _edge_response, _http_response


def _decide(body, **client_kwargs):
    client = trustmodel.TrustModelClient(api_key="tm-test-key", **client_kwargs)
    with patch.object(client._session, "post", return_value=_http_response(200, body)):
        return client.guardrails.decide(
            tool="patient.lookup",
            args={"patient_id": "synthetic-001"},
            agent_id="synthetic-agent",
            policy_name="synthetic-policy",
        )


@pytest.mark.parametrize("would_be", ["deny", "redact", "allow"])
def test_monitor_mode_is_surfaced_and_verdict_stays_the_applied_allow(would_be):
    d = _decide(
        _aurora_response(
            decision="allow",
            evidence={
                "rule_id": "synthetic-rule",
                "redactions": [],
                "enforcement_mode": "monitor",
                "would_be_decision": would_be,
            },
        )
    )

    assert d.verdict == "allow"
    assert d.policy_action == "allow"
    assert d.enforcement_mode == "monitor"
    assert d.would_be_decision == would_be


def test_org_fail_mode_reply_claims_no_enforcement_mode():
    """The whole body Aurora sends when no policy is loaded (TRUS-2157)."""
    d = _decide({"decision": "allow", "reason": "no_policy_org_default", "trust_score": None})

    assert d.verdict == "allow"
    assert d.enforcement_mode is None
    assert d.would_be_decision is None


def test_an_ordinary_reply_claims_no_enforcement_mode():
    d = _decide(_aurora_response(decision="deny"))

    assert d.verdict == "deny"
    assert d.enforcement_mode is None
    assert d.would_be_decision is None


@pytest.mark.parametrize("bad", [None, True, 1, ["monitor"], {"mode": "monitor"}])
def test_values_of_the_wrong_type_are_dropped_not_coerced(bad):
    d = _decide(
        _aurora_response(
            evidence={"rule_id": "r", "enforcement_mode": bad, "would_be_decision": bad}
        )
    )

    assert d.verdict == "allow"
    assert d.enforcement_mode is None
    assert d.would_be_decision is None


def test_a_would_be_decision_never_changes_the_verdict_of_a_block():
    d = _decide(
        _aurora_response(
            decision="deny",
            evidence={"enforcement_mode": "monitor", "would_be_decision": "allow"},
        )
    )

    assert d.verdict == "deny"


def test_edge_replies_carry_neither_field():
    d = _decide(
        _edge_response(enforcement_mode="monitor", would_be_decision="deny"),
        edge_url="http://edge.local:8080",
    )

    assert d.source == "edge"
    assert d.enforcement_mode is None
    assert d.would_be_decision is None


def test_new_fields_are_last_so_positional_construction_is_unchanged():
    assert list(Decision.__dataclass_fields__)[-3:] == [
        "policy_action",
        "enforcement_mode",
        "would_be_decision",
    ]
