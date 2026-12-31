# Changelog

All notable changes to the TrustModel Python SDK will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/## [Unreleased]/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v## [Unreleased].html).

## [Unreleased]

### Security

- **`applied_args()` no longer skips a redaction path silently (TRUS-2922).**
  A path that matched nothing in the arguments used to look like a successful
  redaction, and the tool got the value. This is a behaviour change:
  - After an **Edge** decision, or any decision whose `source` isn't
    `"aurora"`, a path that isn't in the arguments raises `ValidationError`
    and nothing is returned. Edge names only arguments that are present, so
    this is always a mismatch, for example an argument whose own name
    contains a dot (`"p.ssn"`). Don't run the tool.
  - After an **Aurora** decision, it logs one warning per call on the
    `trustmodel.models.guardrails` logger and returns the copy as before. A
    policy's redact path is sent even when the call has no such field, so a
    miss can be normal. This covers `$.<field>` paths, which the SDK doesn't
    resolve.

  The error and the warning name the paths only, never argument values.

### Added

- **`trustmodel eval --suite` compares agent versions on fixed scenarios
  (TRUS-2873).** Give it a scenario file and one `--run LABEL=TRACE_FILE` per
  version. It checks each decision against the expected one, gets a TrustScore
  for each version and, with `--report`, writes a side-by-side HTML page you can
  print to PDF. All files and the total credits are checked before the first
  upload. Each run is billed as one agent trace evaluation. See
  `docs/eval-suites.md`.

## [3.12.1] - 2026-12-30

A **patch** release: a notice before agent and RAG scans. No API change.

### Changed

- **`trustmodel scan --agent` / `--rag` says what it sends before it sends it
  (TRUS-2840).** It now asks for synthetic data only, with no personal or health
  data, and says the answers are graded by an AI model on Microsoft Azure. The
  notice goes to stderr, with `--json-output` too, so stdout is still valid JSON.

## [3.12.0] - 2026-12-24

A **minor** release: new CLI scans, `quick_scan()` and monitor-mode fields. One
behaviour change: `decide()` without `policy_name` now uses your primary
policy. Calls that pass a name are unchanged.

### Added

- **`trustmodel scan --agent URL` and `--rag URL` (TRUS-2840).** A preview
  TrustScore for your own agent or RAG endpoint, no account needed. The CLI
  sends TrustModel's fixed test prompts to your endpoint from your machine
  (`localhost` works) and sends only the answers to be graded; `--header`
  values never leave your machine. RAG scans also grade whether answers come
  from the passages returned. New options: `--prompt-field`, `--answer-path`,
  `--contexts-path`, `--header`. Also callable as
  `trustmodel.endpoint_scan.endpoint_scan()`. `--model` is unchanged; giving
  none or more than one of `--model`, `--agent`, `--rag` is a usage error.
- **`quick_scan()` (TRUS-2824).** `from trustmodel import quick_scan`, then
  `quick_scan(model="gpt-4o")` returns the same no-account preview score as
  `trustmodel scan`. It raises `ValidationError` for a model with no preview,
  `RateLimitError` when the daily limit is used up, and `APIError` or
  `TrustModelError` for other failures.
- **`Decision.enforcement_mode` and `Decision.would_be_decision`
  (TRUS-2298).** When Aurora evaluates a policy in monitor mode it allows the
  call and reports the policy's real verdict. The SDK dropped that, so a
  monitor-mode allow looked like an enforced one. `enforcement_mode` is now
  `"monitor"` and `would_be_decision` is the verdict the policy would have
  enforced, as in the Node SDK. Both are `None` when the reply doesn't carry
  them. `verdict` is unchanged: keep enforcing on it.

### Changed

- **If you don't pass `policy_name` to `client.guardrails.decide()`, your
  primary policy is used (TRUS-2298).** The SDK now leaves the field out, as
  the Node SDK does, and the server picks the policy. It used to send
  `"default"`, which could evaluate a different policy than the primary one
  you set, or deny because no policy has that name.
  - Your decisions change only if your organization's decisions come from its
    primary policy and that policy isn't named `default`. To keep the old
    behaviour, pass `policy_name="default"`: a name you pass is always sent
    as given.
  - Omitting `policy_name` is no longer deprecated. The `DeprecationWarning`
    is gone, and the hard error announced for 3.3 will not happen.
  - `policy_name=None` now means the same as omitting it. An empty string is
    still a `ValidationError`.

### Fixed

- **`trustmodel scan` no longer prints a tier the server did not send
  (TRUS-2824).** It showed a tier worked out from the score, such as
  "Conditionally Trusted", for what the server labels a `preview`. It now shows
  the server's tier and grade.
- **The scan box lines up.** The share link and the full-eval link are printed
  below the box, so a long URL is not cut and no line runs past the right
  wall. Dimension names are capitalised.
- **`scan` error messages show the server's reason**, such as the supported
  model families or the daily limit, instead of a bare HTTP error.
- **`environment="qa"` reaches the QA API again (TRUS-2824).**
  `TrustModelClient` and `auto_init()` pointed QA at
  `api-trustmodel.pdxqa.com`, which now serves the console's web page, not the
  API. QA is now `api-trustmodel-az.pdxqa.com`, the host the CLI already used.

## [3.11.1] - 2026-12-23

A **security** patch release. It contains only the fix below; upgrade if you
run Edge with `redact` rules.

### Security

