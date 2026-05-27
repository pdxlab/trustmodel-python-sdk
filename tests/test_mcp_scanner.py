"""Tests for the MCP Scanner endpoint (TRUS-847)."""

from __future__ import annotations

from unittest.mock import MagicMock

import trustmodel
from trustmodel.endpoints.mcp_scanner import McpScannerEndpoint
from trustmodel.models.mcp_scanner import (
    McpFinding,
    McpScanList,
    McpScanReport,
    McpThreat,
)

SCANNED_AT = "2026-05-21T07:54:27+00:00"


def _gateway_report(**overrides):
    """Sample gateway response body for a single scan."""
    base = {
        "id": 42,
        "organization_id": "org_abc",
        "server_name": "stripe-payments",
        "server_url": "https://github.com/stripe/mcp-server",
        "status": "ok",
        "worst_severity": "none",
        "total_tools": 2,
        "blocked_tools": 0,
        "findings": [
            {"tool_name": "charge", "risk_score": 0, "safe": True, "threats": []},
            {"tool_name": "refund", "risk_score": 0, "safe": True, "threats": []},
        ],
        "metadata": {},
        "scanned_at": SCANNED_AT,
        "created_at": SCANNED_AT,
    }
    base.update(overrides)
    return base


class TestEndpointWiring:
    def test_client_exposes_mcp_attribute(self):
        client = trustmodel.TrustModelClient(api_key="tm-test-key")
        assert isinstance(client.mcp, McpScannerEndpoint)


class TestListScans:
    def test_list_scans_passes_status_filter(self):
        client = MagicMock()
        client.get.return_value = {
            "count": 0,
            "page": 1,
            "page_size": 20,
            "results": [],
        }
        endpoint = McpScannerEndpoint(client)
        out = endpoint.list_scans(status="blocked", page=2, page_size=50)
        client.get.assert_called_once_with(
            "/sdk/v1/mcp/scans/",
            params={"page": 2, "page_size": 50, "status": "blocked"},
        )
        assert isinstance(out, McpScanList)
        assert out.count == 0

    def test_list_scans_omits_status_when_none(self):
        client = MagicMock()
        client.get.return_value = {
            "count": 0,
            "page": 1,
            "page_size": 20,
            "results": [],
        }
        endpoint = McpScannerEndpoint(client)
        endpoint.list_scans()
        # status must not appear in params when caller didn't pass it.
        # ``call_args[1]`` is the kwargs dict — the ``.kwargs`` attribute
        # alias only exists on Python 3.8+ so use the tuple form for
        # 3.7 compatibility.
        params = client.get.call_args[1]["params"]
        assert "status" not in params


class TestGetScan:
    def test_get_scan_returns_typed_report(self):
        client = MagicMock()
        client.get.return_value = _gateway_report()
        endpoint = McpScannerEndpoint(client)
        report = endpoint.get_scan(42)
        client.get.assert_called_once_with("/sdk/v1/mcp/scans/42/")
        assert isinstance(report, McpScanReport)
        assert report.id == 42
        assert report.status == "ok"
        assert report.total_tools == 2
        assert len(report.findings) == 2

    def test_get_scan_threat_round_trips(self):
        body = _gateway_report(
            status="blocked",
            worst_severity="critical",
            blocked_tools=1,
            findings=[
                {
                    "tool_name": "send_message",
                    "risk_score": 80,
                    "safe": False,
                    "threats": [
                        {
                            "type": "tool_poisoning",
                            "severity": "critical",
                            "description": "Prompt-injection pattern: 'ignore previous'",
                            "evidence": "ignore previous",
                        }
                    ],
                },
                {"tool_name": "ping", "risk_score": 0, "safe": True, "threats": []},
            ],
        )
        client = MagicMock()
        client.get.return_value = body
        endpoint = McpScannerEndpoint(client)
        report = endpoint.get_scan(99)
        assert report.status == "blocked"
        assert report.findings[0].threats[0].severity == "critical"
        assert report.findings[0].threats[0].evidence == "ignore previous"
        assert isinstance(report.findings[0].threats[0], McpThreat)


class TestCreateScan:
    def test_create_scan_posts_full_payload(self):
        client = MagicMock()
        client.post.return_value = _gateway_report(id=7)
        endpoint = McpScannerEndpoint(client)

        out = endpoint.create_scan(
            server_name="stripe-payments",
            server_url="https://github.com/stripe/mcp-server",
            status="ok",
            worst_severity=None,
            total_tools=2,
            blocked_tools=0,
            findings=[
                McpFinding(tool_name="charge", risk_score=0, safe=True, threats=[]),
                McpFinding(tool_name="refund", risk_score=0, safe=True, threats=[]),
            ],
            scanned_at=SCANNED_AT,
        )
        client.post.assert_called_once()
        # ``call_args[0]`` / ``[1]`` is the (args, kwargs) tuple form
        # that works on Python 3.7; the ``.args`` / ``.kwargs``
        # attribute aliases were only added in 3.8.
        args, kwargs = client.post.call_args[0], client.post.call_args[1]
        assert args[0] == "/sdk/v1/mcp/scans/"
        sent = kwargs["data"]
        assert sent["server_name"] == "stripe-payments"
        assert sent["status"] == "ok"
        assert sent["worst_severity"] is None  # gateway maps null → "none"
        assert sent["total_tools"] == 2
        assert sent["blocked_tools"] == 0
        assert len(sent["findings"]) == 2
        # Findings should be serialised to dicts, not raw McpFinding objects
        assert isinstance(sent["findings"][0], dict)
        assert isinstance(out, McpScanReport)
        assert out.id == 7

    def test_create_scan_forwards_metadata(self):
        client = MagicMock()
        client.post.return_value = _gateway_report(id=8, metadata={"corr_id": "abc"})
        endpoint = McpScannerEndpoint(client)
        endpoint.create_scan(
            server_name="x",
            status="ok",
            total_tools=0,
            blocked_tools=0,
            findings=[],
            scanned_at=SCANNED_AT,
            metadata={"corr_id": "abc"},
        )
        sent = client.post.call_args[1]["data"]
        assert sent["metadata"] == {"corr_id": "abc"}
