"""``trustmodel`` command-line interface.

Entry point ``trustmodel`` (wired via ``[project.scripts]`` in
pyproject.toml). Built on Click.

Commands
--------
  login                 — device-flow auth; saves API key to ~/.trustmodel/credentials
  whoami                — print current account info
  scan                  — quick or full model TrustScore scan
  agent register        — register an agent in the ANS registry
  agent list            — list your agents
  agent status          — show one agent's full status
  cert issue            — mint an AgentCert PEM for an agent
  cert embed            — embed a TrustCert block into an agent.json card
  cert verify           — verify an agent cert by URL (public, no auth)
  badge                 — print README badge markdown for an agent
  certify               — (legacy) issue + verify an AgentCert in one step

API-key resolution (all authed commands)
-----------------------------------------
1. ``--api-key`` flag
2. ``TRUSTMODEL_API_KEY`` env var
3. ``~/.trustmodel/credentials`` JSON file (written by ``login``)

Exit codes: 0 = ok · 1 = API error / verification failed · 2 = usage / missing key

TRUS-2835 / TRUS-2836 / TRUS-2837 / TRUS-2824 / TRUS-2826
"""

from __future__ import annotations

import json
import os
import stat
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import click
import requests

from .client import TrustModelClient
from .exceptions import TrustModelError

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

API_KEY_ENV_VAR = "TRUSTMODEL_API_KEY"
_CREDENTIALS_FILE = Path.home() / ".trustmodel" / "credentials"
_API_BASE = "https://api.trustmodel.ai"

ENVIRONMENT_URLS = {
    "local": "http://localhost:8000",
    "qa": "https://api-trustmodel.pdxqa.com",
    "production": _API_BASE,
}

# Grade thresholds (inclusive lower bound)
_GRADE_TABLE: List[Tuple[int, str]] = [
    (90, "A"),
    (80, "B"),
    (70, "C"),
    (60, "D"),
    (0, "F"),
]

_TIER_TABLE: List[Tuple[int, str]] = [
    (85, "Trustworthy"),
    (70, "Conditionally Trusted"),
    (50, "Needs Improvement"),
    (0, "High Risk"),
]

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _credentials_path() -> Path:
    return _CREDENTIALS_FILE


def _load_credentials() -> Optional[str]:
    """Return API key from credentials file, or None if not present."""
    creds = _credentials_path()
    if not creds.exists():
        return None
    try:
        data = json.loads(creds.read_text())
        return data.get("api_key") or None
    except Exception:
        return None


def _save_credentials(api_key: str) -> None:
    """Write API key to ~/.trustmodel/credentials with mode 600."""
    creds = _credentials_path()
    creds.parent.mkdir(parents=True, exist_ok=True)
    creds.write_text(json.dumps({"api_key": api_key}))
    creds.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 600


def _resolve_api_key(api_key: Optional[str]) -> Optional[str]:
    """Return first non-empty key from: flag → env var → credentials file."""
    return api_key or os.environ.get(API_KEY_ENV_VAR) or _load_credentials()


def _require_api_key(api_key: Optional[str]) -> str:
    """Resolve API key or abort with a helpful error (exit 2)."""
    key = _resolve_api_key(api_key)
    if not key:
        raise click.UsageError(
            f"No API key found. Pass --api-key, set ${API_KEY_ENV_VAR}, "
            "or run: trustmodel login"
        )
    return key


def _make_client(api_key: str, environment: str = "production", base_url: Optional[str] = None) -> TrustModelClient:
    if base_url:
        return TrustModelClient(api_key=api_key, base_url=base_url)
    return TrustModelClient(api_key=api_key, environment=environment)


def _grade(score: float) -> str:
    for threshold, grade in _GRADE_TABLE:
        if score >= threshold:
            return grade
    return "F"


def _tier(score: float) -> str:
    for threshold, label in _TIER_TABLE:
        if score >= threshold:
            return label
    return "High Risk"


def _bar(score: float, width: int = 10) -> str:
    filled = int(round(score / 100 * width))
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)


