"""AgentCert reputation + gate (TRUS-1582 / 1589)."""

from unittest.mock import Mock

import pytest

from trustmodel.endpoints.agentcert import AgentCertEndpoint
from trustmodel.gate import ALLOW, BLOCK, CHALLENGE, GatePolicy, evaluate
from trustmodel.models.reputation import AgentReputation


def _rep(**kw):
    base = dict(
        found=True, ans_name="acme.bot.v1", trust_score=85.0,
        validation_level="OV", verified=True, revoked=False,
        recommended_action="allow", reason="ok",
    )
    base.update(kw)
    return AgentReputation(**base)


class TestEvaluate:
    def test_high_score_allows(self):
        d = evaluate(_rep(trust_score=85.0))
        assert d.action == ALLOW and d.allowed is True

    def test_mid_score_challenges(self):
        assert evaluate(_rep(trust_score=55.0)).action == CHALLENGE

    def test_low_score_blocks(self):
        d = evaluate(_rep(trust_score=20.0))
        assert d.action == BLOCK and d.reason == "low_trust_score"

    def test_revoked_blocks_regardless_of_score(self):
        d = evaluate(_rep(trust_score=99.0, revoked=True))
        assert d.action == BLOCK and d.reason == "revoked"

    def test_unknown_challenges_by_default(self):
        d = evaluate(AgentReputation(found=False, ans_name="who"))
        assert d.action == CHALLENGE and d.reason == "unknown_agent"

    def test_unknown_blocks_when_strict(self):
        d = evaluate(AgentReputation(found=False), GatePolicy(block_unknown=True))
        assert d.action == BLOCK

    def test_tier_gate_challenges_disallowed_tier(self):
        d = evaluate(_rep(trust_score=95.0, validation_level="DV"), GatePolicy(allowed_tiers=["OV", "EV"]))
        assert d.action == CHALLENGE and d.reason == "tier_not_allowed"

    def test_custom_thresholds(self):
        assert evaluate(_rep(trust_score=85.0), GatePolicy(min_score=90.0)).action == CHALLENGE


class TestEndpoint:
    def test_reputation_parses_and_hits_path(self):
        client = Mock()
        client.get.return_value = {
            "found": True, "ans_name": "acme.bot.v1", "trust_score": 88.0,
            "verified": True, "revoked": False, "recommended_action": "allow",
        }
        rep = AgentCertEndpoint(client).reputation("acme.bot.v1")
        assert rep.trust_score == 88.0 and rep.recommended_action == "allow"
        client.get.assert_called_once_with("/v1/reputation/acme.bot.v1/")

    def test_gate_blocks_revoked_agent(self):
        client = Mock()
        client.get.return_value = {"found": True, "ans_name": "acme.bot.v1", "trust_score": 90.0, "revoked": True}
        d = AgentCertEndpoint(client).gate("acme.bot.v1")
        assert d.action == BLOCK and d.allowed is False

    def test_gate_allows_high_score(self):
        client = Mock()
        client.get.return_value = {"found": True, "ans_name": "acme.bot.v1", "trust_score": 92.0, "revoked": False}
        d = AgentCertEndpoint(client).gate("acme.bot.v1")
        assert d.action == ALLOW and d.allowed is True

    def test_reputation_requires_agent(self):
        with pytest.raises(ValueError):
            AgentCertEndpoint(Mock()).reputation("")