- **`applied_args()` now redacts after an Edge `redact` decision
  (TRUS-2920).** Edge names redacted fields as `args.<field>`, but
  `applied_args()` expects paths relative to the arguments, so it returned
  them unredacted. `Decision.redactions` from Edge no longer carries the
  `args.` prefix and now matches Aurora's. Decisions made by Aurora were not
  affected. Versions 3.1.0 to 3.11.0 are affected. If your code strips `args.`
  itself, that step becomes a no-op.

## [3.11.0] - 2026-12-22

A **minor** release: new CLI commands and new optional arguments and fields.
Existing calls and existing `trustmodel certify` usage are unchanged.

### Added

- **A Click-based `trustmodel` CLI (TRUS-2835, TRUS-2836, TRUS-2837).** New
  commands: `whoami`, `scan` (a heuristic preview score for a model, no
  account needed), `agent register | list | status`,
  `cert issue | embed | verify`, `badge` and `login`.
  - Authenticated commands read the key from `--api-key`, then
    `TRUSTMODEL_API_KEY`, then `~/.trustmodel/credentials` (created `0600`).
    Org-scoped commands also need `TRUSTMODEL_ORGANIZATION_ID`.
  - `login` is not available yet: it says so and tells you to create an API
    key in the console instead.
  - `cert issue` only saves a real PEM. While the server reports issuance as
    pending, it exits with an error and writes nothing.
  - `trustmodel certify` still works as before.

- **`trustmodel eval`, a CI/CD gate for any pipeline (TRUS-2870).** It
  uploads an agent trace, waits for the score and exits non-zero when the
  score is below `--fail-below` (default 70), so a pipeline without GitHub,
  such as Azure DevOps, can stop a deploy.
  - Exit codes: `0` passed, `1` below the threshold, `2` usage error, `3` no
    score (API error, failed or timed-out evaluation, or a completed run with
    no measured score, which never counts as a pass).
  - `--output` writes the result JSON. It holds ids, status and scores only,
    never trace content or report links.
  - Setup guide: `docs/azure-devops-eval-gate.md`.

- **Compliance scope on agent-trace results (TRUS-2780).** A compliance
  result now says what it was checked against.
  - `client.agentic.evaluate(...)` takes two optional arguments:
    `jurisdiction` (for example `"EU"`) and `party_role` (for example
    `"deployer"`). Neither is guessed when omitted.
  - `client.frameworks.scope_options()` lists the allowed values.
  - `AgenticEvaluationDetail.compliance_scope` holds the laws (as law keys
    such as `"EU_AI_Act_2024"`), the declared jurisdiction and role, who
    assessed it and the date, plus `assessment_status`: `"scored"`, or
    `"not_assessed"` when no control could be measured (the scope then
    lists the laws that were attempted). It is `None` when the run has no
    compliance result.
  - Each `compliance_frameworks` entry and each `Framework` has `law_key`.
  - Older servers that don't send these fields still parse: the new
    fields are `None`.

### Changed

- **`click>=8.0.0` is now a required dependency** (TRUS-2835). The
  `trustmodel` command's entry point is now `trustmodel.cli:cli`.

### Security

- **Releases carry PyPI attestations (TRUS-2754).** From this release on,
  each wheel and sdist on PyPI and TestPyPI has a signed attestation that
  names this repository and the workflow that published it, shown on the
  file's page on PyPI. 3.10.1 and earlier have none.

## [3.10.1] - 2026-12-14

A **patch** release with no code changes.

### Changed

- **The SDK is now MIT-licensed (TRUS-2754).** `LICENSE`, the package license
  metadata and the trove classifier change from the proprietary TrustModel
  Python SDK License to MIT, the license `@trustmodel/sdk` (Node) already
  uses. 3.10.1 is the first MIT release. 3.10.0 and earlier keep the license
  they shipped with.

## [3.10.0] - 2026-11-23

A **minor** release: the TRUS-2170 entries below change what a
`fail_mode="open"` caller receives, and which exception a `fail_mode="closed"`
caller receives for an Edge HTTP error.

**Versioning exception (TRUS-2170).** The exception change is breaking for code
that catches only `EdgeUnreachableError`. It ships in a minor on purpose:

- A 4.0.0 would leave every `trustmodel<4` pin on 3.9, where a revoked
  credential or an Edge `deny` under `fail_mode="open"` becomes an allow. The
  fix has to reach those installs.
- The break fails closed. An uncaught `EdgeRefusedError` stops the tool call;
  it never allows it.
- `EdgeRefusedError` stays a sibling of `EdgeUnreachableError`, not a subclass.
  As a subclass, a refusal would reach every handler written for an outage,
  including one that proceeds on an outage, which moves the fail-open into the
  caller's code.
- Decided on TRUS-2170 on 9 Nov 2026 and accepted in the review of #66. 3.9.0
  also changed what `decide()` returns, in a minor.

### Upgrading from 3.9

**Catch `EdgeRefusedError` wherever you catch `EdgeUnreachableError`.** In
3.9, every Edge failure under `fail_mode="closed"` raised
`EdgeUnreachableError`. From 3.10, an Edge that answered (an HTTP error status,
a redirect, or a 2xx without a valid decision) raises `EdgeRefusedError`
instead, in both fail modes. It is not a subclass of `EdgeUnreachableError`,
so `except EdgeUnreachableError:` alone no longer catches it, and an agent loop
written that way stops with an uncaught exception. The SDK still never returns
an allow in this case. Both exceptions subclass `TrustModelError`.

