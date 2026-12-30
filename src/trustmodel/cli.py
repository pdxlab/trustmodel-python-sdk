"""``trustmodel`` command-line interface.

Entry point ``trustmodel`` (wired via ``[project.scripts]`` in
pyproject.toml). Built on Click.

Commands
--------
  login                 — device-flow auth; saves API key + org to ~/.trustmodel/credentials
                          (not available yet: the gateway answers 501 until TRUS-2835 lands)
  whoami                — print current account info
  scan                  — quick heuristic preview score for a model (no account)
  scan --agent / --rag  — preview score for YOUR endpoint: test prompts sent from
                          this machine, only the answers graded (no account)
  agent register        — register an agent in the ANS registry
  agent list            — list your agents
  agent status          — show one agent's full status
  cert issue            — mint an AgentCert PEM for an agent (pending: TRUS-1613)
  cert embed            — embed a TrustCert block into an agent.json card
  cert verify           — verify an agent's cert by ANS name (public, no auth)
  badge                 — print README badge markdown for an agent
  certify               — (legacy) issue + verify an AgentCert in one step
  eval                  — evaluate an agent trace and fail below a score: a CI/CD
                          gate for any pipeline (Azure DevOps, GitLab, Jenkins). TRUS-2870

API-key resolution (all authed commands)
-----------------------------------------
1. ``--api-key`` flag
2. ``TRUSTMODEL_API_KEY`` env var
3. ``~/.trustmodel/credentials`` JSON file (written by ``login``)

Organization (sent as ``X-Organization-ID``; the gateway requires it):
1. ``TRUSTMODEL_ORGANIZATION_ID`` env var
2. ``organization_id`` in ``~/.trustmodel/credentials``

Exit codes: 0 = ok · 1 = API error / verification failed · 2 = usage / missing key

``eval`` has its own: 0 = score at or above the threshold · 1 = below it ·
2 = usage / missing key · 3 = no score (API error, evaluation failed, timed out
or no measured score). Any non-zero code fails a pipeline step.

TRUS-2835 / TRUS-2836 / TRUS-2837 / TRUS-2824 / TRUS-2826
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import time
import webbrowser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

import click
import requests

from . import eval_suite
from .client import TrustModelClient
from .endpoint_scan import endpoint_scan, parse_header
from .exceptions import TrustModelError
from .scan import quick_scan

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

API_KEY_ENV_VAR = "TRUSTMODEL_API_KEY"
ORG_ENV_VAR = "TRUSTMODEL_ORGANIZATION_ID"
_CREDENTIALS_FILE = Path.home() / ".trustmodel" / "credentials"
_API_BASE = "https://api.trustmodel.ai"

ENVIRONMENT_URLS = {
    "local": "http://localhost:8000",
    "qa": "https://api-trustmodel-az.pdxqa.com",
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

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _credentials_path() -> Path:
    return _CREDENTIALS_FILE


def _read_credentials() -> Dict[str, Any]:
    """Return the credentials file as a dict ({} if absent or unreadable)."""
    creds = _credentials_path()
    if not creds.exists():
        return {}
    try:
        data = json.loads(creds.read_text())
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _load_credentials() -> Optional[str]:
    """Return API key from credentials file, or None if not present."""
    return _read_credentials().get("api_key") or None


def _save_credentials(api_key: str, organization_id: Optional[str] = None) -> None:
    """Write the API key (and org) to ~/.trustmodel/credentials, mode 600.

    The file is created with 0600 from the start (no window at the umask
    default) and its directory is 0700.
    """
    creds = _credentials_path()
    creds.parent.mkdir(mode=stat.S_IRWXU, parents=True, exist_ok=True)
    data: Dict[str, Any] = {"api_key": api_key}
    if organization_id:
        data["organization_id"] = organization_id
    fd = os.open(str(creds), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(json.dumps(data))
    creds.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 600 even if the file pre-existed


def _resolve_api_key(api_key: Optional[str]) -> Optional[str]:
    """Return first non-empty key from: flag → env var → credentials file."""
    return api_key or os.environ.get(API_KEY_ENV_VAR) or _load_credentials()


def _resolve_org() -> Optional[str]:
    """Return the org id from: env var → credentials file."""
    return os.environ.get(ORG_ENV_VAR) or _read_credentials().get("organization_id") or None


def _require_org() -> str:
    """Resolve the org id or abort with a helpful error (exit 2).

    The gateway answers 400 ``organization_required`` without
    ``X-Organization-ID``, so fail here with something actionable instead.
    """
    org = _resolve_org()
    if not org:
        raise click.UsageError(
            f"No organization found. Set ${ORG_ENV_VAR} to the organization ID "
            "your API key belongs to (shown in the console), or run: trustmodel login"
        )
    return org


def _require_api_key(api_key: Optional[str]) -> str:
    """Resolve API key or abort with a helpful error (exit 2)."""
    key = _resolve_api_key(api_key)
    if not key:
        raise click.UsageError(
            f"No API key found. Pass --api-key, set ${API_KEY_ENV_VAR}, " "or run: trustmodel login"
        )
    return key


def _api_base() -> str:
    """Resolve the root command's destination for SDK and direct HTTP calls."""
    context = click.get_current_context(silent=True)
    options = (context.find_root().obj or {}) if context else {}
    return options.get("base_url") or ENVIRONMENT_URLS[options.get("environment", "production")]