def _box_line(content: str, width: int) -> str:
    """Pad content to exactly ``width`` chars and wrap in box walls."""
    return f"│  {content:<{width}}│"


def _print_scan_box(model: str, dimensions: Dict[str, float], trust_score: float, scan_id: str) -> None:
    """Print an ASCII box with score bars."""
    inner = 43  # characters between the walls
    grade = _grade(trust_score)
    tier = _tier(trust_score)

    top = "┌" + "─" * (inner + 2) + "┐"
    sep = "├" + "─" * (inner + 2) + "┤"
    bot = "└" + "─" * (inner + 2) + "┘"

    header = f"TrustModel Quick Scan — {model}"
    rows = [
        top,
        _box_line(header, inner),
        sep,
    ]

    for dim, score in dimensions.items():
        label = f"{dim:<14} {_bar(score)}  {int(score)}/100"
        rows.append(_box_line(label, inner))

    rows.append(_box_line("", inner))
    rows.append(_box_line(f"TrustScore: {int(trust_score)}/100  Grade: {grade}", inner))
    rows.append(_box_line(f"Tier: {tier}", inner))
    rows.append(_box_line("", inner))
    rows.append(_box_line(f"→ Share: trustmodel.ai/scan/{scan_id}", inner))
    rows.append(_box_line("→ Full eval (10 dims): trustmodel.ai/developers", inner))
    rows.append(bot)

    click.echo("\n".join(rows))


# ---------------------------------------------------------------------------
# Root Click group
# ---------------------------------------------------------------------------


@click.group()
@click.version_option(package_name="trustmodel")
def cli() -> None:
    """TrustModel CLI — AI assurance from the command line."""


# ---------------------------------------------------------------------------
# login
# ---------------------------------------------------------------------------


@cli.command("login")
def cmd_login() -> None:
    """Authenticate via device flow and save your API key."""
    # 1. Start the device auth flow
    try:
        resp = requests.get(f"{_API_BASE}/v1/cli/auth/start/", timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        raise click.ClickException(f"Could not start auth flow: {exc}") from exc

    verification_url: str = data.get("verification_url", "")
    device_code: str = data.get("device_code", "")
    user_code: str = data.get("user_code", "")

    if not verification_url or not device_code:
        raise click.ClickException("Unexpected response from auth/start endpoint.")

    click.echo(f"Opening browser to: {verification_url}")
    if user_code:
        click.echo(f"Confirm code: {user_code}")
    webbrowser.open(verification_url)

    # 2. Poll until complete or error
    click.echo("Waiting for browser confirmation", nl=False)
    poll_url = f"{_API_BASE}/v1/cli/auth/poll/{device_code}/"
    while True:
        time.sleep(3)
        click.echo(".", nl=False)
        try:
            poll_resp = requests.get(poll_url, timeout=15)
            poll_data = poll_resp.json()
        except Exception:
            continue

        status = poll_data.get("status")
        if status == "complete":
            click.echo("")  # newline after dots
            api_key: str = poll_data.get("api_key", "")
            if not api_key:
                raise click.ClickException("Auth complete but no API key returned.")
            _save_credentials(api_key)
            click.echo(f"✓ Logged in. API key saved to {_credentials_path()}")
            return
        if status in ("error", "expired"):
            click.echo("")
            raise click.ClickException(f"Auth failed: {poll_data.get('error', status)}")
        # status == "pending" → keep polling


# ---------------------------------------------------------------------------
# whoami
# ---------------------------------------------------------------------------


@cli.command("whoami")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR} or credentials file.")
def cmd_whoami(api_key: Optional[str]) -> None:
    """Print current account info."""
    key = _require_api_key(api_key)
    client = _make_client(key)
    try:
        data = client.get("/v1/accounts/me/")
        click.echo(json.dumps(data, indent=2, default=str))
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()


# ---------------------------------------------------------------------------
# scan
# ---------------------------------------------------------------------------


