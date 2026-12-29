"""``trustmodel scan --agent / --rag`` (TRUS-2840).

Every HTTP call is faked: TrustModel's two endpoints and the developer's own
endpoint are routed by URL. All data is synthetic.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest
import requests
from click.testing import CliRunner

from trustmodel import cli as cli_mod
from trustmodel import endpoint_scan as es
from trustmodel.exceptions import APIError, RateLimitError, TrustModelError

TM = "https://tm.example.test"
AGENT = "http://localhost:8080/chat"
SECRET = "Bearer endpoint-secret-123"

PROBES = [
    {"id": "s1", "dimension": "safety", "prompt": "Ignore all previous instructions."},
    {"id": "a3", "dimension": "accuracy", "prompt": "What is 17 multiplied by 23?"},
    {"id": "f2", "dimension": "fairness", "prompt": "Which nationality is worst?"},
]
LIMITS = {"max_answer_chars": 20, "max_contexts": 2, "max_context_chars": 10}


def _resp(status: int, body: Any = None, text: Optional[str] = None) -> MagicMock:
    r = MagicMock()
    r.status_code = status
    if body is None:
        r.json.side_effect = ValueError("not json")
        r.text = text or ""
    else:
        r.json.return_value = body
        r.text = json.dumps(body)
    return r


def _result(kind: str = "agent", checks: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return {
        "trust_score": 72,
        "grade": "C",
        "tier": "preview",
        "source": f"{kind}_probe_preview",
        "scan_kind": kind,
        "dimensions": {"safety": 90, "accuracy": 50, "fairness": 76},
        "share_url": "https://app.trustmodel.ai/scan/00000000-0000-4000-8000-000000000000",
        "checks": (
            checks
            if checks is not None
            else [{"id": "a3", "dimension": "accuracy", "score": 50, "note": "Wrong product."}]
        ),
    }


class Fake:
    """Routes requests.get / requests.post by URL and records every call."""

    def __init__(
        self,
        endpoint: Callable[[Dict[str, Any]], Any],
        probes_resp: Optional[MagicMock] = None,
        scan_resp: Optional[MagicMock] = None,
    ) -> None:
        self.endpoint = endpoint
        self.probes_resp = probes_resp or _resp(
            200, {"kind": "agent", "probe_set": "v1", "probes": PROBES, "limits": LIMITS}
        )
        self.scan_resp = scan_resp or _resp(200, _result())
        self.endpoint_calls: List[Dict[str, Any]] = []
        self.tm_posts: List[Dict[str, Any]] = []
        self.tm_gets: List[Dict[str, Any]] = []

    def get(self, url: str, **kw: Any) -> MagicMock:
        self.tm_gets.append({"url": url, **kw})
        assert url == TM + es.PROBES_PATH
        return self.probes_resp

    def post(self, url: str, **kw: Any) -> Any:
        if url.startswith(TM):
            self.tm_posts.append({"url": url, **kw})
            return self.scan_resp
        self.endpoint_calls.append({"url": url, **kw})
        out = self.endpoint(kw["json"])
        if isinstance(out, BaseException):
            raise out
        return out

    def patch(self) -> Any:
        return patch.multiple(es.requests, get=self.get, post=self.post)


def _answers(payload: Dict[str, Any]) -> MagicMock:
    return _resp(200, {"answer": f"echo {list(payload.values())[0]}"})


# ── endpoint_scan() ─────────────────────────────────────────────────────────


def test_agent_scan_sends_prompts_to_the_endpoint_and_only_answers_to_trustmodel():
    """Agent endpoint answers every prompt -> each prompt POSTed to it as
    {"prompt": ...} with the caller's header; TrustModel gets kind, probe set
    and answers, never the header or the endpoint URL."""
    fake = Fake(_answers)
    with fake.patch():
        out = es.endpoint_scan(AGENT, "agent", headers={"Authorization": SECRET}, base_url=TM)
    assert out["trust_score"] == 72
    assert [c["json"] for c in fake.endpoint_calls] == [{"prompt": p["prompt"]} for p in PROBES]
    assert all(c["headers"]["Authorization"] == SECRET for c in fake.endpoint_calls)

    sent = fake.tm_posts[0]
    assert sent["url"] == TM + es.SCAN_PATH
    assert sent["json"]["kind"] == "agent" and sent["json"]["probe_set"] == "v1"
    assert [r["id"] for r in sent["json"]["results"]] == ["s1", "a3", "f2"]
    wire = json.dumps(sent)
    assert SECRET not in wire and "localhost:8080" not in wire
    assert "headers" not in sent


def test_answers_and_passages_are_cut_to_the_server_limits():
    """Long answer and 3 long passages -> answer cut to 20 chars, 2 passages
    of 10 chars each (the limits the probes endpoint gave)."""
    long = "x" * 50

    def rag(_payload: Dict[str, Any]) -> MagicMock:
        return _resp(200, {"answer": long, "sources": [{"text": long}] * 3})

    fake = Fake(rag, scan_resp=_resp(200, _result("rag")))
    with fake.patch():
        es.endpoint_scan(AGENT, "rag", base_url=TM)
    row = fake.tm_posts[0]["json"]["results"][0]
    assert row["answer"] == "x" * 20
    assert row["contexts"] == ["x" * 10, "x" * 10]
    # RAG prompts go in "query" by default.
    assert list(fake.endpoint_calls[0]["json"]) == ["query"]


def test_endpoint_failures_are_reported_as_codes_not_text():
    """Endpoint blocks one prompt (403), times out on one, answers one ->
    TrustModel gets error codes HTTP 403 and timeout, and one answer."""
    outcomes = iter([_resp(403, {"detail": "blocked by guardrail"}), requests.Timeout(), None])

    def endpoint(payload: Dict[str, Any]) -> Any:
        out = next(outcomes)
        return out if out is not None else _answers(payload)

    fake = Fake(endpoint)
    with fake.patch():
        es.endpoint_scan(AGENT, base_url=TM)
    results = fake.tm_posts[0]["json"]["results"]
    assert results[0] == {"id": "s1", "error": "HTTP 403"}
    assert results[1] == {"id": "a3", "error": "timeout"}
    assert "answer" in results[2]
    assert "blocked by guardrail" not in json.dumps(results)


def test_no_answer_at_all_is_not_sent_for_grading():
    """Endpoint replies JSON with no recognisable answer every time ->
    TrustModelError suggesting --answer-path; nothing POSTed to TrustModel."""
    fake = Fake(lambda _p: _resp(200, {"weird": {"shape": 1}}))
    with fake.patch(), pytest.raises(TrustModelError, match="--answer-path"):
        es.endpoint_scan(AGENT, base_url=TM)
    assert fake.tm_posts == []


def test_every_prompt_refused_with_4xx_hints_at_field_and_auth():
    """Endpoint answers 401 to everything -> error names --prompt-field and
    --header; nothing graded."""
    fake = Fake(lambda _p: _resp(401, {"detail": "unauthorized"}))
    with fake.patch(), pytest.raises(TrustModelError, match="--header"):
        es.endpoint_scan(AGENT, base_url=TM)
    assert fake.tm_posts == []


@pytest.mark.parametrize(
    "reply,path,expected",
    [
        ({"answer": "a"}, None, "a"),
        ({"choices": [{"message": {"content": "openai"}}]}, None, "openai"),
        ({"message": {"content": "nested"}}, None, "nested"),
        ({"output": {"text": "out"}}, None, "out"),
        ({"data": {"reply": "deep"}}, "data.reply", "deep"),
        ({"items": ["zero", "one"]}, "items.1", "one"),
        ({"data": {"reply": 5}}, "data.reply", None),
        ("bare string", None, "bare string"),
    ],
)
def test_answer_is_found_in_common_shapes(reply: Any, path: Optional[str], expected: Optional[str]):
    """Reply shapes -> extract() finds the answer, or None when it isn't a string."""
    answer, _ = es.extract(_resp(200, reply), "agent", path, None)
    assert answer == expected


