# trustmodel-python-sdk — Persistent Memory

## Key Architecture Decisions
- **Single client, multiple endpoint classes:** `TrustModelClient` owns the HTTP session and auth; each `endpoints/<name>.py` class receives the client via constructor and delegates all HTTP through it. Never bypass the client to call `requests` directly.
- **Soft telemetry dependency:** The `[telemetry]` extra (OpenInference + OTel) is optional and guarded by try/import in `auto_init()`. Core SDK must work with zero optional deps.
- **Canonical release source:** publish `trustmodel` only through the release workflows in `pdxlab/trustmodel-python-sdk`. CHANGELOG and pyproject.toml define the release version; preserve tag, artifact-verification and OIDC publishing controls.

## Critical Conventions
- Coverage floor is 80% enforced by pytest config — do not drop below it; telemetry and frameworks paths are excluded from coverage (see `pyproject.toml [tool.coverage.run] omit`)
- Python 3.7 baseline: use `from __future__ import annotations`, avoid walrus operator, `match`, and `X | Y` union syntax; `compat.py` holds compatibility shims
- Commit message format: `type(scope): message (TRUS-NNNN)` — the TRUS ticket suffix is required for feature/fix commits

## Related Repos
- **pdxlab/aurora-gateway** — Django REST API backend; this SDK calls its endpoints at `api.trustmodel.ai`. Contract tests in `tests/test_contract_aurora.py` validate the wire format.
- **pdxlab/trustmodel-mcp-server** — TypeScript MCP server (`@trustmodel/mcp-server` on npm); uses similar API patterns but is a separate package
- Optional private/local agent instructions are not part of this public repository; shared context must remain usable without them.