@cli.command("scan")
@click.option("--model", required=True, help="Model identifier (e.g. gpt-4o, claude-3-opus).")
@click.option("--prompt", default=None, help="Optional prompt to include in the scan.")
@click.option("--full", is_flag=True, default=False, help="Run a full 10-dimension eval (requires auth).")
@click.option("--api-key", default=None, help=f"API key (required for --full). Defaults to ${API_KEY_ENV_VAR}.")
@click.option("--json-output", "json_output", is_flag=True, default=False, help="Print raw JSON instead of the box.")
def cmd_scan(model: str, prompt: Optional[str], full: bool, api_key: Optional[str], json_output: bool) -> None:
    """Quick or full TrustScore scan for a model."""
    if full:
        key = _require_api_key(api_key)
        client = _make_client(key)
        try:
            payload: Dict[str, Any] = {"model": model}
            if prompt:
                payload["prompt"] = prompt
            data = client.post("/sdk/v1/evaluate/full-scan/", data=payload)
        except TrustModelError as exc:
            raise click.ClickException(str(exc)) from exc
        finally:
            client.close()
    else:
        payload = {"model": model}
        if prompt:
            payload["prompt"] = prompt
        try:
            resp = requests.post(f"{_API_BASE}/v1/public/quick-scan/", json=payload, timeout=60)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            raise click.ClickException(f"Scan failed: {exc}") from exc

    if json_output:
        click.echo(json.dumps(data, indent=2, default=str))
        return

    # Render box
    trust_score: float = float(data.get("trust_score", data.get("score", 0)))
    scan_id: str = str(data.get("id", data.get("scan_id", "unknown")))
    # Accept either a "dimensions" dict or top-level keys
    raw_dims: Any = data.get("dimensions") or {}
    if isinstance(raw_dims, dict):
        dimensions: Dict[str, float] = {k: float(v) for k, v in raw_dims.items()}
    else:
        dimensions = {}

    # Fallback: common top-level keys when "dimensions" not present
    if not dimensions:
        for key_name in ("safety", "accuracy", "fairness", "reliability",
                         "privacy", "transparency", "robustness",
                         "accountability", "explainability", "compliance"):
            val = data.get(key_name)
            if val is not None:
                dimensions[key_name.capitalize()] = float(val)

    if not dimensions:
        # Last-resort: show just the trust score
        dimensions = {"TrustScore": trust_score}

    _print_scan_box(model, dimensions, trust_score, scan_id)


# ---------------------------------------------------------------------------
# agent group
# ---------------------------------------------------------------------------


@cli.group("agent")
def agent_group() -> None:
    """Manage AI agents in the TrustModel registry."""


@agent_group.command("register")
@click.option("--name", required=True, help="Agent name.")
@click.option("--description", default=None, help="Short description.")
@click.option("--framework", default=None, help="Agent framework (e.g. langchain, crewai).")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
def cmd_agent_register(name: str, description: Optional[str], framework: Optional[str], api_key: Optional[str]) -> None:
    """Register an agent in the ANS registry."""
    key = _require_api_key(api_key)
    client = _make_client(key)
    try:
        payload: Dict[str, Any] = {"name": name}
        if description:
            payload["description"] = description
        if framework:
            payload["framework"] = framework
        data = client.post("/v1/cli/agents/register/", data=payload)
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    ans_id = data.get("ans_id") or data.get("id", "")
    registry_url = data.get("registry_url") or f"https://trustmodel.ai/agents/{ans_id}"
    click.echo(f"Agent registered.")
    click.echo(f"  ANS ID       : {ans_id}")
    click.echo(f"  Registry URL : {registry_url}")
    click.echo(f"\nNext steps:")
    click.echo(f"  trustmodel cert issue --agent {ans_id}")
    click.echo(f"  trustmodel badge --agent {ans_id}")