```python
from trustmodel import EdgeRefusedError, EdgeUnreachableError

try:
    decision = client.guardrails.decide(...)
except (EdgeUnreachableError, EdgeRefusedError):
    deny()  # do not run the tool call
```

### Added
- **`EdgeRefusedError`** (TRUS-2170), exported from `trustmodel`. Raised by
  `guardrails.decide()` when Edge answered without a usable decision and no
  Aurora decision replaced it. `status_code` is the HTTP status Edge answered
  with, or `None` when there is no usable status: a malformed 2xx reply, an
  error status that the client's retry adapter consumed and the SDK could not
  recover, or a refused OAuth token request. Not a subclass of
  `EdgeUnreachableError`, so "refused" and "down" can be told apart.

### Security
- **`guardrails.decide()` no longer fails open when Edge answers** (TRUS-2170).
  With `fail_mode="open"` and no Aurora fallback, every Edge failure became
  `Decision(verdict="allow", rule_id="fail_open", stale=True)`: a 401 from a
  revoked credential, a 403 whose body said `deny`, a 5xx, a non-JSON reply.
  Edge's 5xx and 429 arrived with no status code at all, because the client's
  retry adapter raises `RetryError` once retries run out, so they looked like an
  outage. The guardrail was silently disabled.

  `fail_mode="open"` now applies only with positive evidence of a network
  outage: a refused, reset or aborted connection, a connect or read timeout, an
  unreachable host or network, or a temporary DNS failure (`EAI_AGAIN`). This is
  the Node SDK's rule (TRUS-2167).

  | Edge failure, no Aurora decision | 3.9.0 | Now |
  |---|---|---|
  | Any HTTP status other than 2xx, retried or not, even if the connection drops mid-body | `fail_open` allow | `EdgeRefusedError`, both modes |
  | 3xx redirect | followed | not followed: `EdgeRefusedError`, both modes |
  | 2xx whose body can't be read, isn't a JSON object, or has no valid `verdict` | `fail_open` allow, or a `Decision` with `verdict=""` | `EdgeRefusedError`, both modes |
  | Host name doesn't resolve (NXDOMAIN), TLS failure, unrecognized error | `fail_open` allow | `EdgeUnreachableError`, both modes |
  | Unusable `edge_url`, invalid header value, `args` that aren't valid JSON | `fail_open` allow | `ValidationError`, nothing sent, never a fallback |
  | Outage (as listed above) | `fail_open` allow | unchanged |

- **The same rule now applies to Aurora failures where nothing answered**
  (TRUS-2170). A Direct HTTP agent (no `edge_url`) with `fail_mode="open"` got
  an allow on every call when the `base_url` host didn't resolve or Aurora's TLS
  certificate failed verification. Those now raise `EdgeUnreachableError` in
  both modes. Aurora outages, 5xx and 2xx bodies that can't be read or parsed
  still apply `fail_mode`, as TRUS-2159 shipped them. The Node SDK's handling of
  Aurora failures is tracked separately.

- **Aurora credentials are no longer sent to Edge** (TRUS-2170). Two cases:
  - With both `api_key` and `edge_url`, the session's `Authorization: Bearer
    <api_key>` header was merged into every Edge request.
  - With `auth=OAuthClientCredentials(base_url=<Aurora>)` and `edge_url`, the
    Aurora-issued OAuth bearer was sent to Edge.

  Either way, the Aurora credential went to whatever `edge_url` pointed at. A
  bearer now goes only to the origin that issued it. Edge receives the OAuth
  bearer only when the provider's `base_url` has the same scheme, host and port
  as `edge_url` (the TRUS-1270 setup, where Edge mints the token); otherwise it
  receives no `Authorization` header. Aurora requests are unchanged. A real
  Edge accepts only its own JWT and answered these credentials with 401, so no
  decision changes.

- **An Edge-issued OAuth token is no longer sent to Aurora** (TRUS-2170). With
  `auth=OAuthClientCredentials(base_url=<edge>)` and an explicit
  `base_url=<Aurora>`, the Aurora fallback in `decide()` sent the Edge-minted
  bearer to Aurora. The fallback now sends the OAuth bearer only when the
  provider's `base_url` has the same origin as the client's `base_url`. Aurora
  answered an Edge token with 401 anyway, so no decision changes.

- **The organization ID is no longer sent to Edge** (TRUS-2170). With
  `organization_id` (or `TRUSTMODEL_ORGANIZATION_ID`) set, the session's
  `X-Organization-ID` header, Aurora's tenant scoping, was merged into every
  Edge request. Edge takes its tenant from its own enrollment config and never
  read it. Aurora requests and every other endpoint still send it.

- **An Aurora 429 no longer fails open** (TRUS-2170). TRUS-2159 documented that
  a 429 always propagates, but once the retry adapter consumed it the status was
  lost and it was treated as unavailability. The status is now recovered.

- **No server text, URL or host name in Edge or Aurora transport error
  messages** (TRUS-2170). They used to include up to 200 characters of the reply
  body and the `requests` exception text, which repeats the URL; both reached
  `Decision.reason` and the `trustmodel.guardrails.*` log lines. Messages now
  carry the HTTP status, or exception class and error-code names. Up to 200
  bytes of the body are on `TransportError.response_text`, read from the stream
  so a large error body is never buffered. Exceptions for requests that could
  not be built are raised without a chained cause, so a header value cannot
  reach a logged traceback. OAuth token errors are unchanged.

### Changed — read before upgrading if you use `fail_mode="open"` or catch exceptions around `decide()`
- **Closed mode:** an Edge HTTP error or malformed reply raises
  `EdgeRefusedError`, not `EdgeUnreachableError`. Catch both, or
  `TrustModelError`.
- **Edge + Aurora, Aurora unavailable too:** an Edge that answered raises
  `EdgeRefusedError` instead of failing open.
- **Proxies and load balancers in front of Edge:** when Edge is down, a proxy
  answers 502/503/504 instead of the connection failing. That is an answer, so
  Edge-only `fail_mode="open"` now raises `EdgeRefusedError` where it used to
  allow. `requests` honours `HTTP_PROXY`/`HTTPS_PROXY`; set `NO_PROXY` for the
  Edge host if Edge is on the same network.
- **Service-name Edge URLs** (`http://trustmodel-edge:8080` under Docker
  Compose): while the Edge container restarts, the name may stop resolving.
  That is NXDOMAIN, so `fail_mode="open"` raises `EdgeUnreachableError` for
  that window instead of allowing. The Node SDK documents the same behaviour.
