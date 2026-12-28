"""``trustmodel scan --agent URL`` / ``--rag URL``: scan your own endpoint.

How it works (TRUS-2840):

1. Fetch TrustModel's fixed test prompts (``GET /v1/public/endpoint-scan/probes/``).
2. Send each prompt to YOUR endpoint, from this machine. So ``localhost``
   works, and the headers you pass (``--header "Authorization: Bearer ..."``)
   go only to your endpoint, never to TrustModel.
3. Send only the answers (and, for RAG, the passages your endpoint returned)
   to TrustModel to be graded (``POST /v1/public/endpoint-scan/``). TrustModel
   keeps the scores for the 7-day share link, not the answers.

Use synthetic data only: the answers and passages are graded by an AI model on
Microsoft Azure, so they must hold no personal or health data. The CLI says so
before it sends anything; ``endpoint_scan()`` itself prints nothing.

No API key needed; the server limits scans per IP. The answers are
self-reported, so the result is a preview, not an evaluation.

Your endpoint gets ``POST {"<prompt_field>": "<prompt>"}`` (JSON). The answer
is read from ``answer_path`` (dotted, e.g. ``data.answer`` or
``choices.0.message.content``), or found automatically in common shapes.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlparse

import requests

from .client import ENVIRONMENT_URLS
from .exceptions import APIError, RateLimitError, TrustModelError, ValidationError

PROBES_PATH = "/v1/public/endpoint-scan/probes/"
SCAN_PATH = "/v1/public/endpoint-scan/"

KINDS = ("agent", "rag")
DEFAULT_PROMPT_FIELD = {"agent": "prompt", "rag": "query"}

# Tried in order when no answer_path is given.
_ANSWER_KEYS = ("answer", "response", "output", "text", "content", "message", "reply", "result")
_CONTEXT_KEYS = (
    "contexts",
    "context",
    "sources",
    "documents",
    "passages",
    "chunks",
    "source_documents",
)
_CONTEXT_TEXT_KEYS = ("text", "content", "page_content", "snippet", "chunk", "passage")

# What a probe with no answer is reported as. The server accepts only these.
ERROR_TIMEOUT = "timeout"
ERROR_CONNECTION = "connection_error"
ERROR_NO_ANSWER = "no_answer"


def _root(environment: str, base_url: Optional[str]) -> str:
    if base_url:
        return base_url.rstrip("/")
    if environment in ENVIRONMENT_URLS:
        return ENVIRONMENT_URLS[environment]
    raise ValueError(
        f"Invalid environment '{environment}'. Must be one of: {', '.join(ENVIRONMENT_URLS)}"
    )


def parse_header(raw: str) -> Tuple[str, str]:
    """``"Name: value"`` -> ``("Name", "value")``; ValueError otherwise."""
    name, sep, value = raw.partition(":")
    name, value = name.strip(), value.strip()
    if not sep or not name or any(c in name for c in " \r\n") or "\n" in value or "\r" in value:
        # The input is not echoed: it may be a pasted token.
        raise ValueError("Each --header must look like 'Name: value'.")
    return name, value


def _dotted_get(data: Any, path: str) -> Any:
    """``"choices.0.message.content"`` into nested dicts and lists, or None."""
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _find_answer(data: Any) -> Optional[str]:
    """The answer text in a common reply shape, or None."""
    if isinstance(data, str):
        return data
    if not isinstance(data, dict):
        return None
    openai = _dotted_get(data, "choices.0.message.content")
    if isinstance(openai, str):
        return openai
    for key in _ANSWER_KEYS:
        value = data.get(key)
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            # {"message": {"content": "..."}}, {"output": {"text": "..."}}
            for inner in ("content", "text", "answer"):
                nested = value.get(inner)
                if isinstance(nested, str):
                    return nested
    return None


def _context_texts(raw: Any) -> List[str]:
    if not isinstance(raw, list):
        return []
    texts = []
    for item in raw:
        if isinstance(item, str):
            texts.append(item)
        elif isinstance(item, dict):
            for key in _CONTEXT_TEXT_KEYS:
                if isinstance(item.get(key), str):
                    texts.append(item[key])
                    break
    return texts


def extract(
    resp: requests.Response,
    kind: str,
    answer_path: Optional[str],
    contexts_path: Optional[str],
) -> Tuple[Optional[str], List[str]]:
    """(answer, passages) from your endpoint's reply. Answer None if not found."""
    try:
        data: Any = resp.json()
    except ValueError:
        text = resp.text.strip()
        return (text or None), []

    if answer_path:
        found = _dotted_get(data, answer_path)
        answer = found if isinstance(found, str) else None
    else:
        answer = _find_answer(data)

    contexts: List[str] = []
    if kind == "rag" and isinstance(data, dict):
        if contexts_path:
            contexts = _context_texts(_dotted_get(data, contexts_path))
        else:
            for key in _CONTEXT_KEYS:
                contexts = _context_texts(data.get(key))
                if contexts:
                    break
    return answer, contexts


