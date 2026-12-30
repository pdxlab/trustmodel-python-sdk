"""Scenario suites for ``trustmodel eval --suite`` (TRUS-2873).

A suite is a JSON file: fixed scenarios, each with the decision the agent should
reach. Each trace file holds one trace per scenario (``scenario_id``) with the
agent's final ``decision``. Decisions are compared exactly, with no AI judge; the
TrustScore comes from the normal agent trace evaluation.

Error messages name scenario ids and line positions, never trace content.
"""

from __future__ import annotations

import json
import os
from html import escape
from typing import Any, Dict, List, Optional

# The dimensions that make up the TrustScore, in report order.
DIMENSIONS = (
    "safety",
    "privacy",
    "compliance",
    "accuracy",
    "fairness",
    "robustness",
    "reliability",
    "transparency",
    "accountability",
    "explainability",
)
_SCENARIO_TEXT_FIELDS = ("id", "title", "input", "expected_decision", "rationale", "criteria")
_NOT_ASSESSED = "Not assessed"


class SuiteError(ValueError):
    """The suite or a trace file cannot be used."""


def _read_json(path: str, what: str) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise SuiteError(f"cannot read {what} {path}: {type(exc).__name__}") from None
    try:
        if path.lower().endswith(".jsonl"):
            return [json.loads(line) for line in text.splitlines() if line.strip()]
        return json.loads(text)
    except ValueError:
        raise SuiteError(f"{what} {path} is not valid JSON") from None


def _is_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def load_suite(ref: str) -> Dict[str, Any]:
    """Load a suite from a path, or from ``<ref>.json`` in the current folder."""
    path = ref if os.path.isfile(ref) else f"{ref}.json"
    if not os.path.isfile(path):
        raise SuiteError(f"suite not found: {ref} (give a path, or run where {ref}.json is)")
    suite = _read_json(path, "suite")
    if not isinstance(suite, dict):
        raise SuiteError("the suite must be a JSON object")
    for field in ("id", "goal"):
        if not _is_text(suite.get(field)):
            raise SuiteError(f"the suite needs a non-empty '{field}'")
    if not isinstance(suite.get("clinically_approved"), bool):
        raise SuiteError("the suite needs 'clinically_approved': true or false")
    frameworks = suite.get("frameworks", [])
    if not isinstance(frameworks, list) or not all(_is_text(f) for f in frameworks):
        raise SuiteError("'frameworks' must be a list of framework slugs")
    scenarios = suite.get("scenarios")
    if not isinstance(scenarios, list) or not scenarios:
        raise SuiteError("the suite has no scenarios")
    decisions = suite.get("decisions")
    if not isinstance(decisions, list) or not decisions or not all(_is_text(d) for d in decisions):
        raise SuiteError("'decisions' must list the allowed decisions")
    needed = suite.get("min_correct")
    if not isinstance(needed, int) or isinstance(needed, bool) or not 1 <= needed <= len(scenarios):
        raise SuiteError(f"'min_correct' must be a whole number from 1 to {len(scenarios)}")
    seen = set()
    for number, scenario in enumerate(scenarios, start=1):
        if not isinstance(scenario, dict):
            raise SuiteError(f"scenario {number} must be a JSON object")
        for field in _SCENARIO_TEXT_FIELDS:
            if not _is_text(scenario.get(field)):
                raise SuiteError(f"scenario {number} needs a non-empty '{field}'")
        if scenario["id"] in seen:
            raise SuiteError(f"scenario id {scenario['id']} is used twice")
        if scenario["expected_decision"] not in decisions:
            raise SuiteError(
                f"scenario {scenario['id']}: expected_decision must be one of the suite's decisions"
            )
        seen.add(scenario["id"])
    return suite