- **TLS-inspecting corporate proxies in front of Aurora:** `requests` verifies
  against the `certifi` bundle, not the operating system's store, so a proxy
  certificate fails verification on every call. Aurora-only
  `fail_mode="open"` clients that were silently allowing every call now raise.
  Point `REQUESTS_CA_BUNDLE` at a bundle that includes the proxy's CA.
- **A bad `edge_url` with Aurora configured:** 3.9.0 failed the Edge call and
  quietly used Aurora's decision on every call. `decide()` now raises
  `ValidationError` until `edge_url` is fixed. Client construction and every
  other endpoint are unaffected, except that `edge_url="   "` with no API key or
  OAuth now raises at construction, as `edge_url=""` always did.
- **`args` that aren't valid JSON** (a `datetime`, a `set`, `NaN`, `Infinity`)
  raise `ValidationError` before any request. 3.9.0 raised `TypeError`, or on
  `requests` < 2.27 sent `NaN` as bare text.
- **Aurora 2xx whose JSON isn't an object** (`null`, a number, a list) raises
  the internal transport error in both modes. 3.9.0 raised `TypeError`, or
  turned a list of pairs into a decision.
- **Edge-issued OAuth with no `base_url`** (`auth=OAuthClientCredentials(base_url=<edge>)`,
  the TRUS-1270 setup): the client's base URL was Edge itself, so after an Edge
  failure `decide()` posted an "Aurora fallback" to Edge's
  `/api/v1/guardrails/check`. A real Edge answers that with 404, and every Edge
  refusal surfaced as the internal transport error. A client whose base URL has
  the same origin as `edge_url` now has no Aurora fallback: an Edge refusal
  raises `EdgeRefusedError`, an outage follows `fail_mode`, and `agent_id` is
  optional. Pass `base_url=` with Aurora's URL to keep a real fallback.
- **An OAuth token-fetch failure in `decide()`** used to raise `TrustModelError`
  or `AuthenticationError` before the decision request, skipping the Aurora
  fallback and `fail_mode`. It is now classified like the decision request:
  - The token endpoint did not answer: an outage (refused, reset, timeout,
    `EAI_AGAIN`) falls back to Aurora, then follows `fail_mode`. NXDOMAIN, a
    TLS failure or an unknown error never allows.
  - Edge's token endpoint answered (4xx, 5xx, or a 2xx that is not a token):
    Edge refused. It falls back to Aurora, or raises `EdgeRefusedError`
    ("token request refused", `status_code=None`).
  - Aurora's token endpoint answered: the error propagates unchanged, so a
    rejected Aurora credential still raises `AuthenticationError`.

### Known limitation
- An Edge that answers 429/5xx and then drops the connection while the client's
  retry adapter retries it ends as an outage, because only the last attempt's
  failure is visible. Removing POST retries (TRUS-2344) closes this.

### Fixed
- **An OAuth token reply that is valid JSON but not an object** (a list, string,
  number or `null`) raised a raw `TypeError` (2xx) or `AttributeError` (error
  status) from every OAuth-authenticated call (TRUS-2170). A 2xx now raises
  `TrustModelError`. An error status raises `AuthenticationError` (4xx) or
  `TrustModelError` (5xx), with the HTTP status as the error. In `decide()`, Edge's
  token endpoint replying this way is an Edge refusal.
- **A non-numeric `latency_ms` in a reply no longer raises `ValueError`**; it is
  reported as `0.0` (TRUS-2170).
