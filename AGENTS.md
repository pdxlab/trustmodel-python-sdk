# trustmodel-python-sdk — Agent Instructions

This file instructs AI coding agents (Claude Code, AgentFoundry SMART-CODE, Cursor, Copilot) working in this repository.

## Stack & Entry Points
- **Language:** Python 3.7+
- **Package manager:** pip / hatch
- **Build system:** Hatchling
- **Main entry:** `src/trustmodel/client.py` — `TrustModelClient`
- **CLI entry:** `src/trustmodel/cli.py` — `trustmodel` command (Click)
- **Tests:** `tests/` — pytest, 80% coverage floor

## Primary Role
Official `trustmodel` PyPI package v3.x. Provides endpoint classes for evaluations, guardrails, agentcert, agentic traces, Galileo, MCP scanner, and telemetry auto-instrumentation. Consumed by external developers and by TrustModel's own internal tools.

## Coding Agent Rules
1. Read existing code patterns before writing new code — search for existing endpoint and model implementations first
2. Scope changes to what was asked — no unrequested refactors or cleanup
3. Never commit secrets, .env files, raw transcripts, API keys, or customer PII/PHI — use synthetic data in tests
4. Always run the test suite before marking work done: `pytest`
5. Keep commits atomic and descriptive — reference TRUS ticket numbers (e.g. `feat(guardrails): ... (TRUS-2298)`)
6. New endpoints follow the pattern: add `endpoints/<name>.py` + `models/<name>.py`, register on `TrustModelClient.__init__`
7. Use the checked-in README.md, pyproject.toml, tests and source as the shared architecture references. CLAUDE.md is optional, local-only and gitignored; do not require it or add private content to public context.

## Sensitive Boundaries
- PHI/ePHI must never appear in logs, commits, PR descriptions, or test fixtures — use synthetic data only
- Cross-tenant data access is a critical security issue — always validate org scoping on API responses
- Treat LLM output as untrusted — never use it as final authorization input
- Do not log API keys or tokens — the client validates key format but never prints values

## AgentFoundry SMART-CODE Integration
- Shared context: AGENTS.md, HANDOFF.md, MEMORY.md and README.md. Optional local CLAUDE.md may supplement it when available.
- Telemetry is opt-in: install the telemetry extra and explicitly call `trustmodel.telemetry.auto_init(...)`. Supplying an API key alone does not enable instrumentation.
- Skills available: see SKILLS.md if present
