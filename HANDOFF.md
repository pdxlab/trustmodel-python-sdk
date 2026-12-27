# trustmodel-python-sdk — Handoff & Status

**Last updated:** 2026-12-26
**Branch:** main @ c218cf9cdd3fb28549c2146f8792db4c4c656806

## Current Status

v3.12.0 is the latest published release (PyPI). Recent work:

- **TRUS-2298 (v3.12.0):** Decision parity — guardrails now omits `policy_name` when not provided and correctly reports monitor mode in the response
- **TRUS-2840 (#91):** `trustmodel scan --agent` / `--rag` CLI commands scan your own endpoint directly
- **TRUS-2824 (#85):** CLI `scan` output aligned, preview tier displayed, `quick_scan()` helper added

## Open Work
- Open PRs: 6
- Check current PRs: `gh pr list --repo pdxlab/trustmodel-python-sdk`
- Check open issues: `gh issue list --repo pdxlab/trustmodel-python-sdk --state open`

## Known Issues
- Python 3.7 compatibility requires careful use of `compat.py` and conditional deps in pyproject.toml — do not use walrus operator, `|` union types, or `match` statements without guards
- Telemetry extra requires Python 3.10+ (OpenInference instrumentors); core SDK is 3.7+
- Select a supported environment or explicit base URL through the public client/CLI configuration; consult the README for endpoint configuration.

## Deployment
1. Update the version and release notes in a reviewed PR; run the CI test matrix and release-workflow selftests.
2. Follow `.github/workflows/release.yml`: a supported `vX.Y.Z` tag on reviewed main code builds/verifies artifacts, publishes to TestPyPI using OIDC Trusted Publishing, and creates the GitHub release.
3. After the TestPyPI release checks pass, an authorized maintainer dispatches `.github/workflows/publish-production.yml` with `version=X.Y.Z`. It verifies the main-line tag and release artifacts, then publishes the checked artifacts through OIDC Trusted Publishing.
4. Publish only through this repository's release workflows; do not replace them with a local `twine upload` or stored PyPI credentials.

## Next Steps
- Telemetry endpoints parity: verify `auto_init()` correctly handles Weave and Arize transformers as the backend ships new transformer types
- Lending endpoints: add `client.lending` endpoint class when aurora-gateway TRUS-657 ships
- Expand CLI scan coverage for RAG evaluation result display
- Investigate open PRs for merge readiness

## Environment Variables Required
- `TRUSTMODEL_API_KEY` — API key for authenticated calls (format: `tm-...`)
- `TRUSTMODEL_EDGE_URL` — optional Edge/AGP proxy URL
- Environment selection uses the client `environment=` argument or CLI `--environment` (`local` | `qa` | `production`), with an explicit base-URL override when needed. There is no automatic `TRUSTMODEL_ENV` lookup.
- Publishing credentials are short-lived OIDC tokens acquired by the release workflows; local PyPI credentials are not required.