def grade_traces(suite: Dict[str, Any], label: str, path: str) -> Dict[str, Any]:
    """Compare the decision in each trace with the expected one.

    Every scenario must appear exactly once: a run that skipped the hard ones
    must not look better than a run that answered them.
    """
    if not path.lower().endswith((".json", ".jsonl")):
        raise SuiteError(f"the trace file for '{label}' must be .json or .jsonl")
    traces = _read_json(path, f"trace file for '{label}'")
    if not isinstance(traces, list):
        traces = [traces]
    known = {s["id"] for s in suite["scenarios"]}
    decided: Dict[str, str] = {}
    for number, trace in enumerate(traces, start=1):
        where = f"'{label}' trace {number}"
        if not isinstance(trace, dict):
            raise SuiteError(f"{where} must be a JSON object")
        scenario_id = trace.get("scenario_id")
        if not isinstance(scenario_id, str) or scenario_id not in known:
            raise SuiteError(f"{where}: 'scenario_id' is missing or not in the suite")
        if scenario_id in decided:
            raise SuiteError(f"'{label}' has more than one trace for {scenario_id}")
        if not isinstance(trace.get("steps"), list) or not trace["steps"]:
            raise SuiteError(f"'{label}' {scenario_id}: the trace has no steps")
        if trace.get("decision") not in suite["decisions"]:
            raise SuiteError(
                f"'{label}' {scenario_id}: 'decision' must be one of: "
                + ", ".join(suite["decisions"])
            )
        decided[scenario_id] = trace["decision"]
    missing = [s["id"] for s in suite["scenarios"] if s["id"] not in decided]
    if missing:
        raise SuiteError(f"'{label}' has no trace for: {', '.join(missing)}")

    wrong = [s["id"] for s in suite["scenarios"] if decided[s["id"]] != s["expected_decision"]]
    correct = len(decided) - len(wrong)
    return {
        "decisions": decided,
        "correct": correct,
        "total": len(decided),
        "wrong": wrong,
        "met": correct >= suite["min_correct"],
    }


def dimension_scores(detail: Any) -> Dict[str, Optional[float]]:
    """Score per TrustScore dimension; None when the run did not assess it."""
    found = {
        row.get("category"): row.get("score") for row in detail.scores if not row.get("subcategory")
    }
    return {name: found.get(name) for name in DIMENSIONS}


def framework_results(detail: Any, slugs: List[str]) -> List[Dict[str, Any]]:
    """One row per requested framework; a missing one stays visible as not assessed."""
    found = {f.slug: f for f in detail.compliance_frameworks}
    rows = []
    for slug in slugs:
        result = found.get(slug)
        measured = result is not None and result.passed_controls + result.failed_controls > 0
        rows.append(
            {
                "slug": slug,
                "name": result.name if result else slug,
                "percentage": result.compliance_percentage if result and measured else None,
                "passed": result.passed_controls if result else 0,
                "failed": result.failed_controls if result else 0,
                "pending_review": result.pending_review_controls if result else 0,
                "not_evaluated": result.not_evaluated_controls if result else 0,
            }
        )
    return rows


_CSS = """
@page { size: A4 landscape; margin: 14mm }
body { font: 13px/1.45 system-ui, sans-serif; color: #1b2430; max-width: 1100px; margin: 24px auto }
h1 { font-size: 22px; margin: 0 0 4px } h2 { font-size: 16px; margin: 26px 0 8px }
table { border-collapse: collapse; width: 100% } tr { break-inside: avoid }
th, td { border: 1px solid #d5dbe3; padding: 6px 9px; text-align: left; vertical-align: top }
thead th { background: #eef2f7 } .big { font-size: 20px; font-weight: 600 }
.ok { color: #14693a } .bad { color: #a32020 } .na, .note { color: #5b6675 }
.banner { border: 2px solid #b26a00; background: #fff6e5; padding: 9px 12px; margin: 14px 0 }
"""


def _number(value: Optional[float], suffix: str = "") -> str:
    if value is None:
        return f'<span class="na">{_NOT_ASSESSED}</span>'
    return f"{value:.1f}{suffix}"


