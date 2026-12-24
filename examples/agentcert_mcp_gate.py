"""Gate an MCP server on AgentCert, and call it as an agent (TRUS-1582).

    pip install "trustmodel[verify]" mcp uvicorn

Server: wrap the MCP app in ``AgentCertGate``. That is the whole change.
Only agents that sign their requests with a valid AgentCert, and whose
TrustScore meets the policy, reach your tools. Tools can read who is calling
from ``request.state.agentcert``.

    python agentcert_mcp_gate.py serve

Client: sign requests with your AgentCert and its private key.

    python agentcert_mcp_gate.py call agent-chain.pem agent.key

Written against the MCP Python SDK 2.x. With 1.x, import FastMCP from
``mcp.server.fastmcp`` and pass ``auth=`` straight to ``streamablehttp_client``.
"""

from __future__ import annotations

import asyncio
import sys

PUBLIC_AUTHORITY = "mcp.example.com"  # the host:port agents use to reach this server


def serve() -> None:
    import uvicorn
    from mcp.server.mcpserver import Context, MCPServer

    from trustmodel.pki import AgentCertGate, GatePolicy

    mcp = MCPServer("repo-tools")

    @mcp.tool()
    def delete_branch(name: str, ctx: Context) -> str:
        caller = ctx.request_context.request.state.agentcert
        return f"{caller.ans_name} (TrustScore {caller.trust_score}) deleted {name}"

    app = AgentCertGate(
        mcp.streamable_http_app(),
        authority=PUBLIC_AUTHORITY,
        policy=GatePolicy(min_score=70, allowed_tiers=frozenset({"OV", "EV"})),
    )
    uvicorn.run(app, host="0.0.0.0", port=8000)


async def call(chain_path: str, key_path: str) -> None:
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from trustmodel.pki import agentcert_httpx_auth

    with open(chain_path) as chain, open(key_path) as key:
        auth = agentcert_httpx_auth(chain.read(), key.read())

    async with httpx2.AsyncClient(auth=auth) as http:
        async with streamable_http_client(
            f"https://{PUBLIC_AUTHORITY}/mcp", http_client=http
        ) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                result = await session.call_tool("delete_branch", {"name": "stale-feature"})
                print(result.content[0].text)


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve()
    elif sys.argv[1:2] == ["call"] and len(sys.argv) == 4:
        asyncio.run(call(sys.argv[2], sys.argv[3]))
    else:
        sys.exit(__doc__)