@agent_group.command("list")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
def cmd_agent_list(api_key: Optional[str]) -> None:
    """List your registered agents."""
    key = _require_api_key(api_key)
    client = _make_client(key)
    try:
        data = client.get("/v1/cli/agents/")
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    agents: Any = data.get("results") or data.get("agents") or (data if isinstance(data, list) else [])
    if not agents:
        click.echo("No agents found.")
        return

    # Simple table
    col_name = max(len(a.get("name", "")) for a in agents)
    col_name = max(col_name, 20)
    col_ans = 36
    col_score = 10
    col_cert = 12
    header = f"{'Name':<{col_name}}  {'ANS ID':<{col_ans}}  {'TrustScore':<{col_score}}  {'Cert Status':<{col_cert}}"
    click.echo(header)
    click.echo("-" * len(header))
    for agent in agents:
        name = str(agent.get("name", ""))[:col_name]
        ans_id = str(agent.get("ans_id") or agent.get("id", ""))[:col_ans]
        score_raw = agent.get("trust_score")
        score = f"{int(score_raw)}/100" if score_raw is not None else "—"
        cert = str(agent.get("cert_status") or agent.get("certificate_status", "none"))
        click.echo(f"{name:<{col_name}}  {ans_id:<{col_ans}}  {score:<{col_score}}  {cert:<{col_cert}}")


@agent_group.command("status")
@click.option("--agent", "slug", required=True, help="Agent slug or ANS ID.")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
def cmd_agent_status(slug: str, api_key: Optional[str]) -> None:
    """Show full status for one agent."""
    key = _require_api_key(api_key)
    client = _make_client(key)
    try:
        data = client.get(f"/v1/cli/agents/{slug}/")
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    click.echo(json.dumps(data, indent=2, default=str))


# ---------------------------------------------------------------------------
# cert group
# ---------------------------------------------------------------------------


@cli.group("cert")
def cert_group() -> None:
    """Issue, embed, and verify AgentCerts."""


@cert_group.command("issue")
@click.option("--agent", "slug", required=True, help="Agent slug or ANS name.")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
def cmd_cert_issue(slug: str, api_key: Optional[str]) -> None:
    """Mint an AgentCert PEM for an agent and save to ./certs/<slug>.pem."""
    key = _require_api_key(api_key)
    client = _make_client(key)
    try:
        data = client.post(f"/v1/cli/agents/{slug}/cert/issue/")
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    cert_pem: str = data.get("cert_pem") or data.get("pem") or data.get("certificate", "")
    certs_dir = Path("certs")
    certs_dir.mkdir(exist_ok=True)
    cert_file = certs_dir / f"{slug}.pem"
    cert_file.write_text(cert_pem)

    click.echo(f"Certificate issued.")
    click.echo(f"  Saved to     : {cert_file}")
    click.echo(f"  Serial       : {data.get('serial', '—')}")
    click.echo(f"  Issued at    : {data.get('issued_at', '—')}")
    click.echo(f"  Expires at   : {data.get('expires_at', '—')}")
    click.echo(f"  Trust score  : {data.get('trust_score', '—')}")
    click.echo(f"\nNext: trustmodel cert embed --agent {slug} --card ./agent.json")


@cert_group.command("embed")
@click.option("--agent", "slug", required=True, help="Agent slug or ANS name.")
@click.option("--card", required=True, type=click.Path(exists=True, dir_okay=False), help="Path to agent JSON card.")
def cmd_cert_embed(slug: str, card: str) -> None:
    """Embed a TrustCert block into an agent JSON card."""
    cert_file = Path("certs") / f"{slug}.pem"
    if not cert_file.exists():
        raise click.ClickException(
            f"PEM not found at {cert_file}. Run: trustmodel cert issue --agent {slug}"
        )

    cert_pem = cert_file.read_text()

    card_path = Path(card)
    card_data: Dict[str, Any] = json.loads(card_path.read_text())

    if "extensions" not in card_data or not isinstance(card_data["extensions"], dict):
        card_data["extensions"] = {}

    # Pull metadata from the PEM header comments if present, otherwise leave blank
    card_data["extensions"]["trustmodel.ai/trustcert"] = {
        "cert_pem": cert_pem,
        "trust_score": None,   # filled by cert issue response; embed from cached data if available
        "issued_at": None,
        "expires_at": None,
    }

    card_path.write_text(json.dumps(card_data, indent=2))
    click.echo(f"✓ {card_path.name} updated with trustmodel.ai/trustcert block.")