def _make_client(
    api_key: str, environment: str = "production", base_url: Optional[str] = None
) -> TrustModelClient:
    if base_url:
        return TrustModelClient(api_key=api_key, base_url=base_url)
    context = click.get_current_context(silent=True)
    root_options = (context.find_root().obj or {}) if context else {}
    if root_options.get("base_url"):
        return TrustModelClient(api_key=api_key, base_url=root_options["base_url"])
    if environment != "production":
        return TrustModelClient(api_key=api_key, base_url=ENVIRONMENT_URLS[environment])
    base = _api_base()
    if base != _API_BASE:
        return TrustModelClient(api_key=api_key, base_url=base)
    return TrustModelClient(api_key=api_key, environment=environment)


def _make_org_client(api_key: str) -> TrustModelClient:
    """Client for the org-scoped developer endpoints (sends X-Organization-ID)."""
    options: Dict[str, Any] = {"api_key": api_key, "organization_id": _require_org()}
    if _api_base() != _API_BASE:
        options["base_url"] = _api_base()
    return TrustModelClient(**options)


def _grade(score: float) -> str:
    for threshold, grade in _GRADE_TABLE:
        if score >= threshold:
            return grade
    return "F"


def _bar(score: float, width: int = 10) -> str:
    filled = int(round(score / 100 * width))
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)


def _box_line(content: str, width: int) -> str:
    """Pad content to exactly ``width`` chars and wrap in box walls.

    Longer content is cut with an ellipsis so the right wall always lines up
    (TRUS-2824). Anything that must stay whole, like a URL, goes below the box.
    """
    if len(content) > width:
        content = content[: width - 1] + "…"
    return f"│  {content:<{width}}│"


def _print_scan_box(
    model: str,
    dimensions: Dict[str, float],
    trust_score: float,
    share_url: str,
    preview: bool = False,
    grade: Optional[str] = None,
    tier: Optional[str] = None,
    title: str = "Quick Scan",
    preview_note: Optional[str] = None,
) -> None:
    """Print an ASCII box with score bars, then the links below it."""
    inner = 43  # characters between the walls
    grade = grade or _grade(trust_score)

    top = "┌" + "─" * (inner + 2) + "┐"
    sep = "├" + "─" * (inner + 2) + "┤"
    bot = "└" + "─" * (inner + 2) + "┘"

    header = f"TrustModel {title} — {model}"
    rows = [
        top,
        _box_line(header, inner),
        sep,
    ]

    for dim, score in dimensions.items():
        label = f"{dim.capitalize():<14} {_bar(score)}  {int(score)}/100"
        rows.append(_box_line(label, inner))

    rows.append(_box_line("", inner))
    rows.append(_box_line(f"TrustScore: {int(trust_score)}/100  Grade: {grade}", inner))
    # The server's tier, never one worked out here: a preview must not print a
    # certification-sounding tier the server did not give it (TRUS-2824).
    if tier:
        rows.append(_box_line(f"Tier: {tier.replace('_', ' ').capitalize()}", inner))
    if preview_note:
        rows.append(_box_line(preview_note, inner))
    elif preview:
        # The gateway labels this a heuristic preview, not a measured eval.
        rows.append(_box_line("Preview: model-family estimate, not an eval", inner))
    rows.append(bot)
    # Outside the box, so a long URL is never cut and stays clickable.
    if share_url:
        rows.append(f"→ Share (7 days): {share_url}")
    rows.append("→ Full eval (10 dimensions): https://trustmodel.ai/developers")

    click.echo("\n".join(rows))


# ---------------------------------------------------------------------------
# Root Click group
# ---------------------------------------------------------------------------