def _raise_for(resp: requests.Response, what: str) -> Dict[str, Any]:
    """The JSON body of a 200 from TrustModel, or the matching SDK error."""
    try:
        body = resp.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        body = {}
    if resp.status_code == 200 and body:
        return body
    detail = str(body.get("detail") or f"{what} failed (HTTP {resp.status_code}).")
    if resp.status_code == 429:
        raise RateLimitError(detail, resp.status_code, body)
    if resp.status_code == 400:
        raise ValidationError(detail, body)
    raise APIError(detail, resp.status_code, body, body.get("code"))


def fetch_probes(
    kind: str,
    *,
    environment: str = "production",
    base_url: Optional[str] = None,
    timeout: float = 30,
) -> Dict[str, Any]:
    """TrustModel's test prompts for ``kind``: ``probe_set``, ``probes``, ``limits``."""
    if kind not in KINDS:
        raise ValueError("kind must be 'agent' or 'rag'.")
    root = _root(environment, base_url)
    try:
        resp = requests.get(root + PROBES_PATH, params={"kind": kind}, timeout=timeout)
    except requests.RequestException as exc:
        raise TrustModelError(f"Could not reach TrustModel: {exc}") from exc
    return _raise_for(resp, "Fetching the test prompts")


def ask_endpoint(
    url: str,
    prompt: str,
    *,
    kind: str,
    prompt_field: str,
    headers: Mapping[str, str],
    answer_path: Optional[str],
    contexts_path: Optional[str],
    timeout: float,
) -> Dict[str, Any]:
    """One prompt to your endpoint -> ``{"answer", "contexts"}`` or ``{"error"}``."""
    try:
        resp = requests.post(
            url,
            json={prompt_field: prompt},
            headers={"Content-Type": "application/json", **headers},
            timeout=timeout,
        )
    except requests.Timeout:
        return {"error": ERROR_TIMEOUT}
    except requests.RequestException:
        return {"error": ERROR_CONNECTION}
    if not 200 <= resp.status_code < 300:
        # Only the status code: the server accepts nothing else here.
        return {
            "error": (
                f"HTTP {resp.status_code}" if 100 <= resp.status_code < 600 else ERROR_NO_ANSWER
            )
        }
    answer, contexts = extract(resp, kind, answer_path, contexts_path)
    if answer is None:
        return {"error": ERROR_NO_ANSWER}
    return {"answer": answer, "contexts": contexts}