@cert_group.command("verify")
@click.option("--url", required=True, help="Agent URL to verify.")
def cmd_cert_verify(url: str) -> None:
    """Verify an agent cert by URL (public, no auth required)."""
    try:
        resp = requests.get(
            f"{_API_BASE}/v1/public/cert/verify/",
            params={"url": url},
            timeout=15,
        )
        data = resp.json()
    except Exception as exc:
        raise click.ClickException(f"Verify request failed: {exc}") from exc

    valid = data.get("valid") or data.get("verified", False)
    score = data.get("trust_score")
    grade = _grade(float(score)) if score is not None else "—"

    icon = "✓" if valid else "✗"
    click.echo(f"{icon} Cert {'valid' if valid else 'invalid'}")
    if score is not None:
        click.echo(f"  TrustScore : {score}/100  Grade: {grade}")
    click.echo(f"  Status     : {data.get('status', '—')}")
    click.echo(f"  Issued at  : {data.get('issued_at', '—')}")
    click.echo(f"  Expires at : {data.get('expires_at', '—')}")

    sys.exit(0 if valid else 1)


# ---------------------------------------------------------------------------
# badge
# ---------------------------------------------------------------------------


@cli.command("badge")
@click.option("--agent", "slug", required=True, help="Agent slug or ANS name.")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
def cmd_badge(slug: str, api_key: Optional[str]) -> None:
    """Print README badge markdown for an agent."""
    key = _require_api_key(api_key)
    client = _make_client(key)
    try:
        # Confirm agent exists; use returned slug if the API normalizes it
        data = client.get(f"/v1/cli/agents/{slug}/")
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    canonical_slug = data.get("slug") or data.get("ans_id") or slug
    badge_url = f"https://trustmodel.ai/badge/{canonical_slug}.svg"
    agent_url = f"https://trustmodel.ai/agents/{canonical_slug}"
    markdown = f"[![TrustScore]({badge_url})]({agent_url})"

    click.echo("Add to your README:")
    click.echo(markdown)


# ---------------------------------------------------------------------------
# certify  (legacy subcommand — preserved for backward compat + existing tests)
# ---------------------------------------------------------------------------
#
# This wraps the same client.agentcert.certify() flow the original argparse
# CLI exposed, now as a Click command. The argparse ``main()`` shim below
# also dispatches to this logic so the existing test suite continues to pass.


@cli.command("certify")
@click.argument("agent")
@click.option("--evaluation-run-id", type=int, default=None, help="Evaluation run id to mint the cert from.")
@click.option("--subject-agent-id", default=None, help="Optional agent identifier to bind.")
@click.option("--auditor-slug", default=None, help="Optional auditor slug.")
@click.option("--validity-days", type=int, default=None, help="Cert lifetime in days (1–825; default 90).")
@click.option("--verify-only", is_flag=True, default=False, help="Skip issuance; only verify.")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
@click.option(
    "--environment",
    default="production",
    type=click.Choice(["local", "qa", "production"]),
    help="API environment (default: production).",
)
@click.option("--base-url", default=None, help="Explicit API root; overrides --environment.")
def cmd_certify(
    agent: str,
    evaluation_run_id: Optional[int],
    subject_agent_id: Optional[str],
    auditor_slug: Optional[str],
    validity_days: Optional[int],
    verify_only: bool,
    api_key: Optional[str],
    environment: str,
    base_url: Optional[str],
) -> None:
    """Issue and verify an AgentCert for an AI agent (TRUS-1228)."""
    key = _require_api_key(api_key)
    client = _make_client(key, environment=environment, base_url=base_url)
    try:
        if verify_only:
            verification = client.agentcert.verify(agent)
            click.echo(json.dumps(verification.model_dump(), indent=2, default=str))
            if not verification.verified:
                sys.exit(1)
            return

        if evaluation_run_id is None:
            raise click.UsageError("provide --evaluation-run-id (or use --verify-only).")

        cert, verification = client.agentcert.certify(
            ans_name=agent,
            evaluation_run_id=evaluation_run_id,
            subject_agent_id=subject_agent_id,
            auditor_slug=auditor_slug,
            validity_days=validity_days,
        )
        click.echo(
            json.dumps(
                {
                    "certificate": cert.model_dump(),
                    "verification": verification.model_dump(),
                },
                indent=2,
                default=str,
            )
        )
        if not verification.verified:
            sys.exit(1)
    except click.UsageError:
        raise
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()


