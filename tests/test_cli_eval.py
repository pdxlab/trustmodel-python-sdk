"""Tests for ``trustmodel eval``, the CI/CD gate (TRUS-2870).

Most tests patch the client at ``trustmodel.cli.TrustModelClient`` and assert
args → SDK calls → JSON result + exit code. ``TestEvalRealClient`` runs the real
client and agentic endpoint with only the HTTP layer mocked. All data is
synthetic.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests

from trustmodel.cli import (
    EXIT_BELOW_THRESHOLD,
    EXIT_NO_SCORE,
    EXIT_PASSED,
    EXIT_USAGE,
    main,
)
from trustmodel.exceptions import APIError, InsufficientCreditsError, TrustModelError
from trustmodel.models.agentic import AgenticEvaluation, AgenticEvaluationDetail

GOAL = "Answer a synthetic prior-authorization question"
SIGNED_URL = "https://storage.example.com/upload?sig=SECRET-SAS-TOKEN"


def _created(run_id=42):
    return AgenticEvaluation(evaluation_run_id=run_id, status="processing", message="started")


def _detail(status, score=0.0, run_id=42, pct=0, categories=None):
    """Shaped like aurora-gateway's SDK detail view: overall_score is a
    non-null FloatField (default 0.0), so an unscored run arrives as 0.0 with
    summary.categories_evaluated == 0."""
    if categories is None:
        categories = 3 if score else 0
    completed = status == "completed"
    return AgenticEvaluationDetail(
        id=run_id,
        status=status,
        overall_score=score,
        completion_percentage=pct,
        grade=("B" if score else "F") if completed else None,
        created_at="2026-12-21T00:00:00Z",
        updated_at="2026-12-21T00:00:00Z",
        summary={"overall_score": score or 0.0, "categories_evaluated": categories},
    )


@pytest.fixture
def trace_file(tmp_path):
    path = tmp_path / "trace.json"
    path.write_text(json.dumps({"goal": GOAL, "steps": [{"step_type": "response"}]}))
    return str(path)


@pytest.fixture(autouse=True)
def _api_key(monkeypatch):
    monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-test-key")


@pytest.fixture(autouse=True)
def _no_sleep():
    with patch("trustmodel.cli.time.sleep") as sleep:
        yield sleep


def _args(trace_file, *extra):
    return [
        "eval",
        "--trace-file",
        trace_file,
        "--goal",
        GOAL,
        "--name",
        "build-123",
        "--agent-framework",
        "langchain",
        *extra,
    ]


def _client(*details, created=None):
    client = MagicMock()
    client.agentic.evaluate.return_value = created or _created()
    client.agentic.get.side_effect = list(details)
    return client


def _run(argv, client, capsys):
    with patch("trustmodel.cli.TrustModelClient", return_value=client):
        rc = main(argv)
    return rc, json.loads(capsys.readouterr().out)


class TestEvalGate:
    def test_score_above_threshold_passes(self, trace_file, capsys, tmp_path, _no_sleep):
        client = _client(_detail("running", pct=50), _detail("completed", 82.5, pct=100))
        out_file = tmp_path / "result.json"
        rc, out = _run(
            _args(
                trace_file,
                "--agent-id",
                "kairos-claims-agent",
                "--agent-model",
                "gpt-4o",
                "--framework",
                "owasp-asi",
                "--framework",
                "nist-ai-rmf",
                "--poll-interval",
                "7",
                "--output",
                str(out_file),
            ),
            client,
            capsys,
        )
        assert rc == EXIT_PASSED
        assert out == {
            "evaluation_run_id": 42,
            "status": "completed",
            "overall_score": 82.5,
            "threshold": 70.0,
            "grade": "B",
            "passed": True,
            "reason": "score at or above threshold",
        }
        assert json.loads(out_file.read_text()) == out
        kwargs = client.agentic.evaluate.call_args[1]
        assert kwargs["file_path"] == trace_file
        assert kwargs["agent_framework"] == "langchain"
        assert kwargs["governed_agent"] == "kairos-claims-agent"
        assert "agent_id" not in kwargs
        assert kwargs["agent_model"] == "gpt-4o"
        assert kwargs["frameworks"] == ["owasp-asi", "nist-ai-rmf"]
        client.agentic.get.assert_called_with(42)
        _no_sleep.assert_called_once_with(7)
        client.close.assert_called_once()

    def test_score_below_threshold_fails(self, trace_file, capsys):
        rc, out = _run(_args(trace_file), _client(_detail("completed", 65.0)), capsys)
        assert rc == EXIT_BELOW_THRESHOLD
        assert out["passed"] is False
        assert out["reason"] == "score below threshold"

    def test_score_equal_to_threshold_passes(self, trace_file, capsys):
        rc, out = _run(
            _args(trace_file, "--fail-below", "80"), _client(_detail("completed", 80.0)), capsys
        )
        assert rc == EXIT_PASSED
        assert out["threshold"] == 80.0

    def test_measured_zero_is_a_failing_score_not_missing(self, trace_file, capsys):
        rc, out = _run(_args(trace_file), _client(_detail("completed", 0.0, categories=3)), capsys)
        assert rc == EXIT_BELOW_THRESHOLD
        assert out["overall_score"] == 0.0

    @pytest.mark.parametrize("threshold", ["70", "0"])
    def test_server_shaped_unscored_run_is_no_score(self, trace_file, capsys, threshold):
        # The server's unscored shape: 0.0 with no scored categories. It must
        # never read as below threshold, and never as a pass at --fail-below 0.
        rc, out = _run(
            _args(trace_file, "--fail-below", threshold),
            _client(_detail("completed", 0.0, categories=0)),
            capsys,
        )
        assert rc == EXIT_NO_SCORE
        assert out["passed"] is False
        assert out["overall_score"] is None
        assert out["grade"] is None
        assert out["reason"] == "evaluation completed without a measured score"

    def test_zero_without_a_category_count_is_no_score(self, trace_file, capsys):
        detail = _detail("completed", 0.0)
        detail.summary = {}
        rc, out = _run(_args(trace_file, "--fail-below", "0"), _client(detail), capsys)
        assert rc == EXIT_NO_SCORE

    def test_completed_without_score_fails_closed(self, trace_file, capsys):
        rc, out = _run(
            _args(trace_file, "--fail-below", "0"), _client(_detail("completed", None)), capsys
        )
        assert rc == EXIT_NO_SCORE
        assert out["passed"] is False
        assert out["reason"] == "evaluation completed without a measured score"

    @pytest.mark.parametrize("status", ["failed", "cancelled", "payment_pending", "payment_failed"])
    def test_run_that_cannot_score_stops_at_once(self, trace_file, capsys, status):
        client = _client(_detail(status))
        rc, out = _run(_args(trace_file), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert out["status"] == status
        assert out["passed"] is False
        # The server sends 0.0 for a run that never scored: not reported.
        assert out["overall_score"] is None
        assert client.agentic.get.call_count == 1

    def test_retryable_failure_keeps_waiting(self, trace_file, capsys):
        client = _client(
            _detail("processing"), _detail("retryable_failure"), _detail("completed", 90.0)
        )
        rc, out = _run(_args(trace_file), client, capsys)
        assert rc == EXIT_PASSED
        assert client.agentic.get.call_count == 3

    def test_times_out_without_a_score(self, trace_file, capsys, _no_sleep):
        client = MagicMock()
        client.agentic.evaluate.return_value = _created()
        client.agentic.get.return_value = _detail("running", pct=40)
        # Deadline is 0 + 30s; the clock reads 0 (deadline), 10, 20, then 31.
        with patch("trustmodel.cli.time.monotonic", side_effect=[0, 10, 20, 31]):
            rc, out = _run(
                _args(trace_file, "--timeout", "30", "--poll-interval", "10"), client, capsys
            )
        assert rc == EXIT_NO_SCORE
        assert out["status"] == "running"
        assert out["reason"] == "timed out after 30s"
        assert client.agentic.get.call_count == 3
        client.close.assert_called_once()

    def test_last_sleep_never_overshoots_the_deadline(self, trace_file, capsys, _no_sleep):
        client = MagicMock()
        client.agentic.evaluate.return_value = _created()
        client.agentic.get.side_effect = [_detail("running"), _detail("completed", 75.0)]
        with patch("trustmodel.cli.time.monotonic", side_effect=[0, 25]):
            rc, _ = _run(
                _args(trace_file, "--timeout", "30", "--poll-interval", "15"), client, capsys
            )
        assert rc == EXIT_PASSED
        _no_sleep.assert_called_once_with(5)


class TestEvalErrors:
    def test_insufficient_credits_is_no_score(self, trace_file, capsys):
        client = MagicMock()
        client.agentic.evaluate.side_effect = InsufficientCreditsError(
            message="Insufficient credits: 10 required, 2 remaining",
            credits_required=10,
            credits_remaining=2,
        )
        rc, out = _run(_args(trace_file), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert out["evaluation_run_id"] is None
        assert "Insufficient credits" in out["reason"]
        client.close.assert_called_once()

    def test_api_error_while_polling_keeps_the_run_id(self, trace_file, capsys):
        client = MagicMock()
        client.agentic.evaluate.return_value = _created(7)
        client.agentic.get.side_effect = APIError("Server error", status_code=500)
        rc, out = _run(_args(trace_file), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert out["evaluation_run_id"] == 7

    def test_unknown_agent_reports_the_server_field_error(self, trace_file, capsys):
        client = MagicMock()
        client.agentic.evaluate.side_effect = APIError(
            "HTTP 400",
            status_code=400,
            response={"governed_agent": ["No GovernedAgent with slug or id 'x'."]},
        )
        rc, out = _run(_args(trace_file, "--agent-id", "x"), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert out["reason"] == (
            "error: HTTP 400: governed_agent: No GovernedAgent with slug or id 'x'."
        )

    def test_error_with_detail_reports_only_the_message(self, trace_file, capsys):
        client = MagicMock()
        client.agentic.evaluate.side_effect = APIError(
            "Trace file not found", status_code=400, response={"detail": "Trace file not found"}
        )
        rc, out = _run(_args(trace_file), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert out["reason"] == "error: Trace file not found"

    def test_client_error_is_no_score_not_below_threshold(self, trace_file, capsys):
        with patch("trustmodel.cli.TrustModelClient", side_effect=TrustModelError("bad key")):
            rc = main(_args(trace_file))
        out = json.loads(capsys.readouterr().out)
        assert rc == EXIT_NO_SCORE
        assert out["reason"] == "error: bad key"

    def test_upload_error_never_prints_the_signed_url(self, trace_file, capsys):
        response = Mock(status_code=403)
        error = requests.exceptions.HTTPError(
            f"403 Client Error: Forbidden for url: {SIGNED_URL}", response=response
        )
        client = MagicMock()
        client.agentic.evaluate.side_effect = error
        with patch("trustmodel.cli.TrustModelClient", return_value=client):
            rc = main(_args(trace_file))
        captured = capsys.readouterr()
        assert rc == EXIT_NO_SCORE
        assert "SECRET-SAS-TOKEN" not in captured.out + captured.err
        assert json.loads(captured.out)["reason"] == (
            "error: trace upload failed: HTTPError (HTTP 403)"
        )

    def test_output_holds_no_goal_or_trace_content(self, trace_file, capsys):
        rc, out = _run(_args(trace_file), _client(_detail("completed", 88.0)), capsys)
        assert rc == EXIT_PASSED
        assert GOAL not in json.dumps(out)


class TestEvalUsage:
    def test_missing_api_key(self, trace_file, monkeypatch, capsys):
        monkeypatch.delenv("TRUSTMODEL_API_KEY")
        assert main(_args(trace_file)) == EXIT_USAGE
        assert "no API key" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "extra",
        [
            ["--fail-below", "101"],
            ["--fail-below", "-1"],
            ["--timeout", "0"],
            ["--poll-interval", "0"],
        ],
    )
    def test_bad_numbers_are_usage_errors(self, trace_file, extra):
        with patch("trustmodel.cli.TrustModelClient") as client_cls:
            assert main(_args(trace_file, *extra)) == EXIT_USAGE
        client_cls.assert_not_called()

    def test_required_arguments(self, trace_file):
        with pytest.raises(SystemExit) as exc:
            main(["eval", "--trace-file", trace_file])
        assert exc.value.code == 2


class TestEvalRealClient:
    """The real client and agentic endpoint; only HTTP is mocked."""

    @pytest.fixture
    def http(self):
        responses = {
            "/sdk/v1/agentic/pricing/": {
                "credits_required": 10.0,
                "amount": 100000,
                "display_amount": "$1000.00",
                "currency": "USD",
                "product_name": "Agentic Trace Evaluation",
            },
            "/sdk/v1/credits/": {
                "api_key_name": "CI",
                "api_key_display": "tm-test...1234",
                "credit_limit": 1000,
                "credits_used": 0,
                "credits_remaining": 1000,
                "status": "active",
                "addon_credits_remaining": 0.0,
                "total_credits_available": 1000.0,
                "is_developer_plan": False,
            },
            "/sdk/v1/agentic/evaluations/42/": _detail("completed", 77.0).model_dump(),
        }
        posts = {
            "/sdk/v1/agentic/upload-url/": {"url": SIGNED_URL, "file_path": "agent-traces/x.json"},
            "/sdk/v1/agentic/evaluate/": {
                "evaluation_run_id": 42,
                "status": "processing",
                "message": "Agent trace evaluation started.",
            },
        }
        with patch(
            "trustmodel.client.TrustModelClient.get",
            autospec=True,
            side_effect=lambda self, path, **kw: responses[path],
        ) as get, patch(
            "trustmodel.client.TrustModelClient.post",
            autospec=True,
            side_effect=lambda self, path, data=None, **kw: posts[path],
        ) as post, patch(
            "trustmodel.endpoints.agentic.requests.put"
        ) as put, patch(
            "trustmodel.endpoints.agentic.tqdm"
        ):
            put.return_value = Mock(raise_for_status=Mock())
            get.responses = responses
            yield get, post, put

    def test_end_to_end_pass(self, http, trace_file, capsys):
        get, post, put = http
        rc = main(_args(trace_file, "--agent-id", "kairos-claims-agent"))
        out = json.loads(capsys.readouterr().out)
        assert rc == EXIT_PASSED
        assert out["overall_score"] == 77.0
        evaluate_body = post.call_args_list[-1][1]["data"]
        assert evaluate_body["governed_agent"] == "kairos-claims-agent"
        assert evaluate_body["file_path"] == "agent-traces/x.json"
        assert put.call_args[0][0] == SIGNED_URL

    def test_end_to_end_unscored_run_never_passes(self, http, trace_file, capsys):
        get, _, _ = http
        get.responses["/sdk/v1/agentic/evaluations/42/"] = _detail(
            "completed", 0.0, categories=0
        ).model_dump()
        rc = main(_args(trace_file, "--fail-below", "0"))
        out = json.loads(capsys.readouterr().out)
        assert rc == EXIT_NO_SCORE
        assert out["passed"] is False


class TestEvalClickEntryPoint:
    """``trustmodel eval`` through the installed entry point (``trustmodel.cli:cli``)."""

    def _invoke(self, argv, client, tmp_path):
        from click.testing import CliRunner

        from trustmodel.cli import cli

        out_file = tmp_path / "result.json"
        with patch("trustmodel.cli.TrustModelClient", return_value=client) as ctor:
            result = CliRunner().invoke(cli, [*argv, "--output", str(out_file)])
        out = json.loads(out_file.read_text()) if out_file.exists() else None
        return result, out, ctor

    def test_entry_point_is_the_click_group(self):
        from pathlib import Path

        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        assert 'trustmodel = "trustmodel.cli:cli"' in pyproject.read_text()

    @pytest.mark.parametrize(
        "score, code",
        [(82.5, EXIT_PASSED), (65.0, EXIT_BELOW_THRESHOLD)],
    )
    def test_exit_code_follows_the_score(self, trace_file, tmp_path, score, code):
        result, out, _ = self._invoke(
            _args(trace_file), _client(_detail("completed", score)), tmp_path
        )
        assert result.exit_code == code
        assert out["overall_score"] == score

    def test_unscored_run_is_exit_3(self, trace_file, tmp_path):
        result, out, _ = self._invoke(
            _args(trace_file, "--fail-below", "0"),
            _client(_detail("completed", 0.0, categories=0)),
            tmp_path,
        )
        assert result.exit_code == EXIT_NO_SCORE
        assert out["passed"] is False

    def test_missing_required_option_is_usage(self, trace_file, tmp_path):
        result, _, _ = self._invoke(["eval", "--trace-file", trace_file], _client(), tmp_path)
        assert result.exit_code == EXIT_USAGE

    def test_bad_threshold_is_usage(self, trace_file, tmp_path):
        result, out, ctor = self._invoke(
            _args(trace_file, "--fail-below", "101"), _client(), tmp_path
        )
        assert result.exit_code == EXIT_USAGE
        ctor.assert_not_called()

    def test_missing_key_is_usage(self, trace_file, tmp_path, monkeypatch):
        monkeypatch.delenv("TRUSTMODEL_API_KEY")
        result, _, ctor = self._invoke(_args(trace_file), _client(), tmp_path)
        assert result.exit_code == EXIT_USAGE
        ctor.assert_not_called()

    def test_agent_id_and_frameworks_reach_the_request(self, trace_file, tmp_path):
        client = _client(_detail("completed", 90.0))
        result, _, _ = self._invoke(
            _args(
                trace_file,
                "--agent-id",
                "kairos-claims-agent",
                "--framework",
                "owasp-asi",
                "--framework",
                "nist-ai-rmf",
            ),
            client,
            tmp_path,
        )
        assert result.exit_code == EXIT_PASSED
        kwargs = client.agentic.evaluate.call_args[1]
        assert kwargs["governed_agent"] == "kairos-claims-agent"
        assert kwargs["frameworks"] == ["owasp-asi", "nist-ai-rmf"]

    def test_no_framework_sends_none(self, trace_file, tmp_path):
        client = _client(_detail("completed", 90.0))
        self._invoke(_args(trace_file), client, tmp_path)
        assert client.agentic.evaluate.call_args[1]["frameworks"] is None

    def test_own_base_url_wins(self, trace_file, tmp_path):
        _, _, ctor = self._invoke(
            _args(trace_file, "--base-url", "https://api.example.test"),
            _client(_detail("completed", 90.0)),
            tmp_path,
        )
        assert ctor.call_args[1]["base_url"] == "https://api.example.test"

    def test_root_environment_applies(self, trace_file, tmp_path):
        _, _, ctor = self._invoke(
            ["--environment", "qa", *_args(trace_file)],
            _client(_detail("completed", 90.0)),
            tmp_path,
        )
        assert ctor.call_args[1]["environment"] == "qa"

    def test_root_base_url_applies(self, trace_file, tmp_path):
        _, _, ctor = self._invoke(
            ["--base-url", "https://api.example.test/", *_args(trace_file)],
            _client(_detail("completed", 90.0)),
            tmp_path,
        )
        assert ctor.call_args[1]["base_url"] == "https://api.example.test"

    def test_default_is_production(self, trace_file, tmp_path):
        _, _, ctor = self._invoke(_args(trace_file), _client(_detail("completed", 90.0)), tmp_path)
        assert ctor.call_args[1] == {"api_key": "tm-test-key", "environment": "production"}
