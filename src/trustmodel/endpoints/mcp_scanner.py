"""MCP Scanner endpoint wrapper for the TrustModel SDK (TRUS-847).

CRUD over ``/sdk/v1/mcp/scans/`` — list, get, and create scan reports.

The actual AGT scanning runs upstream in ``trustmodel-mcp-server`` (the
TS package — Python AGT 3.6.0 doesn't ship an MCP scanner) and the
gateway only persists. This wrapper therefore intentionally does **not**
implement an in-process ``scan_server(url)`` convenience: the only Python
path to a scan is to either (a) drive the MCP server via stdio and POST
the resulting report here for storage, or (b) POST a report computed by
some other client. A ``scan_server`` convenience that spawns the MCP
server as a subprocess is a follow-up — see the TRUS-847 PR description.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from ..models.mcp_scanner import (
    McpFinding,
    McpScanList,
    McpScanReport,
    McpScanStatus,
)

if TYPE_CHECKING:
    from ..client import TrustModelClient

logger = logging.getLogger(__name__)


class McpScannerEndpoint:
    """Surfaces the gateway's ``/sdk/v1/mcp/scans/`` API as ``client.mcp.*``.

    Example:
        >>> # 1. After running the MCP tool externally (e.g. via stdio),
        >>> #    persist the resulting ScanReport for the dashboard:
        >>> persisted = client.mcp.create_scan(
        ...     server_name="stripe-payments",
        ...     server_url="https://github.com/stripe/mcp-server",
        ...     status="ok",
        ...     worst_severity=None,
        ...     total_tools=2,
        ...     blocked_tools=0,
        ...     findings=[],
        ...     scanned_at="2026-05-21T07:54:27Z",
        ... )
        >>> persisted.id
        7
        >>>
        >>> # 2. List recent scans for the dashboard view:
        >>> page = client.mcp.list_scans(status="blocked")
        >>> page.count
        3
        >>>
        >>> # 3. Drill into a single scan:
        >>> scan = client.mcp.get_scan(7)
        >>> scan.status
        'ok'
    """

    def __init__(self, client: "TrustModelClient") -> None:
        self._client = client

    # ── Read ───────────────────────────────────────────────────────────────

    def list_scans(
        self,
        *,
        status: Optional[McpScanStatus] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> McpScanList:
        """Paginated list of persisted MCP scans for the auth'd org.

        Args:
            status: Optional filter (``"ok"`` / ``"warning"`` / ``"blocked"``).
            page: 1-indexed page number.
            page_size: Page size, max 100 (server-side cap).
        """
        params: Dict[str, Any] = {"page": page, "page_size": page_size}
        if status is not None:
            params["status"] = status
        response = self._client.get("/sdk/v1/mcp/scans/", params=params)
        return McpScanList.model_validate(response)

    def get_scan(self, scan_id: int) -> McpScanReport:
        """Fetch a single scan with its per-tool findings."""
        response = self._client.get(f"/sdk/v1/mcp/scans/{scan_id}/")
        return McpScanReport.model_validate(response)

    # ── Write ──────────────────────────────────────────────────────────────

    def create_scan(
        self,
        *,
        server_name: str,
        status: McpScanStatus,
        total_tools: int,
        blocked_tools: int,
        findings: List[McpFinding],
        scanned_at: str,
        server_url: Optional[str] = None,
        worst_severity: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> McpScanReport:
        """Persist a ScanReport produced upstream by trustmodel-mcp-server.

        Args:
            server_name: Display name of the scanned MCP server.
            status: Roll-up status from the scanner (``ok`` / ``warning`` / ``blocked``).
            total_tools: Number of tools scanned.
            blocked_tools: Number of tools the scanner flagged unsafe.
            findings: Per-tool findings list (each entry an ``McpFinding``).
            scanned_at: ISO-8601 timestamp the scanner emitted.
            server_url: Optional URL/repo of the scanned server.
            worst_severity: ``low`` / ``medium`` / ``high`` / ``critical`` or
                ``None`` for clean scans. The gateway normalises ``None`` to
                ``"none"`` for filtering ergonomics.
            metadata: Free-form caller metadata (correlation id, etc.).
        """
        payload: Dict[str, Any] = {
            "server_name": server_name,
            "status": status,
            "total_tools": total_tools,
            "blocked_tools": blocked_tools,
            # Pydantic models serialise to dict — we feed the API the raw
            # dict shape the gateway expects.
            "findings": [
                f.model_dump(mode="json") if hasattr(f, "model_dump") else dict(f)
                for f in findings
            ],
            "scanned_at": scanned_at,
            "metadata": metadata or {},
        }
        if server_url is not None:
            payload["server_url"] = server_url
        # `worst_severity=None` is meaningful — the gateway accepts it as
        # the clean-scan marker and maps to "none" internally — so we
        # forward it untouched when callers pass it explicitly.
        payload["worst_severity"] = worst_severity
        response = self._client.post("/sdk/v1/mcp/scans/", data=payload)
        return McpScanReport.model_validate(response)