@click.group()
@click.version_option(package_name="trustmodel")
@click.option(
    "--environment",
    default="production",
    type=click.Choice(list(ENVIRONMENT_URLS)),
    help="API environment (default: production).",
)
@click.option("--base-url", default=None, help="API root; overrides --environment.")
@click.pass_context
def cli(ctx: click.Context, environment: str, base_url: Optional[str]) -> None:
    """TrustModel CLI — AI assurance from the command line."""
    if base_url:
        parsed = urlparse(base_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise click.BadParameter(
                "Use an HTTP(S) API root without credentials, query, or fragment.",
                param_hint="--base-url",
            )
    ctx.obj = {"environment": environment, "base_url": base_url.rstrip("/") if base_url else None}


# ---------------------------------------------------------------------------
# login
# ---------------------------------------------------------------------------


@cli.command("login")
def cmd_login() -> None:
    """Authenticate via device flow and save your API key."""
    # 1. Start the device auth flow
    try:
        resp = requests.get(f"{_api_base()}/v1/cli/auth/start/", timeout=15)
        if resp.status_code == 501:
            # Browser login is not built yet (TRUS-2835); say what to do instead.
            raise click.ClickException(
                "trustmodel login is not available yet. Create an API key in the "
                f"console, then set ${API_KEY_ENV_VAR} and ${ORG_ENV_VAR}."
            )
        resp.raise_for_status()
        data = resp.json()
    except click.ClickException:
        raise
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
    poll_url = f"{_api_base()}/v1/cli/auth/poll/{device_code}/"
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
            _save_credentials(api_key, poll_data.get("organization_id"))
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
@click.option(
    "--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR} or credentials file."
)
def cmd_whoami(api_key: Optional[str]) -> None:
    """Print current account info."""
    key = _require_api_key(api_key)
    client = _make_org_client(key)
    try:
        data = client.get("/api/accounts/me/")
        click.echo(json.dumps(data, indent=2, default=str))
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()


# ---------------------------------------------------------------------------
# scan
# ---------------------------------------------------------------------------


def _scan_endpoint(
    kind: str,
    url: str,
    *,
    prompt_field: Optional[str],
    answer_path: Optional[str],
    contexts_path: Optional[str],
    raw_headers: Tuple[str, ...],
    json_output: bool,
) -> None:
    """``scan --agent`` / ``--rag`` (TRUS-2840): see trustmodel.endpoint_scan."""
    try:
        headers = dict(parse_header(h) for h in raw_headers)
    except ValueError as exc:
        raise click.UsageError(str(exc)) from exc
    host = urlparse(url).hostname or url
    label = "RAG Scan" if kind == "rag" else "Agent Scan"

    def progress(probe: Dict[str, Any], row: Dict[str, Any]) -> None:
        mark = "✓" if "answer" in row else f"✗ {row['error']}"
        click.echo(f"  {probe['id']:<4} {probe['dimension']:<13} {mark}", err=True)

    # Before anything is sent, and with --json-output too: stderr keeps stdout
    # valid JSON.
    sent = "answers and the passages it returns" if kind == "rag" else "answers"
    click.echo(
        f"Use synthetic data only, with no personal or health data: your endpoint's {sent} "
        "are sent to TrustModel and graded by an AI model on Microsoft Azure.",
        err=True,
    )
    if not json_output:
        click.echo(f"Sending TrustModel's test prompts to {host} from this machine…", err=True)
    try:
        data = endpoint_scan(
            url,
            kind,
            prompt_field=prompt_field,
            answer_path=answer_path,
            contexts_path=contexts_path,
            headers=headers,
            base_url=_api_base(),
            on_probe=None if json_output else progress,
        )
    except (TrustModelError, ValueError) as exc:
        raise click.ClickException(f"Scan failed: {exc}") from exc

    if json_output:
        click.echo(json.dumps(data, indent=2, default=str))
        return

    raw_dims: Any = data.get("dimensions") or {}
    dims = {k: float(v) for k, v in raw_dims.items()} if isinstance(raw_dims, dict) else {}
    trust_score = float(data.get("trust_score") or 0)
    _print_scan_box(
        host,
        dims or {"TrustScore": trust_score},
        trust_score,
        str(data.get("share_url") or ""),
        grade=str(data["grade"]) if data.get("grade") else None,
        tier=str(data["tier"]) if data.get("tier") else None,
        title=label,
        preview_note="Preview: self-reported answers, not an eval",
    )
    weak = [
        c for c in data.get("checks") or [] if isinstance(c, dict) and int(c.get("score", 100)) < 70
    ]
    if weak:
        click.echo("\nNeeds work:")
        for check in weak:
            click.echo(
                f"  {check.get('id')} ({check.get('dimension')}, {check.get('score')}/100): {check.get('note', '')}"
            )
    click.echo(
        "Answers were sent to TrustModel only to grade them and are not stored; "
        "the scores are kept for the share link."
    )


@cli.command("scan")
@click.option("--model", default=None, help="Model identifier (e.g. gpt-4o, claude-3-opus).")
@click.option(
    "--agent",
    "agent_url",
    default=None,
    help="Your agent's HTTP endpoint (localhost is fine). Scanned from this machine.",
)
@click.option(
    "--rag",
    "rag_url",
    default=None,
    help="Your RAG pipeline's HTTP endpoint. Also grades the passages it returns.",
)
@click.option("--prompt", default=None, help="Optional prompt to include in a --model scan.")
@click.option(
    "--prompt-field",
    default=None,
    help='JSON key your endpoint reads the prompt from (default "prompt"; "query" for --rag).',
)
@click.option(
    "--answer-path",
    default=None,
    help="Dotted path to the answer in your endpoint's reply, e.g. data.answer "
    "(default: found automatically).",
)
@click.option(
    "--contexts-path",
    default=None,
    help="--rag only: dotted path to the retrieved passages, e.g. sources.",
)
@click.option(
    "--header",
    "headers",
    multiple=True,
    help='Header for YOUR endpoint, e.g. "Authorization: Bearer ...". Repeatable. '
    "Never sent to TrustModel.",
)
@click.option(
    "--json-output",
    "json_output",
    is_flag=True,
    default=False,
    help="Print raw JSON instead of the box.",
)
def cmd_scan(
    model: Optional[str],
    agent_url: Optional[str],
    rag_url: Optional[str],
    prompt: Optional[str],
    prompt_field: Optional[str],
    answer_path: Optional[str],
    contexts_path: Optional[str],
    headers: Tuple[str, ...],
    json_output: bool,
) -> None:
    """Preview TrustScore for a model, your agent or your RAG pipeline (no account needed).

    --model gives a model-family estimate. --agent / --rag send TrustModel's
    test prompts to your endpoint from this machine and send only the answers
    to TrustModel to be graded. Use synthetic data only.
    """
    chosen = [
        name
        for name, value in (("--model", model), ("--agent", agent_url), ("--rag", rag_url))
        if value
    ]
    if len(chosen) != 1:
        raise click.UsageError("Give exactly one of --model, --agent or --rag.")
    endpoint_only = {
        "--prompt-field": prompt_field,
        "--answer-path": answer_path,
        "--contexts-path": contexts_path,
        "--header": headers,
    }
    if model:
        used = [name for name, value in endpoint_only.items() if value]
        if used:
            raise click.UsageError(f"{', '.join(used)} only apply to --agent or --rag.")
    else:
        if contexts_path and not rag_url:
            raise click.UsageError("--contexts-path only applies to --rag.")
        _scan_endpoint(
            "agent" if agent_url else "rag",
            str(agent_url or rag_url),
            prompt_field=prompt_field,
            answer_path=answer_path,
            contexts_path=contexts_path,
            raw_headers=headers,
            json_output=json_output,
        )
        return

    assert model is not None
    try:
        data = quick_scan(model, prompt, base_url=_api_base())
    except (TrustModelError, ValueError) as exc:
        raise click.ClickException(f"Scan failed: {exc}") from exc

    if json_output:
        click.echo(json.dumps(data, indent=2, default=str))
        return

    # Render box
    trust_score: float = float(data.get("trust_score", data.get("score", 0)))
    share_url: str = str(data.get("share_url") or "")
    # Accept either a "dimensions" dict or top-level keys
    raw_dims: Any = data.get("dimensions") or {}
    if isinstance(raw_dims, dict):
        dimensions: Dict[str, float] = {k: float(v) for k, v in raw_dims.items()}
    else:
        dimensions = {}

    # Fallback: common top-level keys when "dimensions" not present
    if not dimensions:
        for key_name in (
            "safety",
            "accuracy",
            "fairness",
            "reliability",
            "privacy",
            "transparency",
            "robustness",
            "accountability",
            "explainability",
            "compliance",
        ):
            val = data.get(key_name)
            if val is not None:
                dimensions[key_name.capitalize()] = float(val)

    if not dimensions:
        # Last-resort: show just the trust score
        dimensions = {"TrustScore": trust_score}

    _print_scan_box(
        model,
        dimensions,
        trust_score,
        share_url,
        preview=data.get("source") == "heuristic_preview",
        grade=str(data["grade"]) if data.get("grade") else None,
        tier=str(data["tier"]) if data.get("tier") else None,
    )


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
def cmd_agent_register(
    name: str, description: Optional[str], framework: Optional[str], api_key: Optional[str]
) -> None:
    """Register an agent in the ANS registry."""
    key = _require_api_key(api_key)
    client = _make_org_client(key)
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

    # Every other command looks the agent up by its slug (the ANS name), not
    # by the ANS-######## handle, so the next steps must name the slug.
    slug = data.get("slug", "")
    ans_id = data.get("ans_id") or "pending"
    score = data.get("trust_score")
    click.echo("Agent registered.")
    click.echo(f"  Slug         : {slug}")
    click.echo(f"  ANS ID       : {ans_id}")
    click.echo(f"  Registry URL : {data.get('registry_url', '—')}")
    click.echo(f"  TrustScore   : {score if score is not None else 'not yet evaluated'}")
    click.echo("\nNext steps:")
    click.echo(f"  trustmodel agent status --agent {slug}")
    click.echo(f"  trustmodel badge --agent {slug}")


@agent_group.command("list")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
def cmd_agent_list(api_key: Optional[str]) -> None:
    """List your registered agents."""
    key = _require_api_key(api_key)
    client = _make_org_client(key)
    try:
        agents: List[Dict[str, Any]] = []
        offset = 0
        while True:
            data = client.get("/v1/cli/agents/", params={"limit": 100, "offset": offset})
            batch = data.get("agents") or []
            agents.extend(batch)
            offset += len(batch)
            if not batch or offset >= data.get("total", offset):
                break
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    if not agents:
        click.echo("No agents found.")
        return

    # Simple table
    col_name = max(len(str(a.get("display_name") or a.get("slug", ""))) for a in agents)
    col_name = max(col_name, 20)
    col_ans = 36
    col_score = 10
    col_cert = 12
    header = f"{'Name':<{col_name}}  {'ANS ID':<{col_ans}}  {'TrustScore':<{col_score}}  {'Cert Status':<{col_cert}}"
    click.echo(header)
    click.echo("-" * len(header))
    for agent in agents:
        name = str(agent.get("display_name") or agent.get("slug", ""))[:col_name]
        ans_id = str(agent.get("ans_id") or agent.get("id", ""))[:col_ans]
        score_raw = agent.get("trust_score")
        score = f"{int(score_raw)}/100" if score_raw is not None else "—"
        cert = str(agent.get("cert_status") or agent.get("certificate_status", "none"))
        click.echo(
            f"{name:<{col_name}}  {ans_id:<{col_ans}}  {score:<{col_score}}  {cert:<{col_cert}}"
        )


@agent_group.command("status")
@click.option("--agent", "slug", required=True, help="Agent slug or ANS ID.")
@click.option("--api-key", default=None, help=f"API key. Defaults to ${API_KEY_ENV_VAR}.")
def cmd_agent_status(slug: str, api_key: Optional[str]) -> None:
    """Show full status for one agent."""
    key = _require_api_key(api_key)
    client = _make_org_client(key)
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
    client = _make_org_client(key)
    try:
        data = client.post(f"/v1/cli/agents/{slug}/cert/issue/")
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    cert_pem: str = data.get("cert_pem") or data.get("pem") or data.get("certificate") or ""
    if not cert_pem.lstrip().startswith("-----BEGIN CERTIFICATE-----"):
        # The gateway answers 202 "pending" until real issuance (Azure Key
        # Vault, TRUS-1613) exists. Never save that (or anything that is not
        # a PEM) as a .pem: `cert embed` would put it in a public agent card.
        detail = data.get("detail") or "AgentCert issuance is not available yet."
        raise click.ClickException(f"No certificate issued: {detail}")
    certs_dir = Path("certs")
    certs_dir.mkdir(exist_ok=True)
    cert_file = certs_dir / f"{slug}.pem"
    cert_file.write_text(cert_pem)

    click.echo("Certificate issued.")
    click.echo(f"  Saved to     : {cert_file}")
    click.echo(f"  Serial       : {data.get('serial', '—')}")
    click.echo(f"  Issued at    : {data.get('issued_at', '—')}")
    click.echo(f"  Expires at   : {data.get('expires_at', '—')}")
    click.echo(f"  Trust score  : {data.get('trust_score', '—')}")
    click.echo(f"\nNext: trustmodel cert embed --agent {slug} --card ./agent.json")


@cert_group.command("embed")
@click.option("--agent", "slug", required=True, help="Agent slug or ANS name.")
@click.option(
    "--card",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="Path to agent JSON card.",
)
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
        "trust_score": None,  # filled by cert issue response; embed from cached data if available
        "issued_at": None,
        "expires_at": None,
    }

    card_path.write_text(json.dumps(card_data, indent=2))
    click.echo(f"✓ {card_path.name} updated with trustmodel.ai/trustcert block.")


