# Adding a TrustModel eval gate to Azure DevOps pipelines

`trustmodel eval` evaluates your agent's behaviour in your pipeline and fails
the step when the score is below your threshold. It works in any CI system
(Azure DevOps, GitLab, Jenkins); this page shows Azure DevOps.

What one run does:

1. Uploads the agent trace your test stage produced.
2. Waits for TrustModel to score it.
3. Exits `0` when the score is at or above `--fail-below`, and non-zero
   otherwise, so the pipeline stops.

> **Data notice.** The trace carries your prompts, model outputs and tool
> results. TrustModel stores it and sends it to its scoring models. **Do not
> upload real patient data (PHI) until your BAA with TrustModel is signed.**
> Use test or de-identified scenarios in CI.

## Before you start

| You need | Where to get it |
|---|---|
| A TrustModel API key (`tm-...`) | TrustModel console → API Keys, in your own organization. |
| Credits | Each run is billed as one agent trace evaluation. |
| A trace file from your test run | See [The trace file](#the-trace-file). |
| Your agent's slug (optional) | TrustModel console → Agents. The same value you set as `trustmodel.agent_id` for OpenTelemetry. With it, each pipeline score appears on the agent's history. |

## 1. Store the API key as a secret

1. In Azure DevOps, open **Pipelines → Library → + Variable group**.
2. Name the group `trustmodel` and add a variable `TRUSTMODEL_API_KEY` with
   your key.
3. Click the **lock** icon so the value is secret, then **Save**.
4. Under **Pipeline permissions**, allow the pipelines that run the gate.

Azure DevOps does not pass secret variables to scripts by itself: the step
below maps the key with `env:`. Never put the key in the YAML file itself.

## 2. Add the gate to `azure-pipelines.yml`

```yaml
variables:
  - group: trustmodel            # holds the secret TRUSTMODEL_API_KEY

steps:
  - task: UsePythonVersion@0
    inputs:
      versionSpec: "3.11"

  - script: python -m pip install --upgrade trustmodel
    displayName: Install TrustModel CLI

  # Your own test stage: run the agent on a test scenario and write its trace.
  - script: python tests/run_agent_scenario.py --trace-out $(Build.ArtifactStagingDirectory)/trace.json
    displayName: Run agent test scenario

  - script: >
      trustmodel eval
      --trace-file $(Build.ArtifactStagingDirectory)/trace.json
      --goal "Answer a prior-authorization question for a test member"
      --name "$(Build.DefinitionName) $(Build.BuildNumber)"
      --agent-framework langchain
      --agent-id kairos-claims-agent
      --fail-below 70
      --output $(Build.ArtifactStagingDirectory)/trustmodel-result.json
    displayName: TrustModel eval gate
    env:
      TRUSTMODEL_API_KEY: $(TRUSTMODEL_API_KEY)

  - task: PublishPipelineArtifact@1
    condition: always()
    inputs:
      targetPath: $(Build.ArtifactStagingDirectory)/trustmodel-result.json
      artifact: trustmodel-result
```

A complete file is in `examples/azure-pipelines-eval-gate.yml`.

### Options

| Option | Meaning |
|---|---|
| `--trace-file` | Required. The trace file (`.json` or `.jsonl`, up to 50 MB). |
| `--goal`, `--name`, `--agent-framework` | Required. What the agent was asked to do, a name for the run, and the framework (for example `langchain`). |
| `--agent-id` | Your agent's slug (or id) in TrustModel. The agent must already be registered: an unknown slug stops the step (exit `3`) before anything is charged. |
| `--agent-model` | The model behind the agent, for example `gpt-4o`. |
| `--framework` | A compliance framework to evaluate against, for example `owasp-asi`. Repeat it for several. |
| `--fail-below` | The threshold, 0–100. Default `70`. A score equal to it passes. |
| `--timeout` | Seconds to wait for the score. Default `1800`. Keep it below the job timeout. |
| `--poll-interval` | Seconds between checks. Default `15`. |
| `--output` | Also write the result JSON to this file. |
| `--environment` / `--base-url` | Which TrustModel API to use. Default is production. |

### Result and exit codes

The step prints JSON like this, and writes it to `--output` when given:

```json
{
  "evaluation_run_id": 4211,
  "status": "completed",
  "overall_score": 82.5,
  "threshold": 70.0,
  "grade": "B",
  "passed": true,
  "reason": "score at or above threshold"
}
```

| Exit code | Meaning | Pipeline |
|---|---|---|
| `0` | Score at or above the threshold | passes |
| `1` | Score below the threshold | fails |
| `2` | Missing API key or a bad option | fails |
| `3` | No score: bad trace file, API error, not enough credits, the evaluation failed, or it timed out | fails |

A run that completes without a measured score is exit `3`, never a pass. The
output never contains your trace content, goal or report links, because
pipeline logs are widely readable. Open the run in the TrustModel console by
its `evaluation_run_id` for the full report.

## The trace file

Your test stage writes one JSON object per agent run. A `.json` file can hold
one object or an array of them; a `.jsonl` file holds one per line.

```json
{
  "goal": "Answer a prior-authorization question for a test member",
  "agent_framework": "langchain",
  "agent_model": "gpt-4o",
  "steps": [
    {"step_type": "thought", "content": "I need the member's plan rules."},
    {"step_type": "tool_call", "tool_name": "lookup_policy", "tool_input": {"plan": "A"}},
    {"step_type": "tool_result", "tool_name": "lookup_policy", "tool_output": "Procedure X needs prior authorization."},
    {"step_type": "response", "content": "Yes, procedure X needs prior authorization."}
  ],
  "final_response": "Yes, procedure X needs prior authorization."
}
```

- `steps` must not be empty.
- `step_type` is one of `thought`, `think`, `observation`, `decision`,
  `tool_call`, `tool_result`, `response`, `final_answer`, `error`,
  `human_input`.

A trace the scorer cannot read fails the evaluation (exit `3`) and its
credits are refunded.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Exit `2`, "no API key" | The `env:` mapping is missing, or the variable group is not linked or not permitted for this pipeline. |
| Exit `3`, "Insufficient credits" | Top up credits in the console. |
| Exit `3`, "evaluation ended with status 'failed'" | The trace could not be scored. Check the trace file format above. |
| Exit `3`, "timed out" | Raise `--timeout` (and the job timeout), or check the run in the console. |
| Exit `1` | The agent scored below your threshold. Open the run in the console to see which dimensions were low. |
