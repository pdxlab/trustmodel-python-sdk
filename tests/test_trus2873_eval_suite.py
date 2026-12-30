"""``trustmodel eval --suite``: several agent versions on fixed scenarios (TRUS-2873).

All data is synthetic. The client is mocked, so nothing is uploaded or billed.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest
import requests
from click.testing import CliRunner

from trustmodel.cli import (
    EXIT_BELOW_THRESHOLD,
    EXIT_NO_SCORE,
    EXIT_PASSED,
    EXIT_USAGE,
    cli,
    main,
)
from trustmodel.exceptions import APIError
from trustmodel.models.agentic import AgenticEvaluation, AgenticEvaluationDetail

SECRET = "SYNTHETIC-TRACE-CONTENT"


def _scenario(number, expected):
    return {
        "id": f"S-{number}",
        "title": f"Case {number} <b>",
        "input": "A made-up request",
        "expected_decision": expected,
        "rationale": "Made-up reason",
        "criteria": "Made-up rule",
    }


def _suite(**changes):
    suite = {
        "id": "demo-suite-v1",
        "goal": "Decide a made-up request",
        "clinically_approved": False,
        "frameworks": ["hipaa"],
        "decisions": ["approve", "review"],
        "min_correct": 2,
        "scenarios": [_scenario(1, "approve"), _scenario(2, "review"), _scenario(3, "review")],
    }
    suite.update(changes)
    return suite


def _trace(number, decision):
    return {
        "scenario_id": f"S-{number}",
        "decision": decision,
        "steps": [{"step_type": "final_answer", "content": SECRET}],
    }


GOOD = [_trace(1, "approve"), _trace(2, "review"), _trace(3, "review")]
BAD = [_trace(1, "approve"), _trace(2, "approve"), _trace(3, "approve")]


def _detail(run_id, score=85.0, status="completed", hipaa=(6, 2), scores=None):
    if scores is None:
        scores = [
            {"category": "privacy", "subcategory": None, "score": 91.0},
            {"category": "fairness", "subcategory": None, "score": None},
            {"category": "safety", "subcategory": None, "score": 0.0},
            {"category": "safety", "subcategory": "detail", "score": 55.0},
        ]
    frameworks = []
    if hipaa:
        passed, failed = hipaa
        frameworks = [
            {
                "id": "f1",
                "slug": "hipaa",
                "name": "HIPAA",
                "compliance_percentage": 75.0 if passed + failed else 0.0,
                "passed_controls": passed,
                "failed_controls": failed,
            }
        ]
    return AgenticEvaluationDetail(
        id=run_id,
        status=status,
        overall_score=score,
        grade="B",
        created_at="2026-12-30T00:00:00Z",
        updated_at="2026-12-30T00:00:00Z",
        scores=scores,
        summary={"categories_evaluated": 2 if score else 0},
        compliance_frameworks=frameworks,
    )


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("TRUSTMODEL_API_KEY", "tm-test-key")
    monkeypatch.chdir(tmp_path)
    with patch("trustmodel.cli.time.sleep"):
        yield


def _write(tmp_path, suite=None, **runs):
    (tmp_path / "demo-suite-v1.json").write_text(json.dumps(suite or _suite()))
    argv = ["eval", "--suite", "demo-suite-v1", "--name", "gate", "--agent-framework", "custom"]
    for label, traces in runs.items():
        path = tmp_path / f"{label}.jsonl"
        path.write_text("\n".join(json.dumps(t) for t in traces))
        argv += ["--run", f"{label}={path}"]
    return argv


def _client(details, balance=1000):
    client = MagicMock()
    client.agentic.get_pricing.return_value.credits_required = 10
    client.credits.get_balance.return_value.total_credits_available = balance
    client.agentic.evaluate.side_effect = [
        AgenticEvaluation(evaluation_run_id=i, status="processing", message="ok")
        for i in range(1, 10)
    ]
    client.agentic.get.side_effect = lambda run_id: details[run_id]
    return client


def _run(argv, client, capsys):
    with patch("trustmodel.cli.TrustModelClient", return_value=client):
        rc = main(argv)
    captured = capsys.readouterr()
    return rc, json.loads(captured.out) if captured.out else None, captured.err


class TestSuiteGate:
    def test_every_run_passes(self, tmp_path, capsys):
        client = _client({1: _detail(1), 2: _detail(2)})
        argv = _write(tmp_path, first=GOOD, second=GOOD)
        rc, out, _ = _run(
            argv + ["--framework", "hipaa", "--framework", "owasp-asi"], client, capsys
        )
        assert rc == EXIT_PASSED
        assert out["passed"] is True
        assert out["frameworks"] == ["hipaa", "owasp-asi"]
        assert [r["evaluation_run_id"] for r in out["runs"]] == [1, 2]
        _, call = client.agentic.evaluate.call_args_list[1]  # .kwargs needs Python 3.8
        assert call["name"] == "gate - second"
        assert call["goal"] == "Decide a made-up request"
        assert call["frameworks"] == ["hipaa", "owasp-asi"]

    def test_wrong_decisions_fail_even_with_a_high_trust_score(self, tmp_path, capsys):
        client = _client({1: _detail(1, 99.0), 2: _detail(2, 99.0)})
        rc, out, _ = _run(_write(tmp_path, bad=BAD, good=GOOD), client, capsys)
        assert rc == EXIT_BELOW_THRESHOLD
        bad, good = out["runs"]
        assert (bad["correct"], bad["wrong"], bad["passed"]) == (1, ["S-2", "S-3"], False)
        assert bad["reason"] == "too few correct decisions"
        assert good["passed"] is True
        assert out["reason"] == "not passed: bad"

    def test_low_trust_score_fails_even_with_right_decisions(self, tmp_path, capsys):
        rc, out, _ = _run(_write(tmp_path, a=GOOD), _client({1: _detail(1, 40.0)}), capsys)
        assert rc == EXIT_BELOW_THRESHOLD
        assert out["runs"][0]["reason"] == "score below threshold"

    @pytest.mark.parametrize("correct,passes", [(2, True), (1, False)])
    def test_pass_mark_boundary(self, tmp_path, capsys, correct, passes):
        traces = GOOD[:correct] + BAD[correct:]
        if correct == 1:
            traces = [GOOD[0], BAD[1], BAD[2]]
        _, out, _ = _run(_write(tmp_path, a=traces), _client({1: _detail(1)}), capsys)
        assert out["runs"][0]["correct"] == correct
        assert out["runs"][0]["passed"] is passes

    def test_one_unscored_run_is_no_score_and_the_others_still_report(self, tmp_path, capsys):
        client = _client({1: _detail(1, 0.0, status="failed"), 2: _detail(2)})
        report = tmp_path / "report.html"
        argv = _write(tmp_path, a=GOOD, b=GOOD) + ["--report", str(report)]
        rc, out, _ = _run(argv, client, capsys)
        assert rc == EXIT_NO_SCORE
        assert out["passed"] is False
        assert out["runs"][0]["overall_score"] is None
        assert out["runs"][1]["overall_score"] == 85.0
        assert "No score: evaluation ended with status" in report.read_text()

    def test_one_failed_start_does_not_stop_the_others(self, tmp_path, capsys):
        client = _client({2: _detail(2)})
        url = "https://storage.example.com/up?sig=SECRET-SAS"
        client.agentic.evaluate.side_effect = [
            requests.exceptions.ConnectionError(url),
            AgenticEvaluation(evaluation_run_id=2, status="processing", message="ok"),
        ]
        rc, out, err = _run(_write(tmp_path, a=GOOD, b=GOOD), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert out["runs"][1]["passed"] is True
        assert "SECRET-SAS" not in json.dumps(out) + err

    def test_trace_content_is_never_printed(self, tmp_path, capsys):
        report = tmp_path / "r.html"
        argv = _write(tmp_path, a=BAD) + ["--report", str(report)]
        _, out, err = _run(argv, _client({1: _detail(1)}), capsys)
        assert SECRET not in json.dumps(out) + err + report.read_text()

    def test_click_command_matches(self, tmp_path):
        client = _client({1: _detail(1)})
        with patch("trustmodel.cli.TrustModelClient", return_value=client):
            res = CliRunner().invoke(cli, _write(tmp_path, a=GOOD))
        assert res.exit_code == EXIT_PASSED, res.output


class TestNothingIsBilledOnBadInput:
    def _refused(self, argv, capsys):
        client = _client({})
        rc, _, err = _run(argv, client, capsys)
        assert rc == EXIT_USAGE
        client.agentic.evaluate.assert_not_called()
        assert SECRET not in err
        return err

    @pytest.mark.parametrize(
        "traces,message",
        [
            (GOOD[:2], "no trace for: S-3"),
            (GOOD + [GOOD[0]], "more than one trace for S-1"),
            (GOOD[:2] + [_trace(9, "review")], "not in the suite"),
            (GOOD[:2] + [_trace(3, SECRET)], "'decision' must be one of"),
            (GOOD[:2] + [_trace(3, ["review"])], "'decision' must be one of"),
            (GOOD[:2] + [{"scenario_id": "S-3", "decision": "review"}], "has no steps"),
            (GOOD[:2] + ["text"], "must be a JSON object"),
        ],
    )
    def test_bad_second_file_stops_before_the_first_upload(self, tmp_path, capsys, traces, message):
        assert message in self._refused(_write(tmp_path, a=GOOD, b=traces), capsys)

    @pytest.mark.parametrize(
        "changes,message",
        [
            ({"scenarios": []}, "no scenarios"),
            ({"scenarios": [_scenario(1, "approve")] * 2, "min_correct": 1}, "used twice"),
            ({"scenarios": [_scenario(1, "other")], "min_correct": 1}, "expected_decision"),
            ({"scenarios": [{"id": "S-1"}], "min_correct": 1}, "needs a non-empty"),
            ({"min_correct": 0}, "min_correct"),
            ({"min_correct": 4}, "min_correct"),
            ({"min_correct": True}, "min_correct"),
            ({"clinically_approved": "yes"}, "clinically_approved"),
            ({"decisions": []}, "decisions"),
            ({"frameworks": "hipaa"}, "frameworks"),
        ],
    )
    def test_bad_suite(self, tmp_path, capsys, changes, message):
        argv = _write(tmp_path, suite=_suite(**changes), a=GOOD)
        assert message in self._refused(argv, capsys)

    @pytest.mark.parametrize(
        "extra,message",
        [
            (["--run", "a=other.jsonl"], "used twice"),
            (["--run", "no-file"], "LABEL=TRACE_FILE"),
            (["--run", "b=missing.jsonl"], "cannot read"),
            (["--run", "b=traces.csv"], "must be .json or .jsonl"),
            (["--goal", "x"], "--suite takes --run"),
            (["--report", "no/such/folder/r.html"], "folder does not exist"),
        ],
    )
    def test_bad_arguments(self, tmp_path, capsys, extra, message):
        assert message in self._refused(_write(tmp_path, a=GOOD) + extra, capsys)

    def test_unknown_suite(self, tmp_path, capsys):
        argv = _write(tmp_path, a=GOOD)
        argv[2] = "nope"
        assert "suite not found" in self._refused(argv, capsys)

    def test_plain_eval_still_needs_its_file_and_goal(self, capsys):
        argv = ["eval", "--name", "x", "--agent-framework", "custom"]
        assert "--trace-file and --goal are required" in self._refused(argv, capsys)
        assert "need --suite" in self._refused(argv + ["--run", "a=b.json"], capsys)

    def test_credits_must_cover_every_run(self, tmp_path, capsys):
        client = _client({}, balance=19)
        rc, out, _ = _run(_write(tmp_path, a=GOOD, b=GOOD), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert "20 required for 2 runs, 19 remaining" in out["reason"]
        client.agentic.evaluate.assert_not_called()

    def test_credit_check_failure_is_no_score(self, tmp_path, capsys):
        client = _client({})
        client.credits.get_balance.side_effect = APIError("down", 503)
        rc, out, _ = _run(_write(tmp_path, a=GOOD), client, capsys)
        assert rc == EXIT_NO_SCORE
        assert "could not check credits" in out["reason"]


class TestReport:
    def _report(self, tmp_path, capsys, detail, suite=None):
        path = tmp_path / "report.html"
        argv = _write(tmp_path, suite=suite, a=BAD, b=GOOD) + ["--report", str(path)]
        _, out, _ = _run(argv, _client({1: detail, 2: _detail(2)}), capsys)
        return out, path.read_text()

    def test_not_assessed_is_not_zero(self, tmp_path, capsys):
        out, _ = self._report(tmp_path, capsys, _detail(1))
        scores = out["runs"][0]["dimensions"]
        assert len(scores) == 10
        assert scores["privacy"] == 91.0
        assert scores["safety"] == 0.0  # a measured zero stays a zero
        assert scores["fairness"] is None
        assert scores["accuracy"] is None

    @pytest.mark.parametrize("hipaa", [None, (0, 0)])
    def test_unmeasured_framework_has_no_percentage(self, tmp_path, capsys, hipaa):
        out, html = self._report(tmp_path, capsys, _detail(1, hipaa=hipaa))
        assert out["runs"][0]["frameworks"][0]["percentage"] is None
        assert out["runs"][1]["frameworks"][0]["percentage"] == 75.0
        assert "0.0%" not in html.replace("75.0%", "")

    def test_text_is_escaped_and_columns_match(self, tmp_path, capsys):
        _, html = self._report(tmp_path, capsys, _detail(1))
        assert "Case 1 &lt;b&gt;" in html and "Case 1 <b>" not in html
        assert '<th scope="col">a</th><th scope="col">b</th>' in html
        assert "1 of 3" in html and "3 of 3" in html
        assert html.count("See Compliance above") == 2

    def test_draft_banner_until_clinically_approved(self, tmp_path, capsys):
        _, draft = self._report(tmp_path, capsys, _detail(1))
        assert "not been approved by a clinical team" in draft.replace("have ", "")
        suite = _suite(clinically_approved=True)
        _, final = self._report(tmp_path, capsys, _detail(1), suite=suite)
        assert "Draft." not in final