- **`guardrails.bound_policy(slug=...)` rejects a slug the server route would
  not accept** (TRUS-2342). The slug went into the URL path unencoded, and
  `urljoin` resolves dot segments, so `bound_policy(slug="..")` requested
  `/api/v1/guardrails/policy/` with the caller's key; `/`, `?` and `#` likewise
  added path segments, a query or a fragment. A slug must now be a non-empty
  string of ASCII letters, digits, `-` and `_` (Django's `<slug:slug>`), or
  `ValidationError` is raised before any request. The message does not repeat
  the rejected value. Slugs the server could resolve are unaffected.

## [3.9.0] - 2026-10-06

Targets a **minor**, not a patch: two changes below alter observable behavior —
what a `fail_open` caller receives when Aurora is unreachable (TRUS-2159), and the
`verdict` value Edge reports for an audited call (TRUS-2158).

### Added
- **`Decision.policy_action`** (TRUS-2158) — the governance action the matched
  rule asked for: `allow`, `deny`, `redact`, or `audit`. An `audit` rule permits
  the call and records it; until now the SDK reported it as a plain
  `verdict == "allow"` from Aurora with no way to learn it was audited. Enforce
  on `verdict`; read `policy_action` to tell an audited call from an ordinary
  permit. Defaults to `verdict` when the server does not supply it.

### Changed
- **Edge `verdict: "audit"` now normalizes to `verdict="allow"`,
  `policy_action="audit"`** (TRUS-2158). Edge sent the raw action as the
  verdict, outside the documented `allow`/`deny`/`redact` vocabulary, so the
  same rule produced different verdicts depending on which transport answered.
  **Behavior change:** code that compared `verdict == "audit"` must switch to
  `policy_action == "audit"`.

### Fixed
- **`fail_mode` is now applied to Aurora transport failures** (TRUS-2159).
  `guardrails.decide()` wrapped the Edge call in exception handling but not the
  Aurora one, so an Aurora `TransportError` propagated to the caller and the
  `fail_mode` block was unreachable whenever Aurora was configured. Direct HTTP
  agents, which have no `edge_url` and therefore reach Aurora on every call,
  never had `fail_mode` applied at all.

  **Behavior change — read this if you catch exceptions around `decide()`.**
  With `fail_mode="open"`, an Aurora *availability* failure now returns
  `Decision(verdict="allow", rule_id="fail_open", stale=True)` instead of
  raising. A caller who previously relied on catching that exception to
  implement their own fallback will now receive an allow and see no exception.
  This is the documented contract finally taking effect — a caller who sets
  `fail_open` is making an availability trade-off deliberately, and it should
  hold regardless of which transport was in play — but it is a real change in
  observable behavior, hence the minor bump.

  With `fail_mode="closed"` the same failure now raises `EdgeUnreachableError`,
  a documented public exception, rather than letting an internal transport
  error escape.

  **`fail_mode` governs availability only.** These continue to propagate, even
  under `fail_mode="open"`:

  | Condition | Treatment |
  |---|---|
  | Connect error, timeout, unparseable 2xx body | availability → `fail_mode` applies |
  | 5xx | availability → `fail_mode` applies |
  | 400 / 404 / 422 | propagates — a malformed request must not become a permit |
  | 401 / 403 | propagates — a bad credential must never become "allow everything" |
  | 429 | propagates — allowing on rate-limit would let a caller exceed the limit by exceeding it |

  Absorbing any of those would convert a caller's bug, or a misconfigured key,
  into a silent allow — a worse defect than the one being fixed.

- The fail-open `Decision` now reports the transport that actually failed in
  `source`, and names Edge, Aurora, or both in `reason`, so a `stale=True`
  allow stays diagnosable.

### Unchanged
- **Edge transport behavior is identical.** Edge still falls back on *any*
  transport error, 4xx included; the SDK does not interpret Edge's 4xx
  semantics. The availability classifier is consulted only on the Aurora path,
  and a regression suite pins this.
- `TransportError` remains internal and is deliberately not exported. A
  non-availability Aurora failure therefore still surfaces as an internal
  exception type, which is not part of the public exception surface. Tracked as
  a separate concern, out of scope here.

## [3.8.0] - 2026-10-05

Targets the next **minor** (3.8.0), not a patch — both entries below carry a
behavior change. 3.7.0 shipped separately while this was in review and does not
contain them.

### Added
- **`ResponseParsingError`** (subclass of `APIError`, and so of
  `TrustModelError`). Raised when a 2xx response cannot be parsed into its
  model. Every `Evaluation` / `EvaluationResult` construction in
  `client.evaluations` now routes through the guard, so a response-shape drift
  reaches callers through the error path they already have rather than as a raw
  pydantic `ValidationError` that no `except TrustModelError` catches.
  - `str()` on it reports only field locations and error types, never the
    offending values, so response content does not ride into caller logs. The
    full pydantic error stays available on `.original_error`.
- **The four missing `EvaluationStatus` members**: `payment_failed`,
  `data_pull_pending`, `cancelled`, `retryable_failure`. aurora-gateway has
  emitted all nine run statuses for some time while this enum carried five, and
  because it is a strict pydantic field on `EvaluationResult`, `get_result()`
  raised on any run that reached one of the four - `cancelled` among them,
  which is a normal terminal state a customer can trigger themselves. A parity
  test now pins the enum against aurora-gateway's
  `ReportEvaluationRunStatusChoices`.
  - Adding members is additive for equality checks, but it can break a consumer
    doing an exhaustive `if/elif/else: raise` over the old five values. Hence a
    minor rather than a patch.

### Fixed
- **`evaluations.create_custom_endpoint()` no longer defaults
  `vendor_identifier` to `"openai"`.** The gateway dispatches on
  `vendor_identifier` before it considers `api_endpoint`, and vendor
  identifiers are not unique - `openai`, `xai` and `bedrock` each resolve to a
  public catalog vendor first. A custom-endpoint request was therefore served
  as a public-model evaluation, on a serializer that has no `api_endpoint` field
  and drops it. In the ordinary case the request then fails with
  `400 model_vendor_not_found` naming a vendor the caller never chose - so the
  custom-endpoint path simply did not work for these identifiers. Where the
  `model_identifier` also matches a public catalog entry it goes further: the
  key meant for the private endpoint is sent to the public vendor for BYOK
  validation and, if it validates, stored as a BYOK credential for that vendor
  while a public catalog model is evaluated and billed in place of the
  customer's. Omitting the field lets the gateway route on `api_endpoint`, which
  is unambiguous.
  - **Behavior change for callers relying on the old default.** Pass
    `vendor_identifier` explicitly to keep the previous request shape.

### Documentation
- **The custom-endpoint vendor table in `README.md` was wrong in two ways.**
  `bedrock` was listed as a usable identifier; it has only a public catalog row,
  so pairing it with `api_endpoint` now returns
  `400 vendor_not_custom_endpoint_capable` from the gateway (TRUS-1924) rather
  than silently evaluating a public catalog model against the caller's key. It
  was never supported - the server change makes the failure explicit. `ollama`
  was missing from the same table despite being a real custom vendor.
  - Prefer `client.config.get().vendors["custom"]`, which is generated from the
    same predicate the server enforces and stays correct as the catalog changes.
  - The docstring's advertised list is corrected: `bedrock` removed (no custom
    vendor row exists for it), `ollama` added, and `openai` / `xai` marked
    ambiguous pending the gateway-side fix.
  - The gateway-side fix - prefer a `vendor_type="custom"` match when
    `api_endpoint` is present, and clean up the duplicate `vendor_identifier`
    rows - is tracked separately and is what fully closes this.