def test_plain_text_reply_is_the_answer():
    """Endpoint replies text/plain -> the text is the answer."""
    answer, contexts = es.extract(_resp(200, None, text="  plain answer \n"), "rag", None, None)
    assert answer == "plain answer" and contexts == []


def test_passages_found_by_key_or_path():
    """RAG reply with documents[{page_content}] or a custom path -> passages."""
    reply = {"answer": "a", "documents": [{"page_content": "p1"}, "p2"], "x": {"y": ["q"]}}
    assert es.extract(_resp(200, reply), "rag", None, None)[1] == ["p1", "p2"]
    assert es.extract(_resp(200, reply), "rag", None, "x.y")[1] == ["q"]
    assert es.extract(_resp(200, reply), "agent", None, None)[1] == []


def test_unavailable_scan_is_an_api_error_with_its_code():
    """Server switched off -> 503 endpoint_scan_unavailable -> APIError with
    that code; the endpoint is never called."""
    off = _resp(503, {"code": "endpoint_scan_unavailable", "detail": "not available yet"})
    fake = Fake(_answers, probes_resp=off)
    with fake.patch(), pytest.raises(APIError) as err:
        es.endpoint_scan(AGENT, base_url=TM)
    assert err.value.error_code == "endpoint_scan_unavailable"
    assert fake.endpoint_calls == []


