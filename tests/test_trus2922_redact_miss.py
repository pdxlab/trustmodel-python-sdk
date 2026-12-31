"""TRUS-2922 — ``applied_args`` never skips a redaction path silently.

A path that matched nothing used to look like a successful redaction, and the
tool got the value. Now an Edge decision raises and an Aurora decision logs a
warning (Aurora sends a policy's redact path even when the call has no such
field). Rows follow the acceptance table on the ticket. Synthetic data only.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from unittest.mock import patch

import pytest

import trustmodel
from trustmodel.exceptions import ValidationError
from trustmodel.models.guardrails import Decision

from .test_guardrails import _aurora_response, _edge_response, _http_response

SECRET = "000-00-0000"
LOGGER = "trustmodel.models.guardrails"


def _decide(body, args, **client_kwargs):
    client = trustmodel.TrustModelClient(api_key="tm-test-key", **client_kwargs)
    with patch.object(client._session, "post", return_value=_http_response(200, body)):
        return client.guardrails.decide(
            tool="email.send", args=args, agent_id="synthetic-agent", policy_name="synthetic"
        )


def _edge(redactions, args):
    d = _decide(
        _edge_response(verdict="redact", redactions=redactions),
        args,
        edge_url="http://edge.local:8080",
    )
    assert d.source == "edge"
    return d


def _aurora(redactions, args):
    d = _decide(
        _aurora_response(decision="redact", evidence={"rule_id": "r", "redactions": redactions}),
        args,
    )
    assert d.source == "aurora"
    return d


def _warnings(caplog):
    return [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]


@pytest.mark.parametrize("make", [_edge, _aurora], ids=["edge", "aurora"])
def test_path_found_is_redacted_without_error_or_warning(make, caplog):
    args = {"ssn": SECRET, "to": "x"}
    d = make(["args.ssn"] if make is _edge else ["ssn"], args)

    with caplog.at_level(logging.WARNING):
        assert d.applied_args(args) == {"ssn": None, "to": "x"}
    assert _warnings(caplog) == []


def test_edge_miss_raises_and_returns_nothing():
    args = {"to": "x", "body": SECRET}
    d = _edge(["args.ssn"], args)

    with pytest.raises(ValidationError) as exc_info:
        d.applied_args(args)
    assert "'ssn'" in str(exc_info.value)
    assert SECRET not in str(exc_info.value)


def test_aurora_partial_miss_redacts_the_match_and_warns_once(caplog):
    args = {"ssn": SECRET, "to": "x"}
    d = _aurora(["ssn", "dob"], args)

    with caplog.at_level(logging.WARNING):
        out = d.applied_args(args)

    assert out == {"ssn": None, "to": "x"}
    [record] = _warnings(caplog)
    assert "'dob'" in record.getMessage()
    assert "'ssn'" not in record.getMessage()


def test_aurora_no_path_matches_returns_the_copy_and_warns_once(caplog):
    args = {"to": "x", "body": SECRET}
    d = _aurora(["ssn"], args)

    with caplog.at_level(logging.WARNING):
        out = d.applied_args(args)

    assert out == args and out is not args
    assert len(_warnings(caplog)) == 1


def test_aurora_warning_is_logged_on_every_call_with_default_logging():
    """No logging configuration at all, as in a customer's script: Python's
    last-resort handler must print the warning, every call."""
    script = textwrap.dedent(f"""
        from trustmodel.models.guardrails import Decision
        d = Decision(verdict="redact", redactions=["ssn"], source="aurora")
        d.applied_args({{"body": "{SECRET}"}})
        d.applied_args({{"body": "{SECRET}"}})
        """)
    # Import the same trustmodel this test process uses, not an installed copy.
    src = str(Path(trustmodel.__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": src}
    result = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=60
    )

    assert result.returncode == 0, result.stderr
    lines = [ln for ln in result.stderr.splitlines() if "redaction path" in ln]
    assert len(lines) == 2, result.stderr
    assert SECRET not in result.stderr


def test_aurora_dollar_path_is_never_silent(caplog):
    """The gateway accepts ``redact:$.ssn``; the SDK doesn't resolve ``$.``
    (TRUS-2934 converts it on the gateway). Until then it must warn."""
    args = {"ssn": SECRET}
    d = _aurora(["$.ssn"], args)

    with caplog.at_level(logging.WARNING):
        out = d.applied_args(args)

    assert out["ssn"] is None or any("'$.ssn'" in r.getMessage() for r in _warnings(caplog))


def test_edge_dotted_argument_name_raises():
    """An argument whose own name has a dot: Edge sends ``args.p.ssn`` and the
    SDK looks for ``ssn`` inside ``p``. It must not come back as is."""
    args = {"p.ssn": SECRET}
    d = _edge(["args.p.ssn"], args)

    with pytest.raises(ValidationError):
        d.applied_args(args)


@pytest.mark.parametrize("make", [_edge, _aurora], ids=["edge", "aurora"])
def test_messages_never_contain_argument_values(make, caplog):
    args = {"p.ssn": SECRET, "nested": {"value": SECRET}}
    d = make(
        ["args.p.ssn", "args.nested.missing"] if make is _edge else ["p.ssn", "nested.missing"],
        args,
    )

    with caplog.at_level(logging.WARNING):
        try:
            d.applied_args(args)
        except ValidationError as exc:
            assert SECRET not in str(exc)
    for record in caplog.records:
        assert SECRET not in record.getMessage()


def test_allow_decision_is_a_plain_copy(caplog):
    args = {"body": SECRET}
    for d in (
        _decide(_edge_response(verdict="allow"), args, edge_url="http://edge.local:8080"),
        _decide(_aurora_response(decision="allow"), args),
    ):
        with caplog.at_level(logging.WARNING):
            out = d.applied_args(args)
        assert out == args and out is not args
    assert _warnings(caplog) == []


def test_unknown_source_is_strict():
    """A Decision built by hand defaults to ``source="edge"``: it raises, so a
    missing source can never turn a miss into a silent pass."""
    with pytest.raises(ValidationError):
        Decision(verdict="redact", redactions=["ssn"]).applied_args({"body": SECRET})


def test_a_path_inside_an_already_redacted_subtree_is_not_a_miss(caplog):
    with caplog.at_level(logging.WARNING):
        out = Decision(verdict="redact", redactions=["a", "a.b"]).applied_args({"a": {"b": 1}})
    assert out == {"a": None}
    assert _warnings(caplog) == []


def test_a_path_through_a_list_is_a_miss():
    with pytest.raises(ValidationError):
        Decision(verdict="redact", redactions=["to.0.email"]).applied_args(
            {"to": [{"email": SECRET}]}
        )


def test_log_injection_newline_in_a_path_is_escaped(caplog):
    with caplog.at_level(logging.WARNING):
        Decision(verdict="redact", redactions=["x\nFAKE LINE"], source="aurora").applied_args({})
    [record] = _warnings(caplog)
    assert "\n" not in record.getMessage()