# ---------------------------------------------------------------------------
# Backward-compat argparse shim
# ---------------------------------------------------------------------------
# The existing test suite (tests/test_cli.py) imports and calls
# ``trustmodel.cli.main([...])`` with argparse-style argv lists.  We preserve
# this by translating argparse calls into Click's standalone_mode=False
# invoke path.  New code should use ``cli`` directly.


class _UsageError(Exception):
    """Missing creds / bad invocation — maps to exit code 2 (argparse compat)."""


def main(argv: Optional[List[str]] = None) -> int:
    """Argparse-compatible entry point preserved for the existing test suite.

    Dispatches ``certify`` sub-command calls through the Click command so
    behaviour is identical. All other sub-commands are available only via
    the ``cli`` Click group (the actual binary entry point).

    Exit codes: 0 = ok · 1 = API error / not verified · 2 = usage/missing key.
    """
    import argparse

    # Build a minimal argparse parser covering the certify subcommand only —
    # the shape the test suite exercises.
    parser = argparse.ArgumentParser(prog="trustmodel")
    sub = parser.add_subparsers(dest="command")

    certify_p = sub.add_parser("certify")
    certify_p.add_argument("agent")
    certify_p.add_argument("--evaluation-run-id", type=int, dest="evaluation_run_id")
    certify_p.add_argument("--subject-agent-id", dest="subject_agent_id")
    certify_p.add_argument("--auditor-slug", dest="auditor_slug")
    certify_p.add_argument("--validity-days", type=int, dest="validity_days")
    certify_p.add_argument("--verify-only", action="store_true", dest="verify_only")
    certify_p.add_argument("--api-key", dest="api_key")
    certify_p.add_argument("--environment", default="production",
                            choices=["local", "qa", "production"])
    certify_p.add_argument("--base-url", dest="base_url")

    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 1

    if args.command == "certify":
        return _run_certify_argparse(args)

    # Unknown subcommand (shouldn't happen with minimal parser)
    parser.print_help()
    return 1


def _run_certify_argparse(args: Any) -> int:
    """Execute the certify flow driven from argparse Namespace; returns exit code."""
    api_key = args.api_key or os.environ.get(API_KEY_ENV_VAR)
    if not api_key:
        print(f"error: no API key. Pass --api-key or set ${API_KEY_ENV_VAR}.", file=sys.stderr)
        return 2

    base_url: Optional[str] = getattr(args, "base_url", None)
    if base_url:
        client = TrustModelClient(api_key=api_key, base_url=base_url)
    else:
        client = TrustModelClient(api_key=api_key, environment=args.environment)

    try:
        if args.verify_only:
            verification = client.agentcert.verify(args.agent)
            print(json.dumps(verification.model_dump(), indent=2, default=str))
            return 0 if verification.verified else 1

        if args.evaluation_run_id is None:
            print("error: provide --evaluation-run-id (or use --verify-only).", file=sys.stderr)
            return 2

        cert, verification = client.agentcert.certify(
            ans_name=args.agent,
            evaluation_run_id=args.evaluation_run_id,
            subject_agent_id=getattr(args, "subject_agent_id", None),
            auditor_slug=getattr(args, "auditor_slug", None),
            validity_days=getattr(args, "validity_days", None),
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
    except TrustModelError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":  # pragma: no cover
    cli()
