"""``trustmodel`` command-line interface.

Entry point ``trustmodel`` (wired via ``[project.scripts]`` in
pyproject.toml). argparse only — no extra dependencies.

Commands:

* ``trustmodel certify <agent>`` — mint a verifiable AgentCert for an agent
  off a completed evaluation run, then verify it (signature + revocation +
  live score). Use ``--verify-only`` to skip issuance and just verify.
* ``trustmodel eval`` — evaluate an agent trace file, wait for the score and
  fail when it is below ``--fail-below``: a CI/CD gate for any pipeline
  (Azure DevOps, GitLab, Jenkins, ...). TRUS-2870.

Auth is an API key (``--api-key`` or ``TRUSTMODEL_API_KEY``) — the issue
endpoint accepts any org-scoped key; verify is public.

Exit codes for ``certify``: ``0`` issued/verified ok · ``1`` not verified /
API error · ``2`` missing key or usage error.

Exit codes for ``eval``: ``0`` score at or above the threshold · ``1`` score
below it · ``2`` missing key or usage error · ``3`` no score (API error,
evaluation failed, timed out or has no measured score). Any non-zero code
fails a pipeline step.

TRUS-1228 (EPIC TRUS-1219)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

import requests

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

    _add_eval_parser(sub)

    return parser


# ─── eval: CI/CD gate (TRUS-2870) ───────────────────────────────────────────

# Exit codes for ``eval``.
EXIT_PASSED = 0
EXIT_BELOW_THRESHOLD = 1
EXIT_USAGE = 2
EXIT_NO_SCORE = 3

DEFAULT_FAIL_BELOW = 70.0
DEFAULT_TIMEOUT_SECONDS = 1800
DEFAULT_POLL_INTERVAL_SECONDS = 15

# A run in one of these will never produce a score for this pipeline run.
# ``payment_pending`` is held until credits arrive, which a CI job cannot wait
# for, so it stops the gate rather than spinning until the timeout.
_NO_SCORE_STATUSES = frozenset({"failed", "cancelled", "payment_pending", "payment_failed"})
_COMPLETED = "completed"


def _add_eval_parser(sub: Any) -> None:
    ev = sub.add_parser(
        "eval",
        help="Evaluate an agent trace and fail below a score (CI/CD gate, TRUS-2870).",
        description=(
            "Upload an agent trace file for evaluation, wait for the score and "
            "exit non-zero when it is below --fail-below. Works in any CI "
            "system: Azure DevOps, GitLab, Jenkins, GitHub Actions."
        ),
    )
    ev.add_argument(
        "--trace-file",
        required=True,
        help="Agent trace file (.json or .jsonl) produced by your test run.",
    )
    ev.add_argument("--goal", required=True, help="What the agent was asked to do.")
    ev.add_argument("--name", required=True, help="A name for this evaluation (e.g. build id).")
    ev.add_argument(
        "--agent-framework",
        required=True,
        help='Agent framework, e.g. "langchain".',
    )
    ev.add_argument(
        "--agent-id",
        help=(
            "The agent's slug, as shown in the TrustModel console under Agents "
            "(or its id). The agent must be registered; the run then appears on "
            "its history."
        ),
    )
    ev.add_argument("--agent-model", help='Model behind the agent, e.g. "gpt-4o".')
    ev.add_argument(
        "--framework",
        dest="frameworks",
        action="append",
        help="Compliance framework slug to evaluate against; repeat for several.",
    )
    ev.add_argument(
        "--fail-below",
        type=float,
        default=DEFAULT_FAIL_BELOW,
        help=f"Fail when the score is below this, 0-100 (default {DEFAULT_FAIL_BELOW:g}).",
    )
    ev.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help=f"Seconds to wait for the score (default {DEFAULT_TIMEOUT_SECONDS}).",
    )
    ev.add_argument(
        "--poll-interval",
        type=int,
        default=DEFAULT_POLL_INTERVAL_SECONDS,
        help=f"Seconds between status checks (default {DEFAULT_POLL_INTERVAL_SECONDS}).",
    )
    ev.add_argument("--output", help="Also write the JSON result to this file.")
    ev.add_argument("--api-key", help=f"TrustModel API key. Defaults to ${API_KEY_ENV_VAR}.")
    ev.add_argument(
        "--environment",
        default="production",
        choices=["local", "qa", "production"],
        help="API environment (default: production). Ignored if --base-url is set.",
    )
    ev.add_argument("--base-url", help="Explicit API root; overrides --environment.")
    ev.set_defaults(func=_cmd_eval)


def _validate_eval_args(args: argparse.Namespace) -> None:
    if not 0 <= args.fail_below <= 100:
        raise _UsageError("--fail-below must be between 0 and 100.")
    if args.timeout < 1:
        raise _UsageError("--timeout must be at least 1 second.")
    if args.poll_interval < 1:
        raise _UsageError("--poll-interval must be at least 1 second.")


def _emit(result: Dict[str, Any], output: Optional[str]) -> None:
    """Print the result and, when asked, write it to a file.

    The result holds ids, status and scores only: no trace content, goal or
    signed report URL, because CI logs are widely readable.
    """
    text = json.dumps(result, indent=2)
    print(text)
    if output:
        with open(output, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")


def _error_reason(exc: TrustModelError) -> str:
    """The error for the result JSON, with the server's field errors.

    A 400 from a serializer (e.g. an unknown agent) has no ``detail``, so the
    SDK message is only "HTTP 400"; the field messages say what to fix. They
    are the server's validation text, never trace content.
    """
    reason = f"error: {exc}"
    body = exc.response
    if isinstance(body, dict) and "detail" not in body:
        fields = "; ".join(
            f"{key}: {' '.join(str(v) for v in val) if isinstance(val, list) else val}"
            for key, val in body.items()
        )
        if fields:
            reason = f"{reason}: {fields}"
    return reason


def _has_measured_score(detail: Any) -> bool:
    """True when the completed run carries a score that was actually measured.

    A non-zero score is measured. A 0.0 counts only when the summary reports
    at least one scored category; a missing or zero count is treated as no
    score, so an unscored run can never pass the gate.
    """
    if detail.overall_score is None:
        return False
    if detail.overall_score:
        return True
    categories = (detail.summary or {}).get("categories_evaluated")
    return isinstance(categories, int) and categories > 0


def _wait_for_result(
    client: TrustModelClient, run_id: int, timeout: int, poll_interval: int
) -> Any:
    """Poll the run until it completes, can no longer score, or times out.

    Returns the last detail seen; the caller decides from its status.
    """
    deadline = time.monotonic() + timeout
    while True:
        detail = client.agentic.get(run_id)
        if detail.status == _COMPLETED or detail.status in _NO_SCORE_STATUSES:
            return detail
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return detail
        print(
            f"Evaluation {run_id}: {detail.status} ({detail.completion_percentage}%)",
            file=sys.stderr,
        )
        time.sleep(min(poll_interval, remaining))


def _cmd_eval(args: argparse.Namespace) -> int:
    _validate_eval_args(args)
    result: Dict[str, Any] = {
        "evaluation_run_id": None,
        "status": None,
        "overall_score": None,
        "threshold": args.fail_below,
        "grade": None,
        "passed": False,
        "reason": None,
    }
    # Exit 1 means "below threshold" here, so a client error must not reach
    # main()'s generic TrustModelError → 1 mapping.
    try:
        client = _make_client(args)
    except TrustModelError as exc:
        result["reason"] = f"error: {exc}"
        _emit(result, args.output)
        return EXIT_NO_SCORE
    try:
        try:
            created = client.agentic.evaluate(
                file_path=args.trace_file,
                goal=args.goal,
                name=args.name,
                agent_framework=args.agent_framework,
                agent_model=args.agent_model,
                frameworks=args.frameworks,
                # The server binds a run to an agent through governed_agent
                # (slug or UUID, checked against the key's organization, refused
                # with a 400 before any charge when unknown); it does not read
                # agent_id on this endpoint.
                governed_agent=args.agent_id,
            )
            result["evaluation_run_id"] = created.evaluation_run_id
            result["status"] = created.status
            print(f"Evaluation {created.evaluation_run_id} started.", file=sys.stderr)
            detail = _wait_for_result(
                client, created.evaluation_run_id, args.timeout, args.poll_interval
            )
        except TrustModelError as exc:
            result["reason"] = _error_reason(exc)
            _emit(result, args.output)
            return EXIT_NO_SCORE
        except requests.exceptions.RequestException as exc:
            # The trace upload raises raw requests errors whose text carries
            # the signed upload URL (a write credential): report only the kind
            # and the HTTP status, never the message.
            resp = getattr(exc, "response", None)
            code = f" (HTTP {resp.status_code})" if resp is not None else ""
            result["reason"] = f"error: trace upload failed: {type(exc).__name__}{code}"
            _emit(result, args.output)
            return EXIT_NO_SCORE

        result["status"] = detail.status

        if detail.status != _COMPLETED:
            if detail.status in _NO_SCORE_STATUSES:
                result["reason"] = f"evaluation ended with status '{detail.status}'"
            else:
                result["reason"] = f"timed out after {args.timeout}s"
            _emit(result, args.output)
            return EXIT_NO_SCORE

        # A completed run that measured nothing must fail closed, never read as
        # a pass (--fail-below 0) or as a real failing score. The server stores
        # overall_score with a 0.0 default, so "unscored" arrives as 0.0 with no
        # scored categories, not as None.
        if not _has_measured_score(detail):
            result["reason"] = "evaluation completed without a measured score"
            _emit(result, args.output)
            return EXIT_NO_SCORE

        # Only a measured score (and its grade) is reported: the server sends
        # 0.0 and an "F" for runs that scored nothing.
        result["overall_score"] = detail.overall_score
        result["grade"] = detail.grade

        result["passed"] = detail.overall_score >= args.fail_below
        result["reason"] = (
            "score at or above threshold" if result["passed"] else "score below threshold"
        )
        _emit(result, args.output)
        return EXIT_PASSED if result["passed"] else EXIT_BELOW_THRESHOLD
    finally:
        client.close()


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