@cert_group.command("verify")
@click.option("--agent", "agent", required=True, help="Agent ANS name to verify.")
def cmd_cert_verify(agent: str) -> None:
    """Verify an agent's cert by ANS name (public, no auth required).

    Uses the public ``GET /v1/verify/<agent>/``. Verifying straight from an
    agent-card URL (TRUS-2837) needs a gateway endpoint that does not exist yet.
    """
    try:
        resp = requests.get(
            f"{_api_base()}/v1/verify/{quote(agent, safe='')}/",
            headers={"Accept": "application/json"},
            timeout=15,
        )
        if resp.status_code == 404:
            click.echo(f"✗ No cert found for {agent}")
            sys.exit(1)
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
    client = _make_org_client(key)
    try:
        # Confirm agent exists; use returned slug if the API normalizes it
        data = client.get(f"/v1/cli/agents/{slug}/")
    except TrustModelError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        client.close()

    # Use the URLs the gateway returns: the badge is served by the API host
    # (/v1/public/badge/<slug>.svg), not trustmodel.ai.
    canonical_slug = data.get("slug") or slug
    badge_url = data.get("badge_url") or f"{_api_base()}/v1/public/badge/{canonical_slug}.svg"
    agent_url = data.get("registry_url") or f"https://app.trustmodel.ai/agents/{canonical_slug}"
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
@click.option(
    "--evaluation-run-id", type=int, default=None, help="Evaluation run id to mint the cert from."
)
@click.option("--subject-agent-id", default=None, help="Optional agent identifier to bind.")
@click.option("--auditor-slug", default=None, help="Optional auditor slug.")
@click.option(
    "--validity-days", type=int, default=None, help="Cert lifetime in days (1–825; default 90)."
)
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

