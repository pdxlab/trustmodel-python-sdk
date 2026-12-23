"""TRUS-2303: contract/aurora.json says exactly what the SDK sends and reads.

aurora-gateway diffs that file against its OpenAPI schema on every change, so
it must match the SDK. These tests fail when the SDK starts sending or reading
a field the file doesn't list, or stops using one it does.
"""

from __future__ import annotations

import json
from pathlib import Path

from trustmodel.endpoints.guardrails import _build_aurora_body, _decision_from_aurora

CONTRACT = json.loads(
    (Path(__file__).resolve().parent.parent / "contract" / "aurora.json").read_text()
)


def _operation(name):
    (op,) = [o for o in CONTRACT["operations"] if o["operation"] == name]
    return op


GUARDRAILS = _operation("POST /api/v1/guardrails/check")


class _Recording(dict):
    """A dict that records which keys were read."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.read = set()

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)


def _fields_read(policy_action):
    evidence = _Recording(rule_id="r", redactions=["x"], rails_action="audit")
    raw = _Recording(
        decision="allow",
        policy_action=policy_action,
        policy_id="p",
        reason="why",
        trust_score=70,
        latency_ms=3,
        evidence=evidence,
    )
    _decision_from_aurora(raw)
    return (raw.read - {"evidence"}) | {f"evidence.{k}" for k in evidence.read}


def test_guardrails_sends_exactly_what_the_contract_lists():
    sends = GUARDRAILS["sends"]
    common = {"tool": "email.send", "args": {"to": "x"}, "agent_id": "a"}

    assert set(_build_aurora_body(subject=None, policy_name=None, **common)) == set(sends["always"])
    assert set(_build_aurora_body(subject="s", policy_name="p", **common)) == set(
        sends["always"]
    ) | set(sends["sometimes"])


def test_guardrails_reads_exactly_what_the_contract_lists():
    # An older Aurora sends no policy_action, so the SDK falls back to
    # evidence.rails_action; read both shapes.
    read = _fields_read("allow") | _fields_read("")

    assert read == set(GUARDRAILS["reads"]["200"])
