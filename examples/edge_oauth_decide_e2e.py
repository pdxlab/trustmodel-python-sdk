"""End-to-end Edge-mode OAuth → guardrails.decide() smoke test (TRUS-1270).

Sibling to ``agp_oauth_decide_e2e.py`` but talks to a local Edge sidecar
instead of aurora-gateway directly. Validates that:

  1. ``OAuthClientCredentials`` mints a Bearer JWT at
     ``{EDGE_URL}/mcp/oauth/token``.
  2. ``EdgeTransport`` carries that Bearer through to
     ``{EDGE_URL}/v1/decide``.
  3. The decision is evaluated on the local Edge cache (``source='edge'``)
     — never round-trips to aurora-gateway.

Uses the LOCAL SDK source tree (no install required). Requires the
TRUS-1270 SDK changes (EdgeTransport carries OAuth Bearer) — be on
branch ``TRUS-1270-sdk-edge-oauth-transport`` or any branch that
includes that work.

Prerequisites:
  * aurora-gateway running on the address Edge points at
    (default http://localhost:8000)
  * trustmodel-edge running locally (typically on ``localhost:8090``;
    the trustmodel-edge repo's ``.env`` overrides the in-cluster default
    of 8080 to avoid colliding with aurora-gateway)
  * The org has an active ``EdgePolicy`` for the tenant (auto-seeded on
    first agent enrollment as of TRUS-1270 Phase 5 polish).
  * An OAuth client minted with ``deployment_mode='edge'`` — values
    below are placeholders; edit them or export the env vars listed in
    ``main()``.

Run:
    python examples/edge_oauth_decide_e2e.py

Or with custom credentials:
    EDGE_CLIENT_ID=...  EDGE_CLIENT_SECRET=...  EDGE_AGENT_ID=... \\
      EDGE_URL=http://127.0.0.1:8090 \\
      python examples/edge_oauth_decide_e2e.py
"""

from __future__ import annotations

import logging
import os
import sys
import traceback
from pathlib import Path

# Use the local SDK source tree, regardless of cwd.
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


# Defaults from a local Phase 4 / Phase B enrollment. Edit these or
# override via env vars when re-enrolling.
"""
EXAMPLE from /api/v1/edge/agent/enroll/ with deployment_mode="edge",
or from /api/v1/agp/agents/<slug>/oauth-client/ (session-authed):

{
    "agent_id": "local-test-agent",
    "client_id": "UT14qoW7ZYZlD7fj_-putWeFfmNY0mKz6LOC7EzFjYuSGlAZBJt1AQ",
    "client_secret": "tmoa_5DjgRTeUsNkU4UHH-0pAperFCbmXT3uq3aqDixTUFzQy245kjt28HA",
    "token_url": "http://localhost:8080/mcp/oauth/token",
    "scope": "govern:enforce",
    "token_ttl_seconds": 3600
}

Note the token_url in the enrollment response says :8080 (production
in-cluster default). When the trustmodel-edge repo's local .env binds
it to :8090, point this script at :8090 explicitly via EDGE_URL.
"""
DEFAULTS = {
    "agent_id": "june16-1534-edge",
    "client_id": "Hr42OfzkXDu3b1JN14bIk_0dEid0fg5ZR7A83APz6Mt2j5HWQZneRQ",
    "client_secret": "tmoa_rerYsNTbJvoaivyon4oe7dQ4blqD3kp2QGLZ6-NZLxWh1d-rD7MSRA",
    # The local Edge sidecar address. EDGE_URL doubles as:
    #   - base_url for OAuthClientCredentials → token endpoint at
    #     {EDGE_URL}/mcp/oauth/token
    #   - edge_url for TrustModelClient → decide endpoint at
    #     {EDGE_URL}/v1/decide
    "edge_url": "http://127.0.0.1:8090",
}


def _hr(title: str) -> None:
    print()
    print(f"===== {title} =====")