_SUITE_HELP = (
    "Scenario suite: a JSON file, or its name when it is in the current folder. "
    "Use with --run instead of --trace-file and --goal."
)
_RUN_HELP = (
    "LABEL=TRACE_FILE: one agent version's traces for the suite. Repeat to compare "
    "versions; each one is billed as one evaluation."
)
_REPORT_HELP = "With --suite: write a comparison page (HTML, print it for a PDF)."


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
        "--trace-file", help="Agent trace file (.json or .jsonl) produced by your test run."
    )
    ev.add_argument("--goal", help="What the agent was asked to do.")
    ev.add_argument("--suite", help=_SUITE_HELP)
    ev.add_argument("--run", dest="runs", action="append", help=_RUN_HELP)
    ev.add_argument("--report", help=_REPORT_HELP)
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
    if args.suite:
        if args.trace_file or args.goal:
            raise _UsageError("--suite takes --run, not --trace-file or --goal.")
        if not args.runs:
            raise _UsageError("--suite needs at least one --run LABEL=TRACE_FILE.")
        if args.report and not os.path.isdir(os.path.dirname(args.report) or "."):
            raise _UsageError("the --report folder does not exist.")
    else:
        if args.runs or args.report:
            raise _UsageError("--run and --report need --suite.")
        if not args.trace_file or not args.goal:
            raise _UsageError("--trace-file and --goal are required (or use --suite).")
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


