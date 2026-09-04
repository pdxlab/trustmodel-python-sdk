# Repo Conventions — trustmodel-python-sdk

> Argus enforces these as the local standard. A violation is at least `minor`; a
> **security** convention violation is `major`+.
>
> **These are SEEDS**, derived from the repo layout, CLAUDE.md and the shared
> backend rules — not from a full audit. Curate them via PR as the team learns;
> a wrong convention is worse than no convention. Argus proposes additions as
> "📝 Memory suggestion" in its reviews; a human merges them.

## What this repo is
- The **published** Python SDK (`src/trustmodel`). Users pin a version; we cannot
  patch their installs. `api-compat` is the highest-weight skill here.

## Public-surface rules
- Anything exported from `trustmodel/__init__.py` is a contract. A removed or
  renamed symbol, a changed signature, or changed semantics without a major
  version bump is a `blocker`, and needs a CHANGELOG entry.
- Adding a **required** parameter to an existing public function is breaking;
  add an optional one with a safe default instead.
- `compat.py` exists to absorb this — route deprecations through it with a
  deprecation warning and a removal version, don't delete in place.
- `endpoints/**` and `models/**` mirror aurora-gateway's contracts. A response
  shape change here should line up with an aurora-gateway change — flag drift in
  either direction.
- `oauth/**` handles user credentials: no token logging, no token in a URL,
  refresh must be concurrency-safe (two threads must not both refresh and
  invalidate each other).

## Tests & release
- Every public behaviour change needs a test that would fail without it, and a
  bug fix needs a regression test.
- The version bump and CHANGELOG entry belong in the same PR as the change.

## Errors, logging, secrets (org-wide)
- Never `except: pass` — log with context (ids, not PII) and a correlation id.
- Never log or return tokens, passwords, bulk emails, or full request bodies.
- No secrets in code, tests, or fixtures — automatic `blocker`.
- PHI/ePHI and credentials never reach logs, tickets, PR bodies, or test data.
  Use synthetic or properly de-identified test data.

## Authorization (org-wide)
- Authentication is not authorization. Validate the whole chain:
  User → Organization → Permission → Resource → Action, server-side.
- Never trust a client-supplied organization, tenant, or resource id as proof of
  access. Cross-tenant exposure is a `blocker`.
