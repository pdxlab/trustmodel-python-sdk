# Repo Conventions — trustmodel-python-sdk

> Argus enforces these as the local standard. A violation is at least `minor`; a
> **security** convention violation is `major`+.
>
> Rewritten 2026-09-08 against `main` after review. The first draft mis-described
> `compat.py` and referenced a `CLAUDE.md` that does not exist.

## What this repo is
- The **published** Python SDK (`src/trustmodel`). Users pin a version; we cannot
  patch their installs. `api-compat` carries more weight here than anywhere else.
- Layout: `client.py`, `endpoints/`, `models/`, `oauth/`, `telemetry/`, `utils/`,
  `cli.py`, `exceptions.py`, `compat.py`.

## Public surface
- `__init__.py` declares an explicit **`__all__`** (and conditionally appends
  `auto_init`). Anything in it is a contract: a removed or renamed symbol, a changed
  signature, or changed semantics without a major bump is a `blocker`, and needs a
  CHANGELOG entry.
- Adding a **required** parameter to an existing public function is breaking — add an
  optional one with a safe default instead.

## Deprecations live in `utils/version.py`, not `compat.py`
- **`compat.py` is the Pydantic v1/v2 compatibility layer.** It is not the
  deprecation shim; do not describe it as one.
- Deprecations go through `utils/version.py`: the `deprecate()` helper and the
  `@deprecated` decorator, which emit `DeprecationWarning` via `warnings.warn` with
  `stacklevel=3` so the warning points at the caller. A deletion-in-place instead of
  a deprecation cycle is a `major` finding.
- `parse_version` / `compare_versions` also live there — version comparison should
  reuse them rather than string-compare.

## Version bumps touch two files
- `pyproject.toml` and `.bumpversion.cfg` must move together. They are currently out
  of sync (`pyproject` 3.6.0, `.bumpversion.cfg` 3.5.0) — a release PR that updates
  only one is a finding, and correcting the existing drift is welcome.

## Contracts with the backend
- `endpoints/` and `models/` mirror aurora-gateway's API. A response-shape change
  here should line up with an aurora-gateway change — flag drift in either direction.

## Credentials
- `oauth/` handles user credentials: no token logging, no token in a URL, and refresh
  must be concurrency-safe (two threads must not both refresh and invalidate each
  other).

## Tests & release
- Every public behaviour change needs a test that would fail without it; a bug fix
  needs a regression test.
- The version bump and CHANGELOG entry belong in the same PR as the change.

## Severity vocabulary
- This repo's gate is `major` (see `.argus/config/argus.yml`). Use the standard
  ladder — `blocker` / `major` / `minor` / `nit` — and remember only `blocker` and
  `major` withhold approval here.

## Notes
- There is no `CLAUDE.md` in this repo; don't reference one.