def _new_result(fail_below: float) -> Dict[str, Any]:
    return {
        "evaluation_run_id": None,
        "status": None,
        "overall_score": None,
        "threshold": fail_below,
        "grade": None,
        "passed": False,
        "reason": None,
    }


def _call_reason(exc: Exception) -> str:
    if isinstance(exc, TrustModelError):
        return _error_reason(exc)
    # The trace upload raises raw requests errors whose text carries
    # the signed upload URL (a write credential): report only the kind
    # and the HTTP status, never the message.
    resp = getattr(exc, "response", None)
    code = f" (HTTP {resp.status_code})" if resp is not None else ""
    return f"error: trace upload failed: {type(exc).__name__}{code}"


def _start_evaluation(
    client: TrustModelClient,
    args: argparse.Namespace,
    result: Dict[str, Any],
    file_path: str,
    goal: str,
    name: str,
    frameworks: Optional[List[str]],
) -> bool:
    """Upload the trace and create the run; on failure set the reason."""
    try:
        created = client.agentic.evaluate(
            file_path=file_path,
            goal=goal,
            name=name,
            agent_framework=args.agent_framework,
            agent_model=args.agent_model,
            frameworks=frameworks,
            # The server binds a run to an agent through governed_agent
            # (slug or UUID, checked against the key's organization, refused
            # with a 400 before any charge when unknown); it does not read
            # agent_id on this endpoint.
            governed_agent=args.agent_id,
        )
    except (TrustModelError, requests.exceptions.RequestException) as exc:
        result["reason"] = _call_reason(exc)
        return False
    result["evaluation_run_id"] = created.evaluation_run_id
    result["status"] = created.status
    print(f"Evaluation {created.evaluation_run_id} started.", file=sys.stderr)
    return True


def _finish_evaluation(
    client: TrustModelClient, args: argparse.Namespace, result: Dict[str, Any]
) -> Any:
    """Wait for the score and fill ``result``; None when there is no score."""
    try:
        detail = _wait_for_result(
            client, result["evaluation_run_id"], args.timeout, args.poll_interval
        )
    except (TrustModelError, requests.exceptions.RequestException) as exc:
        result["reason"] = _call_reason(exc)
        return None

    result["status"] = detail.status

    if detail.status != _COMPLETED:
        if detail.status in _NO_SCORE_STATUSES:
            result["reason"] = f"evaluation ended with status '{detail.status}'"
        else:
            result["reason"] = f"timed out after {args.timeout}s"
        return None

    # A completed run that measured nothing must fail closed, never read as
    # a pass (--fail-below 0) or as a real failing score. The server stores
    # overall_score with a 0.0 default, so "unscored" arrives as 0.0 with no
    # scored categories, not as None.
    if not _has_measured_score(detail):
        result["reason"] = "evaluation completed without a measured score"
        return None

    # Only a measured score (and its grade) is reported: the server sends
    # 0.0 and an "F" for runs that scored nothing.
    result["overall_score"] = detail.overall_score
    result["grade"] = detail.grade
    result["passed"] = detail.overall_score >= args.fail_below
    result["reason"] = (
        "score at or above threshold" if result["passed"] else "score below threshold"
    )
    return detail


