"""End-to-end AGP OAuth → guardrails.decide() smoke test.

Uses the LOCAL SDK source tree (no install required). Run from the repo
root or anywhere — sys.path is fixed up automatically.

Prerequisites:
  * aurora-gateway running on $BASE_URL (default http://localhost:8000)
  * An enrolled OAuth client (client_id + client_secret) — values below
    are placeholders; either edit them in this file or export the env
    vars listed in main().
  * The SDK working tree carries the Blocker A + Blocker B fixes (see
    log §31 + §32). Without them this script will fail at the
    _aurora_transport gate or with HTTP 401 from /guardrails/check.

Run:
    python examples/agp_oauth_decide_e2e.py

Or with custom credentials:
    AGP_CLIENT_ID=...  AGP_CLIENT_SECRET=...  AGP_AGENT_ID=...  \\
      python examples/agp_oauth_decide_e2e.py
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


# Defaults from the enrollment response the operator pasted.
# Override via environment variables if you re-enroll.
"""
FROM POSTMAN

{
    "agent_id": "june11-1933",
    "client_id": "Y4YFr-zHET0dzUzDo-jFCWhrQ1LkJDDtb3lszPWw5QpBg_QStr2Gng",
    "client_secret": "tmoa_Fi2KUEwdVwsYYYuYTWKVKGEHd5jUwHiYh53SxZBQ7OERbG5rpagSAg",
    "token_url": "http://localhost:8000/mcp/oauth/token",
    "scope": "govern:enforce",
    "token_ttl_seconds": 3600
}
"""
DEFAULTS = {
    "agent_id": "june11-1933",
    "client_id": "Y4YFr-zHET0dzUzDo-jFCWhrQ1LkJDDtb3lszPWw5QpBg_QStr2Gng",
    "client_secret": "tmoa_Fi2KUEwdVwsYYYuYTWKVKGEHd5jUwHiYh53SxZBQ7OERbG5rpagSAg",
    "base_url": "http://localhost:8000",  # derived from token_url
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

    agent_id = os.environ.get("AGP_AGENT_ID", DEFAULTS["agent_id"])
    client_id = os.environ.get("AGP_CLIENT_ID", DEFAULTS["client_id"])
    client_secret = os.environ.get("AGP_CLIENT_SECRET", DEFAULTS["client_secret"])
    base_url = os.environ.get("AGP_BASE_URL", DEFAULTS["base_url"])

    _hr("Imports — local SDK")
    from trustmodel import TrustModelClient
    from trustmodel.oauth import OAuthClientCredentials, Scopes  # noqa: F401

    print(f"  SDK source:  {_SRC}")
    print(f"  base_url:    {base_url}")
    print(f"  agent_id:    {agent_id}")
    print(f"  client_id:   {client_id[:12]}…")
    print(f"  client_secret: tmoa_…{client_secret[-6:]}")

    _hr("Step 1 — Construct OAuth client")
    client = TrustModelClient.from_oauth_client_credentials(
        client_id=client_id,
        client_secret=client_secret,
        base_url=base_url,
        scopes=[Scopes.GOVERN_ENFORCE],
    )
    print(f"  _api_key:    {client._api_key}")
    print(f"  _auth:       {type(client._auth).__name__}")
    print("  Token endpoint will be POSTed lazily on the first decide() call.")

    _hr("Step 2 — client.guardrails.decide()")
    try:
        decision = client.guardrails.decide(
            tool="email.send",
            args={"to": "user@example.com", "subject": "Hello from AGP"},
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
        print("===== Traceback =====")
        traceback.print_exc()
        return 1

    _hr("✅ SUCCESS")
    print(f"  decision.verdict:  {decision.verdict}")
    print(f"  decision.reason:   {decision.reason}")
    print(f"  decision.rule_id:  {decision.rule_id!r}")
    print(f"  decision.source:   {decision.source}")
    print(f"  decision.latency_ms: {decision.latency_ms}")
    print()
    print(f"  Full repr: {decision}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