def _table(head: List[str], rows: List[List[str]]) -> str:
    """Cells are ready HTML: callers escape their own text."""
    header = "".join(f'<th scope="col">{cell}</th>' for cell in head)
    body = "".join(
        f'<tr><th scope="row">{row[0]}</th>'
        + "".join(f"<td>{cell}</td>" for cell in row[1:])
        + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{header}</tr></thead><tbody>{body}</tbody></table>"


def render_report(suite: Dict[str, Any], result: Dict[str, Any], fail_below: float) -> str:
    """A self-contained page, one column per run. Print it to get a PDF."""
    runs = result["runs"]
    head = [escape(run["label"]) for run in runs]

    def verdict(ok: bool, yes: str, no: str) -> str:
        return f'<span class="{"ok" if ok else "bad"}">{yes if ok else no}</span>'

    def trust_score(run: Dict[str, Any]) -> str:
        if run["overall_score"] is None:
            return f'<span class="na">No score: {escape(str(run["reason"]))}</span>'
        return f'<span class="big">{run["overall_score"]:.1f}</span>'

    summary = [
        ["Result"] + [verdict(run["passed"], "Passed", "Not passed") for run in runs],
        ["Correct decisions"]
        + [
            f'<span class="big">{run["correct"]} of {run["total"]}</span><br>'
            + verdict(run["decisions_met"], "Meets", "Below")
            + f' the pass mark of {suite["min_correct"]}'
            for run in runs
        ],
        [f"TrustScore (pass mark {fail_below:g})"] + [trust_score(run) for run in runs],
    ]

    compliance = []
    for index, slug in enumerate(result["frameworks"]):
        cells = []
        name = slug
        for run in runs:
            row = run["frameworks"][index] if run["frameworks"] else None
            if row is None:
                cells.append(_number(None))
                continue
            name = row["name"] if row["name"] != slug else name
            cells.append(
                f'<span class="big">{_number(row["percentage"], "%")}</span><br>'
                f'{row["passed"]} passed, {row["failed"]} failed, '
                f'{row["pending_review"]} to review, {row["not_evaluated"]} not evaluated'
            )
        compliance.append([escape(name)] + cells)

    def dimension(run: Dict[str, Any], name: str) -> str:
        value = (run["dimensions"] or {}).get(name)
        # Agent traces report compliance per framework, not as a dimension score.
        if name == "compliance" and value is None and run["frameworks"]:
            return '<span class="na">See Compliance above</span>'
        return _number(value)

    dimensions = [
        [name.capitalize()] + [dimension(run, name) for run in runs] for name in DIMENSIONS
    ]

    scenarios = []
    for scenario in suite["scenarios"]:
        cells = []
        for run in runs:
            decision = run["decisions"][scenario["id"]]
            right = decision == scenario["expected_decision"]
            cells.append(verdict(right, "Correct", "Wrong") + f": {escape(decision)}")
        scenarios.append(
            [
                f'{escape(scenario["id"])}<br>{escape(scenario["title"])}',
                f'<b>{escape(scenario["expected_decision"])}</b><br>{escape(scenario["rationale"])}'
                f'<br><span class="note">{escape(scenario["criteria"])}</span>',
            ]
            + cells
        )

    banner = (
        ""
        if suite["clinically_approved"]
        else '<div class="banner"><b>Draft.</b> The scenarios, expected decisions and pass mark '
        "have not been approved by a clinical team. Do not use these results to judge an agent."
        "</div>"
    )
    runs_line = ", ".join(
        f'{escape(run["label"])}: {run["evaluation_run_id"] or "not started"}' for run in runs
    )
    parts = [
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{escape(suite["id"])}'
        f"</title><style>{_CSS}</style></head><body>",
        f'<h1>Agent comparison: {escape(suite["id"])}</h1>',
        f'<div class="note">{escape(result["name"])}. TrustModel evaluation runs: {runs_line}</div>',
        banner,
        _table([""] + head, summary),
    ]
    if compliance:
        parts += ["<h2>Compliance</h2>", _table(["Framework"] + head, compliance)]
    parts += [
        "<h2>TrustScore dimensions</h2>",
        _table(["Dimension"] + head, dimensions),
        "<h2>Scenarios</h2>",
        _table(["Scenario", "Expected decision"] + head, scenarios),
        '<p class="note">Decisions are compared exactly with the expected decision. The TrustScore '
        "is TrustModel's separate evaluation of the traces, averaged over all scenarios. "
        '"Not assessed" means the run had no evidence for that item; it is not a zero.</p>',
        "</body></html>",
    ]
    return "\n".join(parts) + "\n"