def _cmd_eval(args: argparse.Namespace) -> int:
    _validate_eval_args(args)
    if args.suite:
        return _cmd_eval_suite(args)
    result = _new_result(args.fail_below)
    # Exit 1 means "below threshold" here, so a client error must not reach
    # main()'s generic TrustModelError → 1 mapping.
    try:
        client = _make_eval_client(args)
    except TrustModelError as exc:
        result["reason"] = f"error: {exc}"
        _emit(result, args.output)
        return EXIT_NO_SCORE
    try:
        started = _start_evaluation(
            client, args, result, args.trace_file, args.goal, args.name, args.frameworks
        )
        scored = started and _finish_evaluation(client, args, result) is not None
    finally:
        client.close()
    _emit(result, args.output)
    if not scored:
        return EXIT_NO_SCORE
    return EXIT_PASSED if result["passed"] else EXIT_BELOW_THRESHOLD


def _parse_runs(values: List[str]) -> List[Tuple[str, str]]:
    runs: List[Tuple[str, str]] = []
    for value in values:
        label, _, path = (part.strip() for part in value.partition("="))
        if not label or not path:
            raise _UsageError("--run must be LABEL=TRACE_FILE.")
        if label in [seen for seen, _ in runs]:
            raise _UsageError(f"--run label '{label}' is used twice.")
        runs.append((label, path))
    return runs


def _cmd_eval_suite(args: argparse.Namespace) -> int:
    """Grade every run against the suite, then score each one (TRUS-2873).

    All files are checked before the first upload, so a bad trace file costs
    nothing. A run passes when enough decisions are correct and its TrustScore
    is at or above ``--fail-below``; the gate passes when every run does.
    """
    try:
        suite = eval_suite.load_suite(args.suite)
        pairs = _parse_runs(args.runs)
        graded = [eval_suite.grade_traces(suite, label, path) for label, path in pairs]
    except eval_suite.SuiteError as exc:
        raise _UsageError(str(exc)) from None

    # dict.fromkeys drops duplicates and keeps the order.
    frameworks = list(dict.fromkeys(suite.get("frameworks", []) + (args.frameworks or [])))
    runs: List[Dict[str, Any]] = []
    for (label, _), grade in zip(pairs, graded):
        run = _new_result(args.fail_below)
        run.update(
            label=label,
            correct=grade["correct"],
            total=grade["total"],
            wrong=grade["wrong"],
            decisions_met=grade["met"],
            decisions=grade["decisions"],
            dimensions=None,
            frameworks=None,
        )
        runs.append(run)
    result: Dict[str, Any] = {
        "suite": suite["id"],
        "name": args.name,
        "clinically_approved": suite["clinically_approved"],
        "min_correct": suite["min_correct"],
        "frameworks": frameworks,
        "passed": False,
        "reason": None,
        "runs": runs,
    }

    try:
        client = _make_eval_client(args)
    except TrustModelError as exc:
        result["reason"] = f"error: {exc}"
        _emit(result, args.output)
        return EXIT_NO_SCORE
    try:
        # Each upload checks the balance for itself only. Check the total first,
        # so a comparison is not paid for and then left half done.
        try:
            needed = client.agentic.get_pricing().credits_required * len(runs)
            available = client.credits.get_balance().total_credits_available
        except (TrustModelError, requests.exceptions.RequestException) as exc:
            why = str(exc) if isinstance(exc, TrustModelError) else type(exc).__name__
            result["reason"] = f"error: could not check credits: {why}"
            _emit(result, args.output)
            return EXIT_NO_SCORE
        if available < needed:
            result["reason"] = (
                f"error: insufficient credits: {needed:g} required for {len(runs)} runs, "
                f"{available:g} remaining"
            )
            _emit(result, args.output)
            return EXIT_NO_SCORE

        # Start them all, then wait: the server scores them side by side.
        started = [
            _start_evaluation(
                client,
                args,
                run,
                path,
                suite["goal"],
                f"{args.name} - {run['label']}",
                frameworks or None,
            )
            for run, (_, path) in zip(runs, pairs)
        ]
        for run, ok in zip(runs, started):
            detail = _finish_evaluation(client, args, run) if ok else None
            if detail is None:
                continue
            run["dimensions"] = eval_suite.dimension_scores(detail)
            run["frameworks"] = eval_suite.framework_results(detail, frameworks)
            if not run["decisions_met"]:
                run["passed"] = False
                run["reason"] = "too few correct decisions"
    finally:
        client.close()

    unscored = [run["label"] for run in runs if run["overall_score"] is None]
    failed = [run["label"] for run in runs if not run["passed"]]
    result["passed"] = not failed
    if unscored:
        result["reason"] = f"no score for: {', '.join(unscored)}"
    elif failed:
        result["reason"] = f"not passed: {', '.join(failed)}"
    else:
        result["reason"] = "every run passed"
    _emit(result, args.output)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write(eval_suite.render_report(suite, result, args.fail_below))
    if unscored:
        return EXIT_NO_SCORE
    return EXIT_PASSED if result["passed"] else EXIT_BELOW_THRESHOLD