def main() -> int:
    # Enable urllib3 DEBUG so the actual HTTP traffic is visible.
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(name)s %(levelname)s %(message)s",
    )

    agent_id = os.environ.get("EDGE_AGENT_ID", DEFAULTS["agent_id"])
    client_id = os.environ.get("EDGE_CLIENT_ID", DEFAULTS["client_id"])
    client_secret = os.environ.get("EDGE_CLIENT_SECRET", DEFAULTS["client_secret"])
    edge_url = os.environ.get("EDGE_URL", DEFAULTS["edge_url"]).rstrip("/")

    _hr("Imports — local SDK")
    from trustmodel import TrustModelClient
    from trustmodel.oauth import OAuthClientCredentials, Scopes

    print(f"  SDK source:    {_SRC}")
    print(f"  edge_url:      {edge_url}")
    print(f"  agent_id:      {agent_id}")
    print(f"  client_id:     {client_id[:12]}…")
    print(f"  client_secret: tmoa_…{client_secret[-6:]}")

    _hr("Step 1 — Construct OAuth provider + Edge-mode client")
    auth = OAuthClientCredentials(
        client_id=client_id,
        client_secret=client_secret,
        # base_url here is just the OAuth provider's API root. The
        # provider appends /mcp/oauth/token; Edge serves that path too
        # (TRUS-1270 Phase 4 added the alias so SDK + Edge URL conventions
        # line up without per-customer config).
        base_url=edge_url,
        scopes=[Scopes.GOVERN_ENFORCE],
    )
    # edge_url routes guardrails.decide() through EdgeTransport (which
    # carries the Bearer at TRUS-1270 SDK PR #26). Without edge_url, the
    # SDK would target aurora-gateway's /api/v1/guardrails/check shape
    # instead and 404 against an Edge sidecar.
    client = TrustModelClient(auth=auth, base_url=edge_url, edge_url=edge_url)
    print(f"  _api_key:    {client._api_key}")
    print(f"  _auth:       {type(client._auth).__name__}")
    print(f"  edge_url:    {client.edge_url}")
    print(
        "  Token will be minted lazily at {edge_url}/mcp/oauth/token on the " "first decide() call."
    )

    _hr("Step 2 — client.guardrails.decide() against Edge")
    try:
        decision = client.guardrails.decide(
            tool="email.send",
            args={"to": "user@example.com", "subject": "Hello from Edge"},
            agent_id=agent_id,
            subject="user-123",
        )
    except Exception as exc:
        print()
        print("===== ❌ FAILED =====")
        print(f"  Type:    {type(exc).__name__}")
        print(f"  Module:  {type(exc).__module__}")
        print(f"  Message: {exc}")
        if hasattr(exc, "status_code"):
            print(f"  status_code: {exc.status_code}")
        print()
        print(
            "  Common causes:\n"
            "    * Edge not running at EDGE_URL (curl /health/live to check)\n"
            "    * Bootstrap-token-issued OAuthClient not yet in Edge's cache\n"
            "      (wait the configured EDGE_POLICY_SYNC_INTERVAL_SECONDS,\n"
            "      then retry)\n"
            "    * SDK on the published 3.1.0 release — needs the TRUS-1270\n"
            "      EdgeTransport-auth patch (PR #26). Run with the editable\n"
            "      install from the TRUS-1270-sdk-edge-oauth-transport branch."
        )
        print()
        print("===== Traceback =====")
        traceback.print_exc()
        return 1

    _hr("✅ SUCCESS")
    print(f"  decision.verdict:    {decision.verdict}")
    print(f"  decision.reason:     {decision.reason}")
    print(f"  decision.rule_id:    {decision.rule_id!r}")
    print(
        f"  decision.source:     {decision.source}   "
        "← 'edge' = decision evaluated locally on the sidecar"
    )
    print(f"  decision.latency_ms: {decision.latency_ms}")
    print()
    print(f"  Full repr: {decision}")

    if decision.source != "edge":
        print()
        print(
            "  ⚠ WARNING: decision.source is not 'edge'. The SDK fell back "
            "to aurora-gateway. Check that edge_url is set on the client "
            "and that Edge is reachable + warm."
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