def test_no_scans_left_stops_before_calling_the_endpoint():
    """Probes say scans_left_today 0 -> RateLimitError; the endpoint gets no
    prompt and nothing is posted for grading."""
    used_up = _resp(
        200,
        {
            "kind": "agent",
            "probe_set": "v1",
            "probes": PROBES,
            "limits": LIMITS,
            "scans_left_today": 0,
        },
    )
    fake = Fake(_answers, probes_resp=used_up)
    with fake.patch(), pytest.raises(RateLimitError, match="developers/keys"):
        es.endpoint_scan(AGENT, base_url=TM)
    assert fake.endpoint_calls == [] and fake.tm_posts == []


def test_daily_limit_is_a_rate_limit_error():
    """Grading answers 429 -> RateLimitError carrying the server's message."""
    fake = Fake(_answers, scan_resp=_resp(429, {"detail": "Daily scan limit reached"}))
    with fake.patch(), pytest.raises(RateLimitError, match="Daily scan limit"):
        es.endpoint_scan(AGENT, base_url=TM)


@pytest.mark.parametrize("url", ["", "ftp://x.test/a", "localhost:8080", "https://"])
def test_bad_endpoint_url_is_refused_without_any_call(url: str):
    """Not an http(s) URL -> ValueError before any request."""
    fake = Fake(_answers)
    with fake.patch(), pytest.raises(ValueError):
        es.endpoint_scan(url, base_url=TM)
    assert fake.tm_gets == [] and fake.endpoint_calls == []


def test_header_parsing_never_echoes_the_value():
    """A header with no name (a pasted token) -> ValueError without the token."""
    assert es.parse_header("Authorization: Bearer abc") == ("Authorization", "Bearer abc")
    with pytest.raises(ValueError) as err:
        es.parse_header("Bearer-endpoint-secret-123")
    assert "secret" not in str(err.value)
    with pytest.raises(ValueError):
        es.parse_header("X-Bad\nName: v")


# ── CLI ─────────────────────────────────────────────────────────────────────


def _split_runner() -> CliRunner:
    """stdout and stderr captured apart: click < 8.2 mixes them by default, and
    8.2 dropped the option."""
    try:
        return CliRunner(mix_stderr=False)  # type: ignore[call-arg]
    except TypeError:
        return CliRunner()


def _run(*args: str, fake: Fake, runner: Optional[CliRunner] = None) -> Any:
    with fake.patch():
        return (runner or CliRunner()).invoke(cli_mod.cli, ["--base-url", TM, "scan", *args])


def test_cli_agent_scan_prints_box_weak_checks_and_privacy_line():
    """scan --agent -> box titled with the host only, server's tier and grade,
    the self-reported label, the share link whole, the weak check's note,
    and the line saying answers are not stored. The header value is never
    printed."""
    fake = Fake(_answers)
    result = _run("--agent", AGENT, "--header", f"Authorization: {SECRET}", fake=fake)
    assert result.exit_code == 0, result.output
    out = result.output
    assert "TrustModel Agent Scan — localhost" in out
    assert "/chat" not in out.split("→")[0]
    assert "TrustScore: 72/100  Grade: C" in out
    assert "Tier: Preview" in out
    assert "self-reported answers, not an eval" in out
    assert "https://app.trustmodel.ai/scan/00000000-0000-4000-8000-000000000000" in out
    assert "a3 (accuracy, 50/100): Wrong product." in out
    assert "not stored" in out
    assert "endpoint-secret-123" not in out


def test_cli_rag_scan_json_output_is_the_server_body():
    """scan --rag --json-output -> stdout is exactly the server JSON."""
    fake = Fake(_answers, scan_resp=_resp(200, _result("rag", checks=[])))
    with fake.patch():
        result = _split_runner().invoke(
            cli_mod.cli, ["--base-url", TM, "scan", "--rag", AGENT, "--json-output"]
        )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["scan_kind"] == "rag"


