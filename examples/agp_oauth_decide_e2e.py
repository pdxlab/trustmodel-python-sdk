"""End-to-end AGP OAuth → guardrails.decide() smoke test.

Uses the LOCAL SDK source tree (no install required). Run from the repo
root or anywhere — sys.path is fixed up automatically.

Prerequisites:
  * aurora-gateway running on $AGP_BASE_URL (default http://localhost:8000)
  * An enrolled OAuth client. Its credentials come from the environment
    only; this file holds none and has no fallback (TRUS-2551).
  * The SDK working tree carries the Blocker A + Blocker B fixes (see
    log §31 + §32). Without them this script will fail at the
    _aurora_transport gate or with HTTP 401 from /guardrails/check.

Run:
    export AGP_AGENT_ID=...  AGP_CLIENT_ID=...  AGP_CLIENT_SECRET=...
    python examples/agp_oauth_decide_e2e.py

Never paste a client_secret into this file. Export it in your shell, or
load it from a secrets manager.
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

# TRUS-2551: credentials are read from the environment, never from this file.
REQUIRED_ENV = ("AGP_AGENT_ID", "AGP_CLIENT_ID", "AGP_CLIENT_SECRET")
DEFAULT_BASE_URL = "http://localhost:8000"
EXIT_MISSING_ENV = 64  # EX_USAGE


def _hr(title: str) -> None:
    print()
    print(f"===== {title} =====")


def _require_env(names):
    """Return {name: value} for every name, or None after reporting the unset ones."""
    missing = [name for name in names if not os.environ.get(name, "").strip()]
    if missing:
        print(
            "error: set " + ", ".join(missing) + " before running this script. "
            "Credentials are read from the environment only; nothing was sent.",
            file=sys.stderr,
        )
        return None
    return {name: os.environ[name].strip() for name in names}


def main() -> int:
    # Checked before logging, imports or any network call, so a missing
    # credential never produces a request.
    env = _require_env(REQUIRED_ENV)
    if env is None:
        return EXIT_MISSING_ENV
    agent_id = env["AGP_AGENT_ID"]
    client_id = env["AGP_CLIENT_ID"]
    client_secret = env["AGP_CLIENT_SECRET"]
    base_url = os.environ.get("AGP_BASE_URL", "").strip() or DEFAULT_BASE_URL

    # Enable urllib3 DEBUG so the actual HTTP traffic is visible.
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(name)s %(levelname)s %(message)s",
    )

    _hr("Imports — local SDK")
    from trustmodel import TrustModelClient
    from trustmodel.oauth import OAuthClientCredentials, Scopes  # noqa: F401

    print(f"  SDK source:  {_SRC}")
    print(f"  base_url:    {base_url}")
    print(f"  agent_id:    {agent_id}")
    print(f"  client_id:   {client_id[:8]}…")
    print("  client_secret: (set; not printed)")

    _hr("Step 1 — Construct OAuth client")
    client = TrustModelClient.from_oauth_client_credentials(
        client_id=client_id,
        client_secret=client_secret,
        base_url=base_url,
        scopes=[Scopes.GOVERN_ENFORCE],
    )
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
