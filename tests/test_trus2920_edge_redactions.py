"""TRUS-2920 — ``applied_args`` redacts after an Edge ``redact`` decision.

Edge names a redacted field from the root of its request (``args.ssn``; pinned
by trustmodel-edge ``tests/test_evaluator.py``). ``applied_args`` walks paths
relative to the tool arguments, so the prefix made every path miss and the
tool ran with the value it was told to redact.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

import trustmodel

from .test_guardrails import _aurora_response, _edge_response, _http_response


def _decide(body, args, **client_kwargs):
    client = trustmodel.TrustModelClient(api_key="tm-test-key", **client_kwargs)
    with patch.object(client._session, "post", return_value=_http_response(200, body)):
        return client.guardrails.decide(
            tool="email.send", args=args, agent_id="synthetic-agent", policy_name="synthetic"
        )


@pytest.mark.parametrize(
    "path, args, expected",
    [
        ("args.ssn", {"ssn": "000-00-0000", "to": "x"}, {"ssn": None, "to": "x"}),
        ("args.p.ssn", {"p": {"ssn": "000-00-0000", "n": 1}}, {"p": {"ssn": None, "n": 1}}),
        # Only the first prefix goes: this field really is called "args".
        ("args.args.ssn", {"args": {"ssn": "000-00-0000"}}, {"args": {"ssn": None}}),
        # An Edge that already sends relative paths keeps working.
        ("ssn", {"ssn": "000-00-0000"}, {"ssn": None}),
        # Not the prefix, just a field whose name starts with it.
        ("argsum", {"argsum": "000-00-0000"}, {"argsum": None}),
    ],
)
def test_edge_redact_is_applied(path, args, expected):
    d = _decide(
        _edge_response(verdict="redact", redactions=[path]), args, edge_url="http://edge.local:8080"
    )

    assert (d.source, d.verdict) == ("edge", "redact")
    assert d.applied_args(args) == expected


def test_aurora_paths_are_left_alone():
    """Aurora already strips its prefix, so a remaining ``args.`` is a real field."""
    args = {"args": {"ssn": "000-00-0000"}, "ssn": "keep"}
    d = _decide(
        _aurora_response(decision="redact", evidence={"rule_id": "r", "redactions": ["args.ssn"]}),
        args,
    )

    assert d.source == "aurora"
    assert d.applied_args(args) == {"args": {"ssn": None}, "ssn": "keep"}