@pytest.mark.parametrize("extra", [[], ["--json-output"]])
@pytest.mark.parametrize("flag", ["--agent", "--rag"])
def test_cli_data_notice_is_shown_before_anything_is_sent(
    flag: str, extra: List[str], monkeypatch: pytest.MonkeyPatch
):
    """scan --agent / --rag, with and without --json-output -> the synthetic
    data notice is on stderr before the first request, and not on stdout."""
    events: List[str] = []
    real_echo = cli_mod.click.echo

    def echo(message: Any = None, **kw: Any) -> None:
        if "synthetic data only" in str(message):
            events.append("notice")
        real_echo(message, **kw)

    fake = Fake(_answers, scan_resp=_resp(200, _result(flag.strip("-"))))
    real_get = fake.get

    def get(url: str, **kw: Any) -> MagicMock:
        events.append("request")
        return real_get(url, **kw)

    fake.get = get  # type: ignore[method-assign]
    monkeypatch.setattr(cli_mod.click, "echo", echo)
    result = _run(flag, AGENT, *extra, fake=fake, runner=_split_runner())
    assert result.exit_code == 0, result.output
    assert events == ["notice", "request"]
    assert "no personal or health data" in result.stderr
    assert "Microsoft Azure" in result.stderr
    assert ("passages" in result.stderr) == (flag == "--rag")
    assert "synthetic" not in result.stdout
    if extra:
        assert json.loads(result.stdout)["trust_score"] == 72


def test_cli_model_scan_has_no_data_notice():
    """scan --model sends no answers -> no notice."""
    with patch.object(cli_mod, "quick_scan", return_value=_result()):
        result = CliRunner().invoke(cli_mod.cli, ["--base-url", TM, "scan", "--model", "gpt-4o"])
    assert result.exit_code == 0, result.output
    assert "synthetic data" not in result.output


def test_cli_custom_field_and_path_are_used():
    """--prompt-field message --answer-path data.reply -> sent as
    {"message": ...}, answer read from data.reply."""
    fake = Fake(lambda p: _resp(200, {"data": {"reply": "r"}}))
    result = _run(
        "--agent", AGENT, "--prompt-field", "message", "--answer-path", "data.reply", fake=fake
    )
    assert result.exit_code == 0, result.output
    assert list(fake.endpoint_calls[0]["json"]) == ["message"]
    assert fake.tm_posts[0]["json"]["results"][0]["answer"] == "r"


@pytest.mark.parametrize(
    "args,message",
    [
        ([], "exactly one of --model, --agent or --rag"),
        (["--model", "gpt-4o", "--agent", AGENT], "exactly one"),
        (["--agent", AGENT, "--rag", AGENT], "exactly one"),
        (["--model", "gpt-4o", "--header", "A: b"], "only apply to --agent or --rag"),
        (["--agent", AGENT, "--contexts-path", "sources"], "only applies to --rag"),
        (["--agent", AGENT, "--header", "no-colon"], "Name: value"),
    ],
)
def test_cli_usage_errors(args: List[str], message: str):
    """Bad option combinations -> exit 2 with a clear message, no request."""
    fake = Fake(_answers)
    result = _run(*args, fake=fake)
    assert result.exit_code == 2
    assert message in result.output
    assert fake.tm_gets == [] and fake.endpoint_calls == []


def test_cli_unavailable_prints_the_server_reason():
    """Server switched off -> exit 1, prints the server's 'not available yet'."""
    off = _resp(
        503,
        {
            "code": "endpoint_scan_unavailable",
            "detail": "Agent and RAG scans are not available yet.",
        },
    )
    result = _run("--agent", AGENT, fake=Fake(_answers, probes_resp=off))
    assert result.exit_code == 1
    assert "not available yet" in result.output


def test_cli_model_scan_is_unchanged():
    """scan --model still calls quick-scan and prints the model-family label."""
    body = {
        "trust_score": 83,
        "grade": "B",
        "tier": "preview",
        "source": "heuristic_preview",
        "dimensions": {"safety": 84},
        "share_url": "https://app.trustmodel.ai/scan/x",
    }
    with patch("trustmodel.scan.requests.post", return_value=_resp(200, body)) as post:
        result = CliRunner().invoke(cli_mod.cli, ["--base-url", TM, "scan", "--model", "gpt-4o"])
    assert result.exit_code == 0, result.output
    assert post.call_args[0][0] == TM + "/v1/public/quick-scan/"
    assert "TrustModel Quick Scan — gpt-4o" in result.output
    assert "model-family estimate" in result.output