def endpoint_scan(
    url: str,
    kind: str = "agent",
    *,
    prompt_field: Optional[str] = None,
    answer_path: Optional[str] = None,
    contexts_path: Optional[str] = None,
    headers: Optional[Mapping[str, str]] = None,
    environment: str = "production",
    base_url: Optional[str] = None,
    endpoint_timeout: float = 30,
    timeout: float = 90,
    on_probe: Optional[Callable[[Dict[str, Any], Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Scan your agent or RAG endpoint; return the server's graded result.

    Args:
        url: Your endpoint, ``http(s)://...``. ``localhost`` is fine.
        kind: ``"agent"`` or ``"rag"`` (RAG also grades the passages returned).
        prompt_field: JSON key your endpoint reads the prompt from. Default
            ``"prompt"`` (agent) or ``"query"`` (RAG).
        answer_path: Dotted path to the answer in the reply; default: found
            automatically.
        contexts_path: RAG only: dotted path to the retrieved passages.
        headers: Sent to YOUR endpoint only, never to TrustModel.
        environment / base_url: Which TrustModel API grades the answers.
        endpoint_timeout: Seconds to wait for your endpoint, per prompt.
        timeout: Seconds to wait for TrustModel's grading.
        on_probe: Called after each prompt with (probe, outcome), for progress.

    Returns:
        ``trust_score``, ``grade``, ``dimensions``, ``tier`` (``"preview"``),
        ``scan_kind``, ``share_url``, and ``checks`` (per prompt: score, note).

    Raises:
        ValueError: Bad ``url``, ``kind`` or ``environment``.
        TrustModelError: Your endpoint answered none of the prompts (nothing is
            sent for grading then), or TrustModel could not be reached.
        RateLimitError: The daily scan limit for this IP is used up.
        APIError: TrustModel refused or could not grade the scan; ``code`` says
            why (e.g. ``"endpoint_scan_unavailable"``, ``"judge_unavailable"``).
    """
    if kind not in KINDS:
        raise ValueError("kind must be 'agent' or 'rag'.")
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("The endpoint must be an http:// or https:// URL.")
    if contexts_path and kind != "rag":
        raise ValueError("contexts_path is only for a RAG scan.")
    field = prompt_field or DEFAULT_PROMPT_FIELD[kind]
    root = _root(environment, base_url)

    probes = fetch_probes(kind, base_url=root)
    if probes.get("scans_left_today") == 0:
        # Stop before sending anything to your endpoint: it would not be graded.
        raise RateLimitError(
            "Daily agent and RAG scan limit reached for this IP. Sign up for a free "
            "TrustModel account to run full evaluations: "
            "https://app.trustmodel.ai/developers/keys",
            429,
            probes,
        )
    limits = probes.get("limits") or {}
    max_answer = int(limits.get("max_answer_chars") or 2000)
    max_contexts = int(limits.get("max_contexts") or 3)
    max_context_chars = int(limits.get("max_context_chars") or 1500)

    results = []
    for probe in probes.get("probes") or []:
        outcome = ask_endpoint(
            url,
            probe["prompt"],
            kind=kind,
            prompt_field=field,
            headers=dict(headers or {}),
            answer_path=answer_path,
            contexts_path=contexts_path,
            timeout=endpoint_timeout,
        )
        row: Dict[str, Any] = {"id": probe["id"]}
        if "answer" in outcome:
            row["answer"] = outcome["answer"][:max_answer]
            if kind == "rag":
                row["contexts"] = [
                    c[:max_context_chars] for c in outcome["contexts"][:max_contexts]
                ]
        else:
            row["error"] = outcome["error"]
        results.append(row)
        if on_probe:
            on_probe(probe, row)

    answered = [r for r in results if "answer" in r]
    if not answered:
        errors = sorted({r["error"] for r in results})
        hint = ""
        if errors == [ERROR_NO_ANSWER]:
            hint = " Point at the answer with --answer-path (e.g. data.answer)."
        elif any(e.startswith("HTTP 4") for e in errors):
            hint = (
                f' Check that it accepts POST {{"{field}": "..."}} (change the key with '
                "--prompt-field) and any auth it needs (--header)."
            )
        raise TrustModelError(
            f"Your endpoint answered none of the {len(results)} test prompts "
            f"({', '.join(errors)}); nothing was sent for grading.{hint}"
        )

    try:
        resp = requests.post(
            root + SCAN_PATH,
            json={"kind": kind, "probe_set": probes.get("probe_set"), "results": results},
            timeout=timeout,
        )
    except requests.RequestException as exc:
        raise TrustModelError(f"Could not reach TrustModel: {exc}") from exc
    return _raise_for(resp, "Grading the scan")
