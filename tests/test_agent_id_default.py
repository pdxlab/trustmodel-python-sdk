"""TRUS-1694 story 6 — one client-wide ``agent_id`` default.

The client resolves a single canonical ``agent_id`` (constructor arg or
``TRUSTMODEL_AGENT_ID`` env, same precedence as ``organization_id``) that the
agent-aware endpoints fall back to. Per-endpoint fallback behavior is covered in
test_guardrails / test_agentcert / test_agentic; this file pins the client-level
resolution contract.
"""

from __future__ import annotations

import trustmodel


class TestClientAgentIdDefault:
    def test_from_constructor(self):
        client = trustmodel.TrustModelClient(api_key="tm-test-key", agent_id="sophia-agent")
        assert client.agent_id == "sophia-agent"

    def test_from_env_var(self, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_AGENT_ID", "env-agent")
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert client.agent_id == "env-agent"

    def test_constructor_beats_env(self, monkeypatch):
        monkeypatch.setenv("TRUSTMODEL_AGENT_ID", "env-agent")
        client = trustmodel.TrustModelClient(api_key="tm-test-key", agent_id="explicit")
        assert client.agent_id == "explicit"

    def test_none_when_unset(self, monkeypatch):
        monkeypatch.delenv("TRUSTMODEL_AGENT_ID", raising=False)
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert client.agent_id is None

    def test_oauth_constructor_threads_agent_id(self):
        client = trustmodel.TrustModelClient.from_oauth_client_credentials(
            client_id="cid",
            client_secret="secret",
            base_url="https://api.trustmodel.ai",
            agent_id="sophia-agent",
        )
        assert client.agent_id == "sophia-agent"
