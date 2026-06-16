"""Command-line interface for the TrustModel SDK.

Entry point ``trustmodel`` (wired via ``[project.scripts]`` in
pyproject.toml). Uses argparse only — no extra dependencies.

Currently exposes:

* ``trustmodel certify`` — mint a verifiable AgentCert for an agent off an
  evaluation / TrustScore and verify it (TRUS-1248).

The API key is read from ``--api-key`` or the ``TRUSTMODEL_API_KEY``
environment variable.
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
    subparsers = parser.add_subparsers(dest="command")

    # ── certify ──────────────────────────────────────────────────────────
    certify = subparsers.add_parser(
        "certify",
        help="Issue and verify an AgentCert for an AI agent (TRUS-1248).",
        description=(
            "Mint a verifiable certificate for an agent off an evaluation / "
            "TrustScore, then verify it (signature + revocation + live score)."
        ),
    )
    certify.add_argument(
        "agent",
        help="Agent identifier to certify (e.g. an ANS name).",
    )
    source = certify.add_mutually_exclusive_group()
    source.add_argument(
        "--evaluation-id",
        help="Evaluation/free-scan id to mint the cert off (recommended).",
    )
    source.add_argument(
        "--trust-score",
        type=float,
        help="TrustScore (0-100) to mint off when no evaluation id is available.",
    )
    certify.add_argument("--org-id", help="Owning organization id to bind into the cert.")
    certify.add_argument(
        "--format",
        dest="cert_format",
        default="w3c-vc",
        choices=["w3c-vc", "x509"],
        help="Credential format (default: w3c-vc).",
    )
    certify.add_argument(
        "--expires-in-days",
        type=int,
        help="Optional validity window in days (backend default if omitted).",
    )
    certify.add_argument(
        "--verify-only",
        action="store_true",
        help="Skip issuance; only verify the agent's existing cert.",
    )
    certify.add_argument(
        "--api-key",
        help=f"TrustModel API key. Defaults to ${API_KEY_ENV_VAR}.",
    )
    certify.add_argument(
        "--environment",
        default="production",
        choices=["local", "qa", "production"],
        help="API environment (default: production).",
    )

    return parser


def _resolve_api_key(args: argparse.Namespace) -> str:
    api_key = args.api_key or os.environ.get(API_KEY_ENV_VAR)
    if not api_key:
        raise SystemExit(f"error: no API key. Pass --api-key or set ${API_KEY_ENV_VAR}.")
    return api_key


def _cmd_certify(args: argparse.Namespace) -> int:
    api_key = _resolve_api_key(args)
    client = TrustModelClient(api_key=api_key, environment=args.environment)
    try:
        if args.verify_only:
            verification = client.agentcert.verify(args.agent)
            print(json.dumps(verification.model_dump(), indent=2, default=str))
            return 0 if verification.verified else 1

        if args.evaluation_id is None and args.trust_score is None:
            raise SystemExit(
                "error: provide --evaluation-id or --trust-score " "(or use --verify-only)."
            )

        cert, verification = client.agentcert.certify(
            agent=args.agent,
            evaluation_id=args.evaluation_id,
            trust_score=args.trust_score,
            org_id=args.org_id,
            cert_format=args.cert_format,
            expires_in_days=args.expires_in_days,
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
    """CLI entry point. Returns a process exit code."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 1

    try:
        if args.command == "certify":
            return _cmd_certify(args)
    except TrustModelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
