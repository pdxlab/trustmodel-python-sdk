"""SDK <-> server contract check against the QA API (TRUS-2300).

Runs the SDK installed from this checkout against the real QA server, so a
server change the unit tests' fixtures don't know about is caught.

Synthetic data only, against a synthetic QA org. Never production: the host
must be under .pdxqa.com. Prints step results, never the key or org id.

    pip install . && python contract/qa_check.py

TRUSTMODEL_CONTRACT_SCOPE: "all" (default; the nightly run here) or "decide"
(aurora-gateway's QA deploy runs this after every deploy). "decide" skips the
evaluation and agentic steps, which start real QA runs and cost credits.

Env: TRUSTMODEL_CONTRACT_BASE_URL, TRUSTMODEL_CONTRACT_API_KEY,
     TRUSTMODEL_CONTRACT_ORG_ID, TRUSTMODEL_CONTRACT_SCOPE, and for "all":
     TRUSTMODEL_CONTRACT_EVAL_MODEL, TRUSTMODEL_CONTRACT_EVAL_VENDOR,
     TRUSTMODEL_CONTRACT_EVAL_CATEGORY
"""

import json
import os
import sys
import tempfile
from urllib.parse import urlparse

import requests.adapters

from trustmodel import TrustModelClient

# Seeded on QA by aurora-gateway `seed_sdk_contract_fixtures` (TRUS-2300).
AGENT_ID = "sdk-contract-agent"
POLICY_NAME = "sdk-contract-check"
EXPECTED = [
    ("contract.allow", "allow", "contract-allow"),
    ("contract.deny", "deny", "contract-deny"),
]


def require_env(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set")
    return value


scope = os.environ.get("TRUSTMODEL_CONTRACT_SCOPE") or "all"
if scope not in ("all", "decide"):
    raise SystemExit('TRUSTMODEL_CONTRACT_SCOPE must be "all" or "decide"')

base_url = require_env("TRUSTMODEL_CONTRACT_BASE_URL")
if not (urlparse(base_url).hostname or "").endswith(".pdxqa.com"):
    raise SystemExit("TRUSTMODEL_CONTRACT_BASE_URL must be a QA host (*.pdxqa.com)")

# Record each request's method, path and status (never headers or bodies) for
# the failure report.
calls = []
_send = requests.adapters.HTTPAdapter.send


def _recording_send(self, request, *args, **kwargs):
    response = _send(self, request, *args, **kwargs)
    calls.append((request.method, urlparse(request.url).path, response.status_code))
    return response


requests.adapters.HTTPAdapter.send = _recording_send

# No Edge: decide() must answer from Aurora. fail_mode "closed", so an outage
# raises instead of becoming an allow. No retries: a retried POST could start
# a second paid run.
os.environ.pop("TRUSTMODEL_EDGE_URL", None)
client = TrustModelClient(
    api_key=require_env("TRUSTMODEL_CONTRACT_API_KEY"),
    base_url=base_url,
    organization_id=require_env("TRUSTMODEL_CONTRACT_ORG_ID"),
    fail_mode="closed",
    max_retries=0,
)

results = []


def step(name, fn):
    del calls[:]
    try:
        fn()
    except Exception as exc:  # report every step, even after one fails
        results.append(False)
        status = getattr(exc, "status_code", None)
        print(
            f"FAIL  {name}{f' (HTTP {status})' if status else ''}: {type(exc).__name__}: {exc}"[
                :800
            ]
        )
        for method, path, code in calls:
            print(f"      {method} {path} -> {code}")
    else:
        results.append(True)
        print(f"PASS  {name}")


def check_decide(tool, verdict, rule_id):
    def run():
        d = client.guardrails.decide(
            tool=tool, args={"synthetic": True}, agent_id=AGENT_ID, policy_name=POLICY_NAME
        )
        assert d.source == "aurora", f"source={d.source!r}"
        assert d.verdict == verdict, f"verdict={d.verdict!r}"
        assert d.rule_id == rule_id, f"rule_id={d.rule_id!r}: not the seeded rule"
        assert d.rule_id != "fail_open"
        assert not d.stale, "stale decision"
        assert not d.reason.endswith("_org_default"), "org fail-mode reply, not a policy decision"

    return run


def check_evaluation():
    run = client.evaluations.create(
        model_identifier=require_env("TRUSTMODEL_CONTRACT_EVAL_MODEL"),
        vendor_identifier=require_env("TRUSTMODEL_CONTRACT_EVAL_VENDOR"),
        # One category: each costs credits, and the default is all of them.
        categories=[require_env("TRUSTMODEL_CONTRACT_EVAL_CATEGORY")],
        trigger_source="sdk-contract-check",
    )
    assert run.id, "no run id"
    fetched = client.evaluations.get(run.id)
    assert str(fetched.id) == str(run.id), "get() returned a different run"


def check_agentic():
    trace = {
        "goal": "Synthetic contract-check run",
        "name": "sdk-contract-check",
        "steps": [
            {"step_type": "thought", "content": "Synthetic step."},
            {"step_type": "final_answer", "content": "Done."},
        ],
    }
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "trace.json")
        with open(path, "w") as f:
            json.dump(trace, f)
        run = client.agentic.evaluate(
            file_path=path,
            goal=trace["goal"],
            name=trace["name"],
            agent_framework="custom",
            agent_model="synthetic-model",
            governed_agent=AGENT_ID,
        )
    assert run.evaluation_run_id, "no evaluation_run_id"


for tool, verdict, rule_id in EXPECTED:
    step(
        f"guardrails.decide({tool}) is a policy {verdict} from Aurora",
        check_decide(tool, verdict, rule_id),
    )
# Credit-spending steps: nightly only.
if scope == "all":
    step("evaluations.create() returns a run id that get() can fetch", check_evaluation)
    step("agentic.evaluate() accepts a trace", check_agentic)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
