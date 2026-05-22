"""Models for the MCP Scanner SDK surface (TRUS-847).

Mirrors the shape produced by ``trustmodel-mcp-server``'s
``trustmodel_mcp_scan_server`` MCP tool and persisted by the
``aurora-gateway/mcp_scanner`` Django app. The shapes are deliberately
kept 1:1 with both the upstream TS ``ScanReport`` and the gateway's
``CreateMcpScanSerializer`` so the same JSON round-trips end-to-end
without translation layers.
"""

from __future__ import annotations

import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

# ``typing.Literal`` only exists on Python 3.8+; the SDK still supports
# 3.7 per ``requires-python = ">=3.7"`` in pyproject.toml, so import the
# 3.7 backport from ``typing_extensions`` (already a hard dep).
if sys.version_info >= (3, 8):
    from typing import Literal
else:
    from typing_extensions import Literal

from trustmodel.compat import BaseModel, Field

McpScanStatus = Literal["ok", "warning", "blocked"]
McpScanSeverity = Literal["none", "low", "medium", "high", "critical"]
McpThreatSeverity = Literal["low", "medium", "high", "critical"]


class McpThreat(BaseModel):
    """One AGT threat detected on a single tool definition."""

    type: str = Field(
        ...,
        description=(
            "Threat category, e.g. tool_poisoning / typosquatting / "
            "hidden_instruction / rug_pull."
        ),
    )
    severity: McpThreatSeverity = Field(..., description="Threat severity.")
    description: str = Field(..., description="Human-readable threat description.")
    evidence: Optional[str] = Field(
        None,
        description="Quoted evidence snippet from the tool definition, if any.",
    )


class McpFinding(BaseModel):
    """Per-tool finding — one entry per tool scanned."""

    tool_name: str
    risk_score: int = Field(..., ge=0)
    safe: bool
    threats: List[McpThreat] = Field(default_factory=list)


class McpScanReport(BaseModel):
    """Full scan report as returned by the MCP server's scan_server tool.

    Also the body shape ``client.mcp.create_scan`` accepts (POST) and the
    detail shape ``client.mcp.get_scan`` returns (GET).
    """

    id: Optional[int] = Field(
        None, description="Gateway-assigned id; absent on unpersisted reports."
    )
    organization_id: Optional[str] = Field(
        None, description="Gateway-assigned org tag; absent on unpersisted reports."
    )

    server_name: str
    server_url: Optional[str] = None

    status: McpScanStatus
    worst_severity: McpScanSeverity = Field(
        default="none",
        description=(
            "Aggregated worst severity. The TS scanner emits ``null`` for clean "
            'scans; the SDK normalises that to ``"none"`` so the field is '
            "always a string."
        ),
    )
    total_tools: int = Field(..., ge=0)
    blocked_tools: int = Field(..., ge=0)

    findings: List[McpFinding] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)

    scanned_at: datetime
    created_at: Optional[datetime] = None


class McpScanSummary(BaseModel):
    """Lighter list-view shape returned by ``GET /sdk/v1/mcp/scans/``."""

    id: int
    server_name: str
    server_url: str = ""
    status: McpScanStatus
    worst_severity: McpScanSeverity = "none"
    total_tools: int
    blocked_tools: int
    scanned_at: datetime
    created_at: datetime


class McpScanList(BaseModel):
    """Paginated wrapper around ``McpScanSummary``."""

    count: int
    page: int
    page_size: int
    results: List[McpScanSummary] = Field(default_factory=list)