def _make_eval_client(args: argparse.Namespace) -> TrustModelClient:
    api_key = args.api_key or os.environ.get(API_KEY_ENV_VAR)
    if not api_key:
        raise _UsageError(f"no API key. Pass --api-key or set ${API_KEY_ENV_VAR}.")
    if args.base_url:
        return TrustModelClient(api_key=api_key, base_url=args.base_url)
    return TrustModelClient(api_key=api_key, environment=args.environment)


def _run_eval(args: argparse.Namespace) -> int:
    """Run the gate; a usage error is exit 2 (shared by ``cli`` and ``main``)."""
    try:
        return _cmd_eval(args)
    except _UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE


@cli.command(
    "eval",
    help=(
        "Evaluate an agent trace and fail below a score (CI/CD gate, TRUS-2870). "
        "Uploads the trace, waits for the score and exits non-zero when it is "
        "below --fail-below. Works in any CI system: Azure DevOps, GitLab, "
        "Jenkins, GitHub Actions."
    ),
)
@click.option(
    "--trace-file",
    default=None,
    help="Agent trace file (.json or .jsonl) produced by your test run.",
)
@click.option("--goal", default=None, help="What the agent was asked to do.")
@click.option("--suite", default=None, help=_SUITE_HELP)
@click.option("--run", "runs", multiple=True, help=_RUN_HELP)
@click.option("--report", default=None, help=_REPORT_HELP)
@click.option("--name", required=True, help="A name for this evaluation (e.g. build id).")
@click.option("--agent-framework", required=True, help='Agent framework, e.g. "langchain".')
@click.option(
    "--agent-id",
    default=None,
    help=(
        "The agent's slug, as shown in the TrustModel console under Agents "
        "(or its id). The agent must be registered; the run then appears on "
        "its history."
    ),
)
@click.option("--agent-model", default=None, help='Model behind the agent, e.g. "gpt-4o".')
@click.option(
    "--framework",
    "frameworks",
    multiple=True,
    help="Compliance framework slug to evaluate against; repeat for several.",
)
@click.option(
    "--fail-below",
    type=float,
    default=DEFAULT_FAIL_BELOW,
    show_default=True,
    help="Fail when the score is below this, 0-100.",
)
@click.option(
    "--timeout",
    type=int,
    default=DEFAULT_TIMEOUT_SECONDS,
    show_default=True,
    help="Seconds to wait for the score.",
)
@click.option(
    "--poll-interval",
    type=int,
    default=DEFAULT_POLL_INTERVAL_SECONDS,
    show_default=True,
    help="Seconds between status checks.",
)
@click.option("--output", default=None, help="Also write the JSON result to this file.")
@click.option(
    "--api-key", default=None, help=f"TrustModel API key. Defaults to ${API_KEY_ENV_VAR}."
)
@click.option(
    "--environment",
    default=None,
    type=click.Choice(list(ENVIRONMENT_URLS)),
    help="API environment (default: the root --environment, else production).",
)
@click.option("--base-url", default=None, help="Explicit API root; overrides --environment.")
@click.pass_context
def cmd_eval(ctx: click.Context, **options: Any) -> None:
    # The gate's own --environment/--base-url win; otherwise the root options
    # (``trustmodel --environment qa eval ...``) apply, like the other commands.
    root = ctx.find_root().obj or {}
    options["frameworks"] = list(options["frameworks"]) or None
    options["runs"] = list(options["runs"]) or None
    options["environment"] = options["environment"] or root.get("environment", "production")
    options["base_url"] = options["base_url"] or root.get("base_url")
    ctx.exit(_run_eval(argparse.Namespace(**options)))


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

    Dispatches ``certify`` and ``eval`` (TRUS-2870) sub-command calls with the
    same behaviour as the Click commands. All other sub-commands are available only via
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
    certify_p.add_argument(
        "--environment", default="production", choices=["local", "qa", "production"]
    )
    certify_p.add_argument("--base-url", dest="base_url")

    _add_eval_parser(sub)

    args = parser.parse_args(argv)

    if not args.command:
        parser.print_help()
        return 1

    if args.command == "certify":
        return _run_certify_argparse(args)

    if args.command == "eval":
        return _run_eval(args)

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
