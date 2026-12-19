"""TRUS-2780 — compliance scope in the Python SDK.

``agentic.evaluate`` sends the optional ``jurisdiction`` / ``party_role``;
the detail model exposes ``compliance_scope`` and each framework's
``law_key``; ``frameworks.scope_options()`` lists the allowed values.
All synthetic.
"""

import json
from unittest.mock import MagicMock, Mock, patch

import pytest

import trustmodel
from trustmodel.models import AgenticEvaluationDetail, ComplianceScope
from trustmodel.models.frameworks import Framework

DETAIL = {
    "id": 7,
    "status": "completed",
    "created_at": "2026-12-17T10:00:00Z",
    "updated_at": "2026-12-17T10:05:00Z",
    "compliance_frameworks": [
        {"id": "f1", "slug": "fcra", "name": "FCRA", "law_key": "FCRA"},
        {"id": "f2", "slug": "owasp-asi", "name": "OWASP", "law_key": None},
    ],
    "compliance_scope": {
        "frameworks": ["FCRA"],
        "jurisdiction": "US",
        "party_role": "debt_collector",
        "assessed_by": "trustmodel",
        "as_of": "2026-12-17",
    },
}


@pytest.fixture
def client():
    return trustmodel.TrustModelClient(api_key="tm-test-key")


@pytest.fixture
def trace_file(tmp_path):
    path = tmp_path / "trace.json"
    path.write_text(json.dumps({"steps": [{"action": "search"}]}))
    return str(path)


def _evaluate(client, trace_file, **kwargs):
    with patch.object(client, "get") as get, patch.object(client, "post") as post, patch(
        "trustmodel.endpoints.agentic.requests.put"
    ) as put, patch("trustmodel.endpoints.agentic.tqdm") as tqdm:
        get.side_effect = [
            {
                "credits_required": 10.0,
                "amount": 1000,
                "display_amount": "$10.00",
                "currency": "USD",
                "product_name": "Agentic Trace Evaluation",
            },
            {
                "api_key_name": "k",
                "api_key_display": "tm-test...0000",
                "credit_limit": 100,
                "credits_used": 0,
                "credits_remaining": 100,
                "status": "active",
                "addon_credits_remaining": 0.0,
                "total_credits_available": 100.0,
                "is_developer_plan": False,
            },
        ]
        post.side_effect = [
            {
                "url": "https://storage.example.com/upload",
                "file_path": "agent-traces/org-1/x.json",
                "expires_in": 900,
                "max_file_size": 52428800,
            },
            {"evaluation_run_id": 1, "status": "processing", "message": "ok"},
        ]
        put.return_value = Mock(raise_for_status=Mock())
        tqdm.return_value = MagicMock()
        client.agentic.evaluate(
            file_path=trace_file, goal="g", name="n", agent_framework="langchain", **kwargs
        )
        return post.call_args_list[1][1]["data"]


def test_evaluate_sends_declared_scope(client, trace_file):
    body = _evaluate(client, trace_file, jurisdiction="EU", party_role="deployer")
    assert body["jurisdiction"] == "EU"
    assert body["party_role"] == "deployer"


def test_evaluate_omits_scope_when_not_given(client, trace_file):
    body = _evaluate(client, trace_file)
    assert "jurisdiction" not in body
    assert "party_role" not in body


def test_evaluate_sends_a_blank_scope_so_the_server_rejects_it(client, trace_file):
    # A blank config value must reach the server (400, no credits charged),
    # not be dropped into a paid run with no scope.
    body = _evaluate(client, trace_file, jurisdiction="", party_role="")
    assert body["jurisdiction"] == ""
    assert body["party_role"] == ""


def test_detail_exposes_scope_and_law_keys():
    detail = AgenticEvaluationDetail(**DETAIL)
    assert isinstance(detail.compliance_scope, ComplianceScope)
    assert detail.compliance_scope.frameworks == ["FCRA"]
    assert detail.compliance_scope.party_role == "debt_collector"
    assert [f.law_key for f in detail.compliance_frameworks] == ["FCRA", None]


def test_not_assessed_scope_parses():
    data = dict(DETAIL)
    data["compliance_scope"] = {
        **DETAIL["compliance_scope"],
        "jurisdiction": None,
        "party_role": None,
        "assessment_status": "not_assessed",
    }
    scope = AgenticEvaluationDetail(**data).compliance_scope
    assert scope.assessment_status == "not_assessed"
    assert scope.jurisdiction is None and scope.party_role is None


def test_detail_without_scope_from_an_older_server_still_parses():
    old = {k: v for k, v in DETAIL.items() if k != "compliance_scope"}
    old["compliance_frameworks"] = [{"id": "f1", "slug": "fcra", "name": "FCRA"}]
    detail = AgenticEvaluationDetail(**old)
    assert detail.compliance_scope is None
    assert detail.compliance_frameworks[0].law_key is None


def test_scope_options(client):
    with patch.object(client, "get") as get:
        get.return_value = {"jurisdictions": ["EU", "US"], "party_roles": ["deployer"]}
        options = client.frameworks.scope_options()
    get.assert_called_once_with("/api/agent-evaluation/compliance-scope-options/")
    assert options == {"jurisdictions": ["EU", "US"], "party_roles": ["deployer"]}


def test_framework_law_key():
    fw = Framework(id="1", name="HIPAA", slug="hipaa", law_key="HIPAA_1996")
    assert fw.law_key == "HIPAA_1996"
    assert Framework(id="2", name="x", slug="x").law_key is None
