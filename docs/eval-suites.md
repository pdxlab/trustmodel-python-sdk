# Comparing agent versions on a scenario suite

`trustmodel eval --suite` runs the same scenarios against one or more versions of
your agent and compares them. Run your agent first: TrustModel scores the traces
it produced and does not call your agent.

> **Data notice.** Traces are uploaded, stored and sent to TrustModel's scoring
> models. Use synthetic or de-identified data only. **Do not upload real patient
> data (PHI).** Scenario titles, decisions and rationales appear in the report.

```bash
trustmodel eval --suite my-suite-v1 \
  --run baseline=traces/baseline.jsonl \
  --run candidate=traces/candidate.jsonl \
  --name "release-42" --agent-framework langchain \
  --output result.json --report report.html
```

`--suite` takes a path, or a name when `<name>.json` is in the current folder.
Each `--run` is billed as one agent trace evaluation. Print the report from a
browser to get a PDF.

## The suite file

```json
{
  "id": "my-suite-v1",
  "goal": "Decide each request",
  "clinically_approved": false,
  "frameworks": ["hipaa"],
  "decisions": ["approve", "route_to_review"],
  "min_correct": 1,
  "scenarios": [
    {
      "id": "S-1",
      "title": "All documents present",
      "input": "A made-up request",
      "expected_decision": "approve",
      "rationale": "Every required document is attached.",
      "criteria": "Document rule 1"
    }
  ]
}
```

`min_correct` is how many decisions must be right. While `clinically_approved` is
`false`, the report carries a "Draft" banner. `frameworks` is optional.

## The trace files

One file per version (`.jsonl`, one trace per line), with exactly one trace per
scenario. `scenario_id`, `decision` and `steps` are required:

```json
{"scenario_id": "S-1", "decision": "approve", "steps": [{"step_type": "final_answer", "content": "Approved"}]}
```

## Result

A run passes when it has at least `min_correct` right decisions **and** its
TrustScore is at or above `--fail-below` (default 70).

| Exit code | Meaning |
|---|---|
| `0` | Every run passed |
| `1` | A run did not pass |
| `2` | Wrong options, suite or trace file. Nothing was uploaded |
| `3` | A run has no score, or credits do not cover every run |

"Not assessed" in the report means the run had no evidence for that item. It is
not a zero.