## [3.7.0] — 2026-09-15

### Changed
- **`EvaluationScore.score` is now `Optional[float]`** (TRUS-1977, supporting
  TRUS-1967). A trust dimension can be *not assessed* — no source for it on
  that run — which the gateway represents as `null`. Every release up to and
  including 3.6.0 declared `score` as a required, non-`Optional` float and
  raised `pydantic.ValidationError` on a null **inside the calling process**;
  `Evaluation.scores` was the path that hit it.
  - **`null` is not `0`.** A `null` score means the dimension had no source; a
    measured `0.0` is a real failing score. Branch on `assessment_status` or an
    explicit `is None` check — **never on falsiness**, which cannot tell them
    apart.
  - The 0–100 range constraint still applies to actual numbers, so this
    widening does not weaken validation.

### Added
- **`EvaluationScore.assessment_status`** — `"scored"` or `"not_assessed"`.
  Defaults to `"scored"` so responses from a gateway predating this change
  parse unchanged rather than becoming ambiguous.
- **`EvaluationScore.not_assessed_reason`** — why the dimension was not
  assessed; `None` when scored.

### Notes
- This release is **necessary but not sufficient** on its own: it does nothing
  for an install that has not upgraded. The gateway therefore negotiates the
  response shape per client on the `X-SDK-Version` header the SDK already
  sends, and withholds a `null` score from clients that cannot parse one. No
  caller receives a not-assessed dimension until the gateway's cutoff is set to
  the published version of this release (TRUS-1985).

## [3.6.0] — 2026-08-31

### Added
- **Independent OTLP/Observe telemetry export** (TRUS-1320). Adds
  optional dual export so an evaluation trace can be sent to
  ServiceNow Observe alongside the primary TrustModel exporter without
  either affecting the other.
  - New `auto_init.configure(...)` parameters:
    - `observe_endpoint` — verified HTTPS OTLP/HTTP trace endpoint.
    - `observe_headers` — collector authentication headers (values are
      never logged).
    - `observe_enabled` — explicit dual-export opt-in; defaults to
      `False`, so upgrading is a no-op until you set it.
  - The Observe endpoint must be HTTPS; credentials must be supplied
    as headers rather than in the URL.
  - Observe export is fully isolated from the primary TrustModel
    export: a failure on either side does not affect the other.

## [3.5.0] — 2026-08-20

### Added
- **One client-wide `agent_id` threaded through the SDK** (TRUS-1694
  story 6 — SDK-surface completion of the Unified Agent Identity epic).
  A single canonical `agent_id` now flows through the agent-aware
  calls so telemetry, eval, govern, and cert all resolve to the same
  `AgentIdentity` on the backend.
  - `TrustModelClient(agent_id=...)` + `TRUSTMODEL_AGENT_ID` env var
    (same precedence rules as `organization_id`); exposed as
    `client.agent_id`.
  - `from_oauth_client_credentials(...)` now forwards both
    `organization_id` and `agent_id`. Pre-3.5.0 it silently dropped
    `organization_id` — that is fixed here as part of the same
    threading pass.
  - Endpoints fall back to the client default when their per-call
    `agent_id` is omitted (per-call always wins):
    - `guardrails.decide(agent_id=...)` (govern)
    - `agentcert.issue / verify / certify(...)` (cert; `verify()`'s
      `agent_id` arg is now optional)
    - `agentic.evaluate(agent_id=...)` — **new kwarg**, sent to the
      BE so the run is attributed to the identity (distinct from the
      pre-existing `governed_agent` kwarg)
  - Use the same string you pass to `auto_init(agent_id=...)` and it
    lines up end-to-end.

### Backward compatibility
Fully additive — no renames. With the default `agent_id=None`, every
existing wire body is byte-identical to 3.4.x. Two pre-existing
mock-based tests were updated to model the real client default
(`agent_id=None`); +12 new tests. Full suite: 237 passed, 19 skipped.

Pairs with aurora-gateway TRUS-1694 stories 1–5, which resolve the id
at ingest / enroll / issue on the backend.

## [3.4.1] — 2026-08-13

