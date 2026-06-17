"""``trustmodel`` command-line interface.

Entry point ``trustmodel`` (wired via ``[project.scripts]`` in
pyproject.toml). argparse only — no extra dependencies.

Commands:

* ``trustmodel certify <agent>`` — mint a verifiable AgentCert for an agent
  off a completed evaluation run, then verify it (signature + revocation +
  live score). Use ``--verify-only`` to skip issuance and just verify.

Auth is an API key (``--api-key`` or ``TRUSTMODEL_API_KEY``) — the issue
endpoint accepts any org-scoped key; verify is public.

Exit codes: ``0`` issued/verified ok · ``1`` not verified / API error ·
``2`` missing key or usage error.

TRUS-1228 (EPIC TRUS-1219)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

from .client import TrustModelClient
from .exceptions import TrustModelError

API_KEY_ENV_VAR = "TRUSTMODEL_API_KEY"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trustmodel",
        description="TrustModel CLI — AI assurance from the command line.",
    )
    sub = parser.add_subparsers(dest="command")

    certify = sub.add_parser(
        "certify",
        help="Issue and verify an AgentCert for an AI agent (TRUS-1228).",
        description=(
            "Mint a verifiable certificate for an agent off a completed "
            "evaluation run, then verify it (signature + revocation + live "
            "score)."
        ),
    )
    certify.add_argument("agent", help="Agent to certify — its ANS name (e.g. helpbot.cisco.com).")
    certify.add_argument(
        "--evaluation-run-id",
        type=int,
        help="Evaluation run id to mint the cert off (required unless --verify-only).",
    )
    certify.add_argument("--subject-agent-id", help="Optional agent identifier to bind.")
    certify.add_argument("--auditor-slug", help="Optional auditor slug to link the cert to.")
    certify.add_argument(
        "--validity-days", type=int, help="Cert lifetime in days (1–825; backend default 90)."
    )
    certify.add_argument(
        "--verify-only", action="store_true", help="Skip issuance; only verify the agent's cert."
    )
    certify.add_argument("--api-key", help=f"TrustModel API key. Defaults to ${API_KEY_ENV_VAR}.")
    certify.add_argument(
        "--environment",
        default="production",
        choices=["local", "qa", "production"],
        help="API environment (default: production). Ignored if --base-url is set.",
    )
    certify.add_argument("--base-url", help="Explicit API root; overrides --environment.")
    certify.set_defaults(func=_cmd_certify)

    return parser


def _make_client(args: argparse.Namespace) -> TrustModelClient:
    api_key = args.api_key or os.environ.get(API_KEY_ENV_VAR)
    if not api_key:
        raise _UsageError(f"no API key. Pass --api-key or set ${API_KEY_ENV_VAR}.")
    if args.base_url:
        return TrustModelClient(api_key=api_key, base_url=args.base_url)
    return TrustModelClient(api_key=api_key, environment=args.environment)


class _UsageError(Exception):
    """Missing creds / bad invocation — maps to exit code 2."""


def _cmd_certify(args: argparse.Namespace) -> int:
    client = _make_client(args)
    try:
        if args.verify_only:
            verification = client.agentcert.verify(args.agent)
            print(json.dumps(verification.model_dump(), indent=2, default=str))
            return 0 if verification.verified else 1

        if args.evaluation_run_id is None:
            raise _UsageError("provide --evaluation-run-id (or use --verify-only).")

        cert, verification = client.agentcert.certify(
            ans_name=args.agent,
            evaluation_run_id=args.evaluation_run_id,
            subject_agent_id=args.subject_agent_id,
            auditor_slug=args.auditor_slug,
            validity_days=args.validity_days,
        )
        print(
            json.dumps(
                {
                    "certificate": cert.model_dump(),
                    "verification": verification.model_dump(),
                },
                indent=2,
                default=str,
            )
        )
        return 0 if verification.verified else 1
    finally:
        client.close()


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 1
    try:
        return int(args.func(args))
    except _UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except TrustModelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