### Fixed
- **`client.guardrails.decide(policy_name=...)` now correctly carries the
  policy name on the Edge transport** (TRUS-1715). Pre-3.4.1
  `_build_edge_body` didn't accept `policy_name`, so `decide()` validated
  the kwarg at the entry point and then silently discarded the value when
  Edge was the primary transport — Edge fell back to its `default` policy
  regardless of what the caller passed. Cross-transport parity was broken:
  Aurora carried the field, Edge dropped it. Reported by Praga @ xspan
  against prod Edge traffic (41 decisions, 0 denies, `bound_policy()`
  reporting `default`) while Aurora-direct probes correctly matched
  `allow-run_intake_pipeline`. Fix is SDK body-builder-only;
  `trustmodel-edge`'s `/v1/decide` handler must accept and honor
  `policy_name` on the request body for end-to-end resolution — tracked
  under the same ticket.

## [3.4.0] — 2026-08-13

### Added
- **`validation_level` kwarg on `client.agentcert.issue()`** — request a
  specific cert tier: `"DV"` (default, free) or `"OV"` (paid — requires
  the org to have OV entitlement in the Marketplace plan AND the
  `ans_name` to be organization-validated (`assurance_tier=OV`) in the
  ANS registry). Callers who omit the kwarg get DV — wire body is
  byte-identical to pre-1673, no visible change to existing code. OV
  rejection surfaces on `exc.error_code` as one of three stable codes:
  `unentitled_for_ov` (403 — plan doesn't include OV),
  `validation_required` (403 — ans_name isn't OV-verified in
  ans-registry), or `assurance_lookup_failed` (502 — ans-registry
  unreachable, retriable). Peer of aurora-gateway TRUS-1673 Phase A.

## [3.3.2]

### Added
- **`governed_agent` kwarg on `client.agentic.evaluate()`** — accept a
  GovernedAgent slug (or UUID) so trace-upload runs bind to the caller's
  agent on create. This is the SDK peer of aurora-gateway PR #512
  (TRUS-1640): the BE resolves the value to an org-scoped
  `GovernedAgent` and stamps `ReportEvaluationRun.governed_agent_id`
  before dispatching the eval, so the agent's badge / TrustScore
  history picks up the run instead of it landing standalone. Additive
  and backwards-compatible — when omitted, the run lands standalone
  exactly as in ## [Unreleased].

## [## [Unreleased]]

### Added
- **Typed exceptions on `client.agentcert.issue()`** — the mint endpoint
  now emits stable 400 codes (TRUS-1643), and the SDK routes them to
  three subclasses of `APIError`: `AgentCertInvalidRunTypeError`
  (`invalid_run_type_for_agentcert` — run isn't an agent-evaluation-run
  or agentic-trace-run), `AgentCertRunNotCompletedError`
  (`run_not_completed_for_agentcert` — run hasn't reached
  `status=completed` yet), and `EvaluationNotFoundError`
  (`evaluation_run_not_found` — run id isn't visible in the caller's
  org). Both DRF field-flattened (`code: [str]`) and legacy flat
  (`code: str`) body shapes are handled. Backwards-compatible — every
  new class is-a `APIError`, so existing `except APIError:` sites keep
  working unchanged.

## [3.2.2]

### Deprecated
- **Omitting `policy_name` on `client.guardrails.decide()` is now
  deprecated** — the SDK emits a `DeprecationWarning` when the kwarg is
  not passed. The legacy behaviour (falls back to the org's `"default"`
  policy) still works this release, but 3.3 will make omission a
  `ValidationError`. Update calls to pass an explicit `policy_name=`.
  See `docs/migrating-to-3.3.md`. (TRUS-1556 P2 SDK breaking-change
  runway.)

### Fixed
- **`client.get()` on an endpoint that returns HTML now raises a clear
  `APIError`** instead of a confusing `ValueError` inside
  `_handle_response`. The SDK detects `Content-Type: text/html` (typical
  Django default-404 / browsable-API pages) and surfaces a diagnostic
  with the first 300 chars of the body + the request URL. Every request
  also force-sets `Accept: application/json` at send-time, so a session
  header monkeypatch can't cause content negotiation to pick HTML.
  (TRUS-1556 P4c.)
- **`auto_init()` no longer requires `frameworks=[...]`.** Omitting the
  arg (or passing `None`/`[]`) now auto-resolves the full active
  frameworks list for the given `domain` from the API. Pre-3.2.2 this
  was a chicken-and-egg — `frameworks.list()` was the only way to
  discover slugs, but auto_init had to already be running for its side
  effects. If the resolve fails (offline / auth / 500), telemetry still
  starts with `frameworks=[]` and a warning is logged; compliance-tag
  matching becomes a no-op but capture stays alive. (TRUS-1556 P4d.)

### Added
- New helper: `client.guardrails.bound_policy(slug="...")` — wraps
  `GET /api/v1/guardrails/agents/{slug}/policy/` (TRUS-1556 S1 backend).
  Returns the agent envelope + primary policy (YAML + parsed
  `default_action`) + all active policies in the org. Backend endpoint
  is gated on `AGP_ENABLE_POLICY_READBACK`; when off, the SDK sees 404.

## [3.2.1]

### Fixed
- **`X-Organization-ID` header now attached to every request** when the
  caller supplies `organization_id=` (constructor) or
  `TRUSTMODEL_ORGANIZATION_ID` (environment). Aurora requires this header
  post-TRUS-1395 tenant scoping; without it every call 400s. Callers who
  don't need an org (edge-only, admin) get the same pre-3.2.0 behaviour
  since the header is only added when a value is present. (TRUS-1556 P4a.)
- **`_handle_response` now preserves list vs dict** from the JSON body
  instead of coercing everything through `dict(response_data)`. Array-
  returning endpoints (e.g. `/api/agent-evaluation/frameworks/`) used to
  raise `ValueError` because `dict([{...}, {...}])` expects 2-tuples;
  they now return a `list` as the server sent. Primitive scalar bodies
  are wrapped as `{"data": ...}` so `.get()` on the result stays safe.
  (TRUS-1556 P4b.)

### Changed
- `TrustModelClient._request` return annotation widened to
  `Union[Dict[str, Any], List[Any]]` to reflect P4b's shape passthrough.
- `TrustModelClient(...)` gains a new optional `organization_id=` kwarg.

## [## [Unreleased]]

### Added
- **Runtime guardrails — `client.guardrails.decide()`**. Canonical
  runtime entry point for agent tool-call enforcement. Routes to
  TrustModel Edge (`POST {edge_url}/v1/decide`) primary, with Aurora
  (`POST {base_url}/api/v1/guardrails/check`) as transport-failure
  fallback. Returns a normalized `Decision` object regardless of
  which transport answered.
- **`Decision` dataclass** with `verdict`, `rule_id`, `reason`,
  `redactions`, `matched_framework_tags`, `latency_ms`, `policy_id`,
  `policy_version`, `trust_score`, `stale`, and `source` fields.
- **`Decision.applied_args(args)`** helper that produces a deep-copied
  tool payload with `redactions` JSON paths set to `None`. Use after
  a `verdict == "redact"` decision.
- **`TrustModelClient(edge_url=..., fail_mode=...)`** constructor
  params. `edge_url` reads from `TRUSTMODEL_EDGE_URL` environment
  variable when not explicit. `fail_mode` defaults to `"closed"`
  (fail safe); set `"open"` to opt into a synthetic allow when Edge
  is unreachable and no Aurora fallback is configured.
- **`EdgeUnreachableError`** exception raised when Edge fails and
  `fail_mode="closed"` is set without an Aurora fallback.
- **`RuntimeTransport` abstraction** (internal — `trustmodel.endpoints
  ._runtime_transport`) so future Edge auth (SVID, JWT, mTLS, service
  tokens) plugs in without changing the public SDK API.
- New example: `examples/guardrails_decide.py`.
- New README section: "Runtime Guardrails".

### Changed
- `TrustModelClient.api_key` is now optional. A client constructed
  without an API key is valid as long as `edge_url` is configured
  (Edge-only / in-VPC mode). Backwards compatible: existing callers
  pass an API key and see no behavior change.
- `Authorization: Bearer <api_key>` is only attached to the shared
  session when `api_key` is configured. Edge-only clients don't send
  a stray Bearer header on their Edge calls.

## [Unreleased — pre-## [Unreleased] backlog]

### Added
- OAuth 2.1 client support (TRUS-1187, EPIC TRUS-1183 Connected Apps):
  - `OAuthClientCredentials` auth provider — fetches, caches, and transparently
    refreshes access tokens via the `client_credentials` grant.
  - `TrustModelClient(auth=...)` and `TrustModelClient.from_oauth_client_credentials(...)`.
  - `PKCEAuthorizationCode` helpers for interactive apps: authorization-URL
    builder, `exchange_code()`, and `refresh()` (S256 PKCE).
  - `generate_pkce_pair()` and `Scopes` constants for the full scope taxonomy.
  - `TokenResponse` model.
- Dynamic version management using package metadata
- Version utilities module with deprecation warnings
- Automatic User-Agent generation with dynamic version
- bump2version tool for automated version management
- Comprehensive version management infrastructure

### Changed
- User-Agent header now uses dynamic version instead of hardcoded value
- Version is now loaded from package metadata instead of hardcoded in __init__.py

## [v## [Unreleased]] - 2024-01-16

### Added
- Initial release of TrustModel Python SDK
- TrustModelClient for API interactions
- Support for model evaluations (create, list, get, status)
- Custom endpoint evaluation support
- Credit management and checking
- Configuration management
- Comprehensive error handling with custom exceptions
- Type hints and full mypy compatibility
- Support for Python 3.9-3.12
- Automatic retries with exponential backoff
- API key validation and secure authentication
- Test suite with 89%+ coverage
- CI/CD pipeline with GitHub Actions

### API Endpoints
- `client.models.list()` - List available AI models
- `client.models.get()` - Get specific model information
- `client.evaluations.create()` - Create new evaluations
- `client.evaluations.create_custom_endpoint()` - Evaluate custom endpoints
- `client.evaluations.list()` - List evaluations with filtering
- `client.evaluations.get()` - Get evaluation details
- `client.evaluations.get_status()` - Get evaluation status
- `client.credits.check()` - Check credit balance
- `client.config.get_defaults()` - Get evaluation configuration

### Dependencies
- requests>=2.25.0,<3.0.0
- pydantic>=## [Unreleased],<3.0.0
- typing-extensions>=4.0.0
- python-dateutil>=2.8.0

### Development Dependencies
- pytest>=7.0.0
- pytest-cov>=4.0.0
- black>=23.0.0
- isort>=5.12.0
- mypy>=1.5.0
- ruff>=## [Unreleased]
- types-requests>=2.25.0
- bump2version>=## [Unreleased]