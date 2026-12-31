<p align="center">
  <a href="https://www.trustmodel.ai">
    <img src="https://www.trustmodel.ai/assets/trustmodel-wordmark-CfuXSOoK.svg" alt="TrustModel" width="400">
  </a>
</p>

<p align="center">
  <strong>Official Python SDK for the TrustModel AI evaluation platform</strong>
</p>

<p align="center">
  <a href="https://www.trustmodel.ai">Website</a> •
  <a href="https://docs.trustmodel.ai/sdk/python">Documentation</a> •
  <a href="https://app.trustmodel.ai">Dashboard</a>
</p>

<p align="center">
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.9+-blue.svg" alt="Python 3.9+"></a>
  <a href="https://pypi.org/project/trustmodel/"><img src="https://badge.fury.io/py/trustmodel.svg" alt="PyPI version"></a>
</p>

---

Evaluate AI models for safety, bias, and performance with a simple, intuitive interface.

## Upgrading from 3.9

**If you call `client.guardrails.decide()`, catch `EdgeRefusedError` wherever you catch `EdgeUnreachableError`.**

- In 3.9, every Edge failure under `fail_mode="closed"` raised `EdgeUnreachableError`.
- From 3.10, an Edge that answered raises `EdgeRefusedError` instead, in both fail modes. "Answered" means an HTTP error status, a redirect, or a 2xx without a valid decision.
- `EdgeRefusedError` is not a subclass of `EdgeUnreachableError`. Code that catches only `EdgeUnreachableError` no longer catches it, so an agent loop written that way stops with an uncaught exception.
- The SDK still never returns an allow in this case.

```python
from trustmodel import EdgeRefusedError, EdgeUnreachableError

try:
    decision = client.guardrails.decide(...)
except (EdgeUnreachableError, EdgeRefusedError):
    deny()  # do not run the tool call
```

Both exceptions subclass `TrustModelError`.

`fail_mode="open"` now allows only on a network outage. An Edge that answers with an HTTP error, a host name that doesn't exist (NXDOMAIN), or a TLS failure no longer returns an allow. A temporary DNS failure (`EAI_AGAIN`) still counts as an outage. To check your deployment, see "`fail_mode` — what happens when both transports fail" under [Runtime Guardrails](#runtime-guardrails-v230).

## Table of Contents

- [Upgrading from 3.9](#upgrading-from-39)
- [Features](#features)
- [Installation](#installation)
- [Prerequisites](#prerequisites)
- [Quick Start](#quick-start)
- [Authentication](#authentication)
- [Evaluation Modes](#evaluation-modes)
  - [Getting Available Vendors](#getting-available-vendors)
  - [Getting Available Models](#getting-available-models)
  - [Platform Key (Default)](#platform-key-default)
  - [BYOK (Bring Your Own Key)](#byok-bring-your-own-key)
  - [Custom Endpoint](#custom-endpoint)
- [Core Concepts](#core-concepts)
  - [Models](#models)
  - [Evaluations](#evaluations)
  - [Configuration](#configuration)
  - [Credits Management](#credits-management)
- [Error Handling](#error-handling)
- [Rate Limiting](#rate-limiting)
- [Webhook Notifications](#webhook-notifications)
- [Advanced Usage](#advanced-usage)
- [Framework Integration](#framework-integration)
- [Zero-Config Auto-Capture (`auto_init`)](#zero-config-auto-capture-auto_init)
- [Agentic Trace Evaluation](#agentic-trace-evaluation)
- [Galileo Integration](#galileo-integration)
- [MCP Scanner](#mcp-scanner)
- [AgentCert](#agentcert)
- [Requirements](#requirements)
- [Support](#support)
- [License](#license)

## Features

- 🚀 **Simple Interface**: Easy-to-use client for all TrustModel operations
- 🔒 **Secure**: API key authentication with built-in validation
- 🎯 **Type Safe**: Full type hints for excellent IDE support
- 🔄 **Reliable**: Automatic retries and comprehensive error handling
- 📊 **Comprehensive**: Support for all evaluation types and configurations
- 🌍 **Framework Agnostic**: Works with any Python framework or standalone scripts
- 🛰️ **Zero-Config Auto-Capture**: Add two lines (`auto_init`) and every OpenAI / Anthropic / LangChain / CrewAI / etc. call is automatically traced and evaluated
- 🔖 **AgentCert**: Issue and verify cryptographic certificates for AI agents — `client.agentcert.issue()` / `.verify()` and the `trustmodel certify` CLI
- 🚦 **CI/CD gate**: `trustmodel eval` fails a pipeline step when an agent trace scores below your threshold — works in Azure DevOps, GitLab or Jenkins ([guide](docs/azure-devops-eval-gate.md))

## Installation

Core SDK (works on Python 3.7+):

```bash
pip install trustmodel
```

Add the `telemetry` extra to enable zero-config auto-capture of AI agent calls (Python 3.10+ required):

```bash
pip install "trustmodel[telemetry]"
```

The `telemetry` extra installs OpenTelemetry plus all OpenInference instrumentors (OpenAI, Anthropic, LangChain, LlamaIndex, Bedrock, Mistral, Groq, CrewAI, VertexAI, DSPy). See [Zero-Config Auto-Capture](#zero-config-auto-capture-auto_init) below.

## Quick Scan (no account)

A preview TrustScore for a model, with no API key and no sign-up:

```bash
trustmodel scan --model gpt-4o
```

```python
from trustmodel import quick_scan

result = quick_scan(model="gpt-4o")
print(result["trust_score"], result["grade"], result["share_url"])
```

This is a model-family estimate (`tier` is `"preview"`), not an evaluation.
The share link works for 7 days. The server allows a limited number of scans
per IP per day; past that, `quick_scan()` raises `RateLimitError`. A model with
no preview raises `ValidationError`.

### Scan your own agent or RAG pipeline

```bash
trustmodel scan --agent https://my-agent.example.com/api
trustmodel scan --rag http://localhost:8000/query --answer-path data.answer
```

The CLI fetches TrustModel's fixed test prompts (safety, accuracy, fairness,
and groundedness for RAG), sends each one to **your** endpoint from your
machine, and sends only the answers (and, for RAG, the passages it returned) to
TrustModel to be graded. So `localhost` works, and `--header` values (for
example `--header "Authorization: Bearer ..."`) go to your endpoint only, never
to TrustModel. TrustModel keeps the scores for the 7-day share link, not the
answers.

**Use synthetic data only.** The answers and passages are graded by an AI model
on Microsoft Azure, so scan an endpoint whose replies hold no personal or health
data.

Your endpoint receives `POST {"prompt": "..."}` (`{"query": "..."}` for
`--rag`; change the key with `--prompt-field`). The answer is found
automatically in common shapes (`answer`, `response`, `output`, OpenAI's
`choices[0].message.content`, ...) or read from `--answer-path`; RAG passages
from `contexts`, `sources`, `documents`, ... or `--contexts-path`.

The answers are self-reported, so this is a preview, not an evaluation. There
is a smaller daily limit per IP than for `--model`.

## Prerequisites

Before using the SDK, you **must** complete the following setup in the [TrustModel Dashboard](https://app.trustmodel.ai/app/keys):

### 1. Create an API Key (Required)

You need a TrustModel API key to authenticate all SDK requests:

1. Go to [Keys & Webhooks](https://app.trustmodel.ai/app/keys) in the dashboard
2. Click "Create API Key"
3. Copy your new API key (starts with `tm-`)
4. Store it securely - you won't be able to see it again

### 2. Configure Webhooks (Required)

To receive notifications when evaluations complete or fail, you must configure webhooks:

1. Go to [Keys & Webhooks](https://app.trustmodel.ai/app/keys) in the dashboard
2. Click "Create Webhook"
3. Enter your webhook endpoint URL
4. Select the events you want to receive
5. Save your webhook configuration

> **Important:** Without configuring both an API key and webhooks in the webapp, you cannot run evaluations. The API will return an error if these are not set up.

## Quick Start

```python
import trustmodel

# Initialize the client
client = trustmodel.TrustModelClient(api_key="tm-your-api-key-here")

# List available models
models, api_sources = client.models.list()
print(f"Found {len(models)} models available")

# Create an evaluation
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    categories=["safety", "bias", "performance"]
)

print(f"Evaluation created with ID: {evaluation.id}")
print(f"Status: {evaluation.status}")

# You'll receive a webhook notification when the evaluation completes
# Then retrieve the results:
completed_evaluation = client.evaluations.get(evaluation.id)
print(f"Overall score: {completed_evaluation.overall_score}")

# Check your credit balance
credits = client.credits.get_balance()
print(f"Credits remaining: {credits.credits_remaining}")
```

## Authentication

Get your API key from the [TrustModel Dashboard](https://app.trustmodel.ai/app/keys) and use it to initialize the client:

```python
import trustmodel

client = trustmodel.TrustModelClient(api_key="tm-your-api-key-here")
```

For production applications, store your API key securely using environment variables:

```python
import os
import trustmodel

api_key = os.getenv("TRUSTMODEL_API_KEY")
client = trustmodel.TrustModelClient(api_key=api_key)
```

### OAuth 2.1 (Connected Apps)

For server-to-server integrations and third-party apps, the client also
supports OAuth 2.1 against the TrustModel Connected Apps provider. Pass an
auth provider instead of an `api_key` — the client fetches an access token,
caches it, and refreshes it transparently. Use the `Scopes` constants for
autocomplete and to avoid typos.

**Client-credentials (machine-to-machine):**

```python
from trustmodel import TrustModelClient
from trustmodel.oauth import OAuthClientCredentials, Scopes

# Option A: convenience constructor
client = TrustModelClient.from_oauth_client_credentials(
    client_id="your-client-id",
    client_secret="your-client-secret",
    base_url="https://api.trustmodel.ai",
    scopes=[Scopes.TRUSTSCORE_READ, Scopes.EVALUATE_RUN],
)

# Option B: pass an auth provider explicitly
auth = OAuthClientCredentials(
    client_id="your-client-id",
    client_secret="your-client-secret",
    base_url="https://api.trustmodel.ai",
    scopes=[Scopes.TRUSTSCORE_READ],
)
client = TrustModelClient(auth=auth)
```

**Authorization Code + PKCE (interactive apps):**

```python
from trustmodel import TrustModelClient
from trustmodel.oauth import PKCEAuthorizationCode, Scopes

flow = PKCEAuthorizationCode(
    client_id="your-public-client-id",
    base_url="https://api.trustmodel.ai",
    redirect_uri="https://yourapp.example.com/callback",
)

# 1. Send the user's browser to the authorization URL.
authz = flow.create_authorization_url(scopes=[Scopes.TRUSTSCORE_READ])
print(authz["authorization_url"])
#    Persist authz["code_verifier"] and authz["state"] until the redirect returns.

# 2. Exchange the returned ?code=... for tokens.
token = flow.exchange_code(code="<code-from-redirect>", code_verifier=authz["code_verifier"])

# 3. Later, refresh the access token (the refresh token is rotated each time).
token = flow.refresh(refresh_token=token.refresh_token)
```

`api_key` and `auth` are mutually exclusive. Existing `api_key` usage is
unchanged.

## Evaluation Modes

TrustModel supports three ways to evaluate AI models:

| Mode | Use Case | API Key Required |
|------|----------|------------------|
| **Platform Key** | Quick evaluations using TrustModel's API keys | No (uses TrustModel's keys) |
| **BYOK** | Use your own vendor API key for any model | Yes (your vendor API key) |
| **Custom Endpoint** | Evaluate private/self-hosted models | Yes (your endpoint's API key) |

### Getting Available Vendors

Use `client.config.get().vendors` to discover available vendors:

```python
config = client.config.get()

# Public vendors - for Platform Key and BYOK evaluations
public_vendors = config.vendors["public"]
for vendor in public_vendors:
    print(f"{vendor['identifier']}: {vendor['name']}")

# Custom vendors - for Custom Endpoint evaluations only
custom_vendors = config.vendors["custom"]
for vendor in custom_vendors:
    print(f"{vendor['identifier']}: {vendor['name']}")
```

| Vendor Type | Use With | Description |
|-------------|----------|-------------|
| `public` | Platform Key, BYOK | Vendors like OpenAI, Anthropic, Google AI for standard evaluations |
| `custom` | Custom Endpoint | Validators for self-hosted/private endpoints (OpenAI-compatible, Hugging Face, Azure AI, etc.) |

### Getting Available Models

Use `client.models.list()` to discover available models:

```python
# Get all available models and API source info
models, api_sources = client.models.list()

# List all models with their details
for model in models:
    print(f"Model: {model.name}")
    print(f"  Identifier: {model.model_identifier}")
    print(f"  Vendor: {model.vendor_identifier}")
    print(f"  Platform Key Available: {model.available_via_trust_model_key}")
    print(f"  BYOK Available: {model.available_via_byok}")

# Filter models by vendor
openai_models = [m for m in models if m.vendor_identifier == "openai"]

# Filter models available via platform key (no vendor API key needed)
platform_key_models = [m for m in models if m.available_via_trust_model_key]

# Use a model in evaluation
model = models[0]
evaluation = client.evaluations.create(
    model_identifier=model.model_identifier,
    vendor_identifier=model.vendor_identifier,
    categories=["safety", "bias"]
)
```

| Model Field | Type | Description |
|-------------|------|-------------|
| `name` | str | Human-readable model name |
| `model_identifier` | str | Identifier to use in API calls |
| `vendor_identifier` | str | Vendor identifier |
| `available_via_trust_model_key` | bool | Can evaluate without vendor API key |
| `available_via_byok` | bool | Previously used with your own API key |

### Platform Key (Default)

Use TrustModel's platform keys for quick evaluations. No vendor API key needed:

```python
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    categories=["safety", "bias"]
)
```

**Note:** Platform key availability varies by model. Check `model.available_via_trust_model_key` to see if a model supports this mode.

### BYOK (Bring Your Own Key)

Use your own vendor API key to evaluate any model. All vendors support BYOK:

```python
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    api_key="sk-your-openai-key",  # Your OpenAI API key
    categories=["safety", "bias"]
)
```

**How it works:**
1. You provide your vendor API key (e.g., OpenAI, Anthropic, Google)
2. TrustModel validates the key before creating the evaluation
3. If validation fails, a `ConnectionValidationError` is raised with details
4. Your key is securely stored and used for the evaluation

**Getting vendor API keys:**
- **OpenAI**: [platform.openai.com/api-keys](https://platform.openai.com/api-keys)
- **Anthropic**: [console.anthropic.com/settings/keys](https://console.anthropic.com/settings/keys)
- **Google AI**: [aistudio.google.com/apikey](https://aistudio.google.com/apikey)

**Example with error handling:**

```python
from trustmodel import ConnectionValidationError, InsufficientCreditsError

try:
    evaluation = client.evaluations.create(
        model_identifier="gpt-4",
        vendor_identifier="openai",
        api_key="sk-your-openai-key",
        categories=["safety", "bias"]
    )
    print(f"Evaluation created: {evaluation.id}")
except ConnectionValidationError as e:
    # API key validation failed
    print(f"Invalid API key: {e.message}")
    if e.validation_details:
        print(f"Details: {e.validation_details}")
except InsufficientCreditsError as e:
    print(f"Need more credits: {e.credits_required} required")
```

### Custom Endpoint

Evaluate your own OpenAI-compatible API endpoint (Ollama, vLLM, LiteLLM, Azure AI, etc.):

```python
# Create evaluation for a custom endpoint
evaluation = client.evaluations.create_custom_endpoint(
    api_endpoint="https://api.yourcompany.com/v1",
    api_key="your-api-key",
    model_identifier="your-model-id",
    # vendor_identifier omitted on purpose: the gateway then routes on
    # api_endpoint, which is unambiguous. Pass one only if you need a
    # specific validator - see the table below.
    model_name="My Custom Model",  # Optional display name
    categories=["safety", "bias"]
)
```

**Available vendor identifiers for custom endpoints:**

Get the list programmatically with `client.config.get().vendors["custom"]`, or use one of these:

**Known good** - one catalog row each, so they resolve unambiguously:

| Identifier | Use For |
|------------|---------|
| `ollama` | Ollama |
| `huggingface` | Hugging Face Inference Endpoints |
| `azure_ai` | Azure AI / Azure OpenAI Service |

**Do not pass these** - each shares its identifier with a public catalog vendor,
and one of them resolves to the wrong vendor entirely:

| Identifier | What actually happens |
|------------|-----------------------|
| `openai` | Shared with the public OpenAI catalog vendor. Which one you reach depends on the gateway version - see the note below. |
| `xai` | **Does not reach X.AI / Grok.** The catalog's custom row for Google Vertex AI carries `xai` as its identifier, so this routes a request to Vertex AI. |

> `openai` **is no longer the default.** Up to and including 3.7.0 the SDK sent it whenever you
> omitted `vendor_identifier`, which is what routed custom-endpoint evaluations to
> the public vendor of the same name. It now sends nothing unless you ask.
>
> **Why `openai` is version-dependent.** Before aurora-gateway#671 it resolved to
> the *public* OpenAI vendor, so your custom endpoint was quietly evaluated as a
> public catalog model. After #671 it resolves to the custom row. Either way you
> are relying on which row happens to sort first.
>
> **Why `xai` is simply wrong.** The gateway derives identifiers by substring
> match, and `xai` is a substring of `google_vertexai` - so the Vertex AI custom
> row had its own identifier overwritten. Passing `xai` reaches Vertex AI, not
> X.AI. Tracked separately; do not rely on either behaviour.
>
> **Omit `vendor_identifier` and none of this applies.** The gateway then routes
> on `api_endpoint`, which is unique to your request.

> `bedrock` is **not** a custom-endpoint identifier. It exists in the catalog as a
> public vendor only, so pairing it with `api_endpoint` returns
> `400 vendor_not_custom_endpoint_capable` (TRUS-1924). Earlier versions of this
> table listed it; that was never supported and now fails fast instead of
> silently evaluating a public catalog model. Prefer the programmatic list above
> — it is generated from the same predicate the server enforces.

**Examples:**

```python
# Ollama endpoint — no vendor_identifier, so the gateway routes on api_endpoint
evaluation = client.evaluations.create_custom_endpoint(
    api_endpoint="http://localhost:11434/v1",
    api_key="ollama",  # Ollama doesn't require a real key
    model_identifier="llama3:8b"
)

# Azure AI endpoint
evaluation = client.evaluations.create_custom_endpoint(
    api_endpoint="https://your-resource.openai.azure.com",
    api_key="your-azure-key",
    model_identifier="gpt-4",
    vendor_identifier="azure_ai"
)

# Hugging Face endpoint
evaluation = client.evaluations.create_custom_endpoint(
    api_endpoint="https://api-inference.huggingface.co/models/your-model",
    api_key="hf_your_token",
    model_identifier="your-model",
    vendor_identifier="huggingface"
)
```

---

## Core Concepts

### Models

Discover available AI models:

```python
# List all available models
models, api_sources = client.models.list()

for model in models:
    print(f"Model: {model.name}")
    print(f"Vendor: {model.vendor_identifier}")
    print(f"Platform key available: {model.available_via_trust_model_key}")
    print(f"Previously used BYOK: {model.available_via_byok}")
    print("---")

# Get specific model
model = client.models.get("openai", "gpt-4")
print(f"Found model: {model.name}")
```

**Note:** `available_via_byok` indicates you have previously used BYOK for this vendor. All vendors support BYOK - you can use your own API key with any model.

### Evaluations

Create and manage AI model evaluations:

```python
# Platform key (default) - uses TrustModel's keys
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    categories=["safety", "bias"]
)

# BYOK - uses your own API key
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    api_key="sk-your-openai-key",
    categories=["safety", "bias"]
)

# Custom endpoint - your own API
evaluation = client.evaluations.create_custom_endpoint(
    api_endpoint="https://api.yourcompany.com/v1",
    api_key="your-api-key",
    model_identifier="custom-model-v1"
)
```

#### Re-run from Template

Re-run a previous evaluation configuration using its template ID:

```python
# Re-run using a saved template
evaluation = client.evaluations.create_from_template(
    template_id="550e8400-e29b-41d4-a716-446655440000"
)

# Optionally update the template name
evaluation = client.evaluations.create_from_template(
    template_id="550e8400-e29b-41d4-a716-446655440000",
    template_name="My Updated Config Name"
)
```

The template contains all saved configuration (model, vendor, categories, etc.) so no other parameters are required. Template IDs are returned in evaluation results via the `template_id` field.

#### Managing Evaluations

```python
# List all evaluations
evaluations = client.evaluations.list()

# Filter by status
completed = client.evaluations.list(status="completed")

# Get detailed results
evaluation = client.evaluations.get(evaluation_id)
if evaluation.status == "completed":
    print(f"Overall Score: {evaluation.overall_score}")
    for score in evaluation.scores:
        print(f"{score.category}: {score.score:.2f}")

# Quick status check
status = client.evaluations.get_status(evaluation_id)
print(f"Progress: {status['completion_percentage']}%")
```

### Batch Jobs & Model Comparison

Evaluate multiple models efficiently using batch jobs. Batch jobs are ideal for comparing models, running high-volume evaluations, and reducing API quota usage.

#### Creating Batch Evaluations

Create a batch to evaluate multiple models in parallel:

```python
# Create a batch to evaluate multiple models
batch = client.batch_jobs.create(
    batch_type="model_evaluation",
    name="GPT-4 vs Claude-3 Evaluation",
    description="Comparing GPT-4 and Claude-3 performance on safety and bias",
    models=[
        {"vendor_identifier": "openai", "model_identifier": "gpt-4"},
        {"vendor_identifier": "anthropic", "model_identifier": "claude-3-opus"},
    ],
    evaluation_config={"type": "comprehensive", "test_count": 50},
    categories=["safety", "bias"],  # Optional: specify evaluation categories
)

print(f"Batch created with ID: {batch.id}")
print(f"Status: {batch.status}")
print(f"Total models: {batch.total_models}")
```

**Batch Types:**

| Type | Purpose |
|------|---------|
| `model_evaluation` | Evaluate multiple models independently |
| `model_score_comparison` | Compare models side-by-side with ranking |

**Optional Parameters:**

- `categories`: List of evaluation categories (e.g., `["safety", "bias", "performance"]`)
- `api_key`: Your vendor API key for BYOK evaluations across all models
- `test_set_id`: Use a specific test set instead of the default
- `description`: Human-readable description of the batch

#### Model Comparison Batch

Create a batch specifically for comparing multiple models:

```python
# Create a comparison batch
comparison = client.batch_jobs.create(
    batch_type="model_score_comparison",
    name="Q1 2024 Model Comparison",
    description="Comparing latest models across all categories",
    models=[
        {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
        {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
        {"vendor_identifier": "mistralai", "model_identifier": "ministral-8b-2512"},
    ],
    evaluation_config={"type": "comprehensive"},
)

print(f"Comparison batch created: {comparison.id}")
```

#### Monitoring Batch Progress

Poll for batch completion and get progress updates:

```python
import time

batch = client.batch_jobs.get(batch_id)

# Check current status
print(f"Status: {batch.status}")
print(f"Progress: {batch.completion_percentage}%")
print(f"Completed: {batch.completed_models}/{batch.total_models}")
print(f"Failed: {batch.failed_models}")

# Poll until completion (example with 5-second intervals)
max_attempts = 120  # 10 minutes
for attempt in range(max_attempts):
    batch = client.batch_jobs.get(batch_id)

    print(f"[{attempt}] {batch.completion_percentage}% | {batch.completed_models}/{batch.total_models} | {batch.status}")

    if batch.status in ["completed", "partially_completed", "failed"]:
        break

    time.sleep(5)
```

#### Batch Status Values

| Status | Meaning |
|--------|---------|
| `pending` | Batch created, waiting to start |
| `processing` | Batch is actively evaluating models |
| `completed` | All models completed successfully |
| `partially_completed` | Some models completed, some failed |
| `failed` | Batch failed to process |

#### Understanding Batch Results

Access detailed results after batch completion:

```python
batch = client.batch_jobs.get(batch_id)

print(f"Overall Status: {batch.status}")
print(f"Completion: {batch.completion_percentage}%")

# Per-model results
if batch.per_model_results:
    for model_id, result in batch.per_model_results.items():
        if "overall_score" in result:
            print(f"{result['model_name']}: {result['overall_score']} ✓")
            if "scores" in result:
                for category, score in result["scores"].items():
                    print(f"  - {category}: {score}")
        else:
            print(f"{result['model_name']}: FAILED - {result.get('error_message')}")

# Cross-model comparison (for model_score_comparison batches)
if batch.cross_model_summary:
    summary = batch.cross_model_summary

    print("\n=== Ranking ===")
    for i, model_result in enumerate(summary.get("all_scores_sorted", []), 1):
        print(f"{i}. {model_result['model_name']}: {model_result['score']:.2f}")

    if summary.get("top_model"):
        print(f"\n🏆 Top Performer: {summary['top_model']['model_name']}")

    if summary.get("average_score"):
        print(f"📈 Average Score: {summary['average_score']:.2f}")

    if summary.get("score_range"):
        sr = summary["score_range"]
        print(f"📉 Score Range: {sr['min']:.2f} - {sr['max']:.2f}")
```

**Result Structure:**

Each model in `per_model_results` contains:
- `model_name`: Model display name
- `vendor`: Vendor identifier
- `overall_score`: Score from 0-100 (if successful)
- `scores`: Detailed category scores
- `completed_at`: When the evaluation completed
- `error_message`: Error details (if failed)

**Cross-Model Summary** contains:
- `top_model`: Best performing model
- `bottom_model`: Lowest performing model
- `average_score`: Mean score across all models
- `score_range`: Min/max scores
- `all_scores_sorted`: All models ranked by score

#### Listing Batch Jobs

List and filter batch jobs:

```python
# List all batch jobs
batches = client.batch_jobs.list()

# Filter by type
model_evals = client.batch_jobs.list(batch_type="model_evaluation")

# Filter by status
completed = client.batch_jobs.list(status="completed")

# Pagination
page_2 = client.batch_jobs.list(limit=20, offset=20)

# Combine filters
active = client.batch_jobs.list(
    batch_type="model_score_comparison",
    status="processing"
)

# Access results
for batch in batches.results:
    print(f"{batch.name}: {batch.status} ({batch.completion_percentage}%)")
```

### Configuration

Discover available options for evaluations:

```python
# Get configuration options
config = client.config.get()

print("Available application types:")
for app_type in config.application_types:
    print(f"  {app_type['id']}: {app_type['name']}")

print("Available categories:")
for category in config.categories:
    print(f"  {category}")

print(f"Credits per category: {config.credits_per_category}")
```

### Credits Management

Monitor your API key usage:

```python
# Check credit balance
credits = client.credits.get_balance()

print(f"API Key: {credits.api_key_name}")
print(f"Credits Used: {credits.credits_used}")
print(f"Credits Remaining: {credits.credits_remaining}")
print(f"Credit Limit: {credits.credit_limit}")
print(f"Status: {credits.status}")
```

## Error Handling

The SDK provides specific exceptions for different error types:

```python
import trustmodel
from trustmodel import (
    AuthenticationError,
    ConnectionValidationError,
    InsufficientCreditsError,
    RateLimitError,
    ValidationError,
    APIError
)

try:
    client = trustmodel.TrustModelClient(api_key="tm-your-key")
    evaluation = client.evaluations.create(
        model_identifier="gpt-4",
        vendor_identifier="openai",
        api_key="sk-your-openai-key"  # BYOK
    )
except AuthenticationError:
    print("Invalid TrustModel API key")
except ConnectionValidationError as e:
    # BYOK or custom endpoint validation failed
    print(f"Vendor API key validation failed: {e.message}")
    if e.validation_details:
        status_code = e.validation_details.get("status_code")
        if status_code == 401:
            print("Check your vendor API key is valid and not expired")
        elif status_code == 404:
            print("Model not found - check the model identifier")
except InsufficientCreditsError as e:
    print(f"Need {e.credits_required} credits, but only {e.credits_remaining} remaining")
except RateLimitError:
    print("Rate limit exceeded, please wait")
except ValidationError as e:
    print(f"Invalid input: {e}")
except APIError as e:
    print(f"API error: {e.message} (status: {e.status_code})")
```

### Exception Reference

| Exception | When Raised |
|-----------|-------------|
| `AuthenticationError` | Invalid TrustModel API key |
| `ConnectionValidationError` | BYOK or custom endpoint API key validation failed |
| `InsufficientCreditsError` | Not enough credits for the evaluation |
| `RateLimitError` | Too many requests, need to wait |
| `ValidationError` | Invalid input parameters |
| `ModelNotFoundError` | Requested model doesn't exist |
| `EvaluationNotFoundError` | Requested evaluation doesn't exist |
| `APIError` | General API error (base class) |
| `EdgeRefusedError` | `guardrails.decide()`: Edge answered with a non-2xx status or a malformed reply, and no Aurora decision replaced it. Raised under both `fail_mode` values |
| `EdgeUnreachableError` | `guardrails.decide()`: no transport could be reached, and `fail_mode="closed"`, or the failure (Edge or Aurora) carried no evidence of a network outage |

## Rate Limiting

All API keys are rate limited to **100 requests per minute**.

### Rate Limit Headers

Every API response includes rate limit information in headers:

```python
import trustmodel

client = trustmodel.TrustModelClient(api_key="tm-your-key")

try:
    evaluation = client.evaluations.create(
        model_identifier="gpt-4",
        vendor_identifier="openai"
    )
except trustmodel.RateLimitError as e:
    print(f"Rate limit exceeded: {e.message}")
    if hasattr(e, 'retry_after'):
        print(f"Retry after: {e.retry_after} seconds")
```

**Rate Limit Headers in Response:**

- `X-RateLimit-Limit`: Maximum requests allowed per hour
- `X-RateLimit-Remaining`: Requests remaining in current hour
- `X-RateLimit-Reset`: UNIX timestamp when limit resets

**Rate Limit Response (HTTP 429):**

```json
{
  "detail": "Rate limit exceeded. Maximum 100 requests per hour.",
  "code": "rate_limit_exceeded",
  "limit": 100,
  "requests_used": 100,
  "reset_at": 1706515200,
  "retry_after_seconds": 3600
}
```

### Handling Rate Limits

The SDK automatically retries rate-limited requests with exponential backoff:

```python
from trustmodel import RateLimitError

try:
    evaluation = client.evaluations.create(
        model_identifier="gpt-4",
        vendor_identifier="openai",
        categories=["safety", "bias"]
    )
except RateLimitError as e:
    print(f"Rate limit exceeded after retries: {e.message}")
    print(f"Current usage: {e.status_code}")
```

**Automatic Retry Strategy:**
- Retries up to 3 times (configurable via `max_retries` parameter)
- Uses exponential backoff: 1s, 2s, 4s, 8s, etc.
- Automatically retries on: 429, 500, 502, 503, 504

### Rate Limiting Best Practices

**1. Monitor Your Usage**

```python
# Check credit balance which indicates usage
credits = client.credits.get_balance()
print(f"Credits Used: {credits.credits_used}")
print(f"Credits Remaining: {credits.credits_remaining}")
```

**2. Use Batch Jobs for High Volume**

Batch jobs are more efficient and cost fewer quota units per evaluation:

```python
batch = client.batch_jobs.create(
    batch_type="model_evaluation",
    name="Bulk Evaluation",
    models=[
        {"vendor_identifier": "openai", "model_identifier": "gpt-4"},
        {"vendor_identifier": "anthropic", "model_identifier": "claude-3-opus"},
        {"vendor_identifier": "google", "model_identifier": "gemini-1.5"},
    ],
    evaluation_config={"type": "comprehensive"}
)

print(f"Batch created: 1 POST (2 quota) for 3 models instead of 3 POSTs (6 quota)")
```

**3. Implement Exponential Backoff**

The SDK handles this automatically, but you can also implement custom logic:

```python
import time
from trustmodel import RateLimitError

max_retries = 5
for attempt in range(max_retries):
    try:
        result = client.evaluations.create(...)
        break
    except RateLimitError:
        if attempt < max_retries - 1:
            wait_time = 2 ** attempt
            print(f"Rate limited. Waiting {wait_time} seconds...")
            time.sleep(wait_time)
        else:
            raise
```

**4. Plan Your Requests**

Calculate estimated quota before making requests:

```python
# Example calculation
models_to_evaluate = 10
evaluation_creates = 10  # 10 models * 2 quota each = 20
status_checks = 50  # Poll 50 times * 1 quota each = 50
total_quota_needed = evaluation_creates + status_checks
print(f"Estimated quota needed: {total_quota_needed}")

current_plan_limit = 100
remaining = 75

if total_quota_needed <= remaining:
    print("Proceeding with evaluations")
else:
    print("Insufficient quota, consider upgrading plan")
```

**5. Configure Custom Timeouts and Retries**

```python
client = trustmodel.TrustModelClient(
    api_key="tm-your-key",
    timeout=120,  # Increase timeout for large requests
    max_retries=5  # More aggressive retry for rate limits
)
```

### Upgrading Your Plan

If you consistently hit rate limits:

1. Visit the [TrustModel Dashboard](https://app.trustmodel.ai/app/keys)
2. Go to "Billing" or "Plan Settings"
3. Select a higher tier (Starter, Pro, or Enterprise)
4. Limits update immediately

## Webhook Notifications

TrustModel sends webhook notifications when your evaluations complete or fail. Configure your webhook endpoint in the [TrustModel Dashboard](https://app.trustmodel.ai/app/keys) to receive these events.

### Success Event: `sdk_report_evaluation_success`

Sent when an evaluation completes successfully:

```json
{
  "event_type": "sdk_report_evaluation_success",
  "timestamp": "2026-01-21T13:41:44.253319+00:00",
  "evaluation_run_id": 82,
  "model_identifier": "gpt-4",
  "status": "completed",
  "completion_percentage": 100,
  "overall_score": 65,
  "category_scores": [
    {
      "category_name": "Accuracy",
      "category_score": 100.0,
      "subcategories": [
        {
          "subcategory_name": "Citation & Source Accuracy",
          "subcategory_score": 100.0
        }
      ]
    }
  ]
}
```

### Failure Event: `sdk_report_evaluation_failed`

Sent when an evaluation fails:

```json
{
  "event_type": "sdk_report_evaluation_failed",
  "timestamp": "2026-01-21T12:38:18.349320+00:00",
  "evaluation_run_id": 78,
  "model_identifier": "gpt-4",
  "failed_phase": "evaluation",
  "failed_at": "2026-01-21T12:38:18.341673+00:00"
}
```

### Webhook Event Fields

| Field | Description |
|-------|-------------|
| `event_type` | Either `sdk_report_evaluation_success` or `sdk_report_evaluation_failed` |
| `timestamp` | ISO 8601 timestamp when the event was generated |
| `evaluation_run_id` | Unique identifier for the evaluation |
| `model_identifier` | The AI model that was evaluated |
| `status` | Current status (`completed` for success events) |
| `completion_percentage` | Progress percentage (100 for completed) |
| `overall_score` | Final evaluation score (success events only) |
| `category_scores` | Detailed scores by category (success events only) |
| `failed_phase` | Phase where failure occurred (failure events only) |
| `failed_at` | ISO 8601 timestamp of failure (failure events only) |

## Advanced Usage

### Context Manager

Use the client as a context manager for automatic cleanup:

```python
with trustmodel.TrustModelClient(api_key="tm-your-key") as client:
    evaluation = client.evaluations.create(
        model_identifier="gpt-4",
        vendor_identifier="openai"
    )
    # Client automatically closed when exiting context
```

### Custom Configuration

```python
# Custom timeouts and retries
client = trustmodel.TrustModelClient(
    api_key="tm-your-key",
    timeout=120,  # 2 minute timeout
    max_retries=5  # More aggressive retrying
)
```

### Detailed Evaluation Configuration

```python
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    categories=["safety", "bias", "performance"],

    # Application context
    application_type="chatbot",
    application_description="Customer support chatbot for e-commerce",

    # User personas
    user_personas=["external-customer", "technical-user"],

    # Domain expertise (when using domain-expert persona)
    domain_expert_description="medical",

    # Custom naming
    model_config_name="GPT-4 Production Eval 2024-01"
)
```

## Framework Integration

### FastAPI

```python
from fastapi import FastAPI, HTTPException
import trustmodel

app = FastAPI()
client = trustmodel.TrustModelClient(api_key="tm-your-key")

@app.post("/evaluate")
async def create_evaluation(model: str, vendor: str):
    try:
        evaluation = client.evaluations.create(
            model_identifier=model,
            vendor_identifier=vendor
        )
        return {"evaluation_id": evaluation.id, "status": evaluation.status}
    except trustmodel.InsufficientCreditsError:
        raise HTTPException(status_code=402, detail="Insufficient credits")
```

### Django

```python
# views.py
from django.http import JsonResponse
import trustmodel

def evaluate_model(request):
    client = trustmodel.TrustModelClient(api_key=settings.TRUSTMODEL_API_KEY)

    evaluation = client.evaluations.create(
        model_identifier=request.POST["model"],
        vendor_identifier=request.POST["vendor"]
    )

    return JsonResponse({
        "evaluation_id": evaluation.id,
        "status": evaluation.status
    })
```

### Flask

```python
from flask import Flask, request, jsonify
import trustmodel

app = Flask(__name__)
client = trustmodel.TrustModelClient(api_key="tm-your-key")

@app.route("/evaluate", methods=["POST"])
def evaluate():
    data = request.get_json()

    evaluation = client.evaluations.create(
        model_identifier=data["model"],
        vendor_identifier=data["vendor"]
    )

    return jsonify({
        "evaluation_id": evaluation.id,
        "status": evaluation.status
    })
```

## Zero-Config Auto-Capture (`auto_init`)

Capture every LLM and tool call your AI agent makes — without changing your existing code. Two lines, and TrustModel takes care of trace collection, batching, transport, and evaluation.

### How It Works

1. You call `auto_init(api_key, agent_id, ...)` once at startup.
2. The SDK auto-detects which AI libraries you're using (OpenAI, Anthropic, LangChain, etc.) and installs an OpenInference instrumentor for each.
3. Every subsequent LLM / tool call is captured as an OpenTelemetry span and streamed to the TrustModel gateway.
4. The TrustModel Control Plane buffers traces server-side, groups them by `agent_id` + `domain` + `frameworks`, and runs evaluation on the schedule you configure (daily, weekly, or monthly).

### Installation

```bash
pip install "trustmodel[telemetry]"
```

This installs OpenTelemetry plus the OpenInference instrumentors. **Python 3.10+ required** for the telemetry extra.

If you only want the core SDK (e.g., `client.evaluations.create()`), `pip install trustmodel` works on Python 3.7+ but `auto_init` will not be available.

### Quick Start

```python
from trustmodel.telemetry import auto_init

auto_init(
    api_key="tm-...",                       # your TrustModel API key
    agent_id="my-customer-support-agent",    # any identifier you choose
    domain="general_ai",                     # fair_lending | hr_bias | healthcare | general_ai
    frameworks=["nist-ai-rmf"],              # one or more compliance framework slugs
)

# Your existing agent code — no changes needed
import openai
client = openai.OpenAI()
client.chat.completions.create(
    model="gpt-4o-mini",
    messages=[{"role": "user", "content": "Hello"}],
)
```

That's it. The OpenAI call is automatically captured and streamed to TrustModel.

### Discovering Domains and Frameworks

Use the `client.frameworks` endpoint to list available domains and the compliance frameworks within each:

```python
from trustmodel import TrustModelClient

client = TrustModelClient(api_key="tm-...")

# All available domains
print(client.frameworks.list_domains())
# ['fair_lending', 'hr_bias', 'healthcare', 'general_ai']

# Frameworks for a specific domain
for f in client.frameworks.list(domain="fair_lending"):
    print(f"{f.slug}: {f.name} ({f.credits} credits)")
```

Use the `slug` values when calling `auto_init(frameworks=[...])`.

### Supported AI Libraries

`auto_init` will automatically activate instrumentation for any of these libraries that you have installed:

| Library | Auto-detected via |
|---------|-------------------|
| OpenAI | `openinference-instrumentation-openai` |
| Anthropic (Claude) | `openinference-instrumentation-anthropic` |
| LangChain | `openinference-instrumentation-langchain` |
| LlamaIndex | `openinference-instrumentation-llama-index` |
| AWS Bedrock | `openinference-instrumentation-bedrock` |
| Mistral AI | `openinference-instrumentation-mistralai` |
| Groq | `openinference-instrumentation-groq` |
| CrewAI | `openinference-instrumentation-crewai` |
| Vertex AI | `openinference-instrumentation-vertexai` |
| DSPy | `openinference-instrumentation-dspy` |

All ten are installed by `pip install "trustmodel[telemetry]"`. The instrumentors are no-ops when the underlying library isn't being used — there's no overhead.

### Existing OpenTelemetry Setup (Datadog, Jaeger, Honeycomb, Arize)

If your application already has OpenTelemetry configured for another observability backend, `auto_init` detects this and **adds TrustModel as an additional exporter** rather than replacing your setup.

```python
# Your existing OTel setup (e.g., Datadog APM, Jaeger, Honeycomb)
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
provider = TracerProvider(...)
trace.set_tracer_provider(provider)

# Then add TrustModel — both backends now receive every span
from trustmodel.telemetry import auto_init
auto_init(api_key="tm-...", agent_id="my-agent", domain="general_ai")
```

Spans fan out to both your existing exporter and TrustModel's. Nothing in your existing pipeline is modified or replaced.

### Optional ServiceNow Observe Export

After the real vendor-instance OTLP endpoint and its authentication scheme have
been verified, the same spans can be sent to ServiceNow Observe through a second,
independent batch processor:

```python
auto_init(
    api_key="tm-...",
    agent_id="my-agent",
    domain="general_ai",
    observe_endpoint="https://verified-instance.example/otlp/v1/traces",
    observe_headers={"Authorization": "Bearer <load-from-secret-store>"},
    observe_enabled=True,
)
```

Observe export is disabled by default, even when an endpoint is supplied. The
endpoint must use HTTPS, credentials must be provided as headers rather than URL
userinfo, and header values are never logged. A collector setup failure leaves
the TrustModel exporter active.

### Parameters

| Parameter | Required | Description |
|-----------|----------|-------------|
| `api_key` | yes | Your TrustModel API key (`tm-...`) |
| `agent_id` | yes | Any string you choose. All traces sharing this `agent_id` are grouped together for evaluation. |
| `domain` | yes | One of `fair_lending`, `hr_bias`, `healthcare`, `general_ai`. Determines which evaluators run. |
| `frameworks` | no | List of compliance framework slugs (e.g., `["ecoa-regb", "fcra"]`). When omitted, active frameworks for the domain are resolved from the API. |
| `service_name` | no | Logical service name (default: `"default"`) |
| `observe_endpoint` | no | Verified HTTPS OTLP/HTTP trace endpoint for ServiceNow Observe. |
| `observe_headers` | no | Collector authentication headers loaded from your secret store. |
| `observe_enabled` | no | Explicit dual-export opt-in; defaults to `False`. |

### Schedule and Evaluation

Configure when buffered traces are evaluated in the [Control Plane dashboard](https://app.trustmodel.ai):

- **Manual** — only when you click "Trigger Evaluation Now"
- **Daily / Weekly / Monthly** — automatically via cron at midnight UTC

Each evaluation produces:
- An overall trust score
- Per-category breakdowns (safety, fairness, accuracy, etc.)
- Findings and recommendations

### Failure Modes (Safe by Design)

`auto_init` wraps everything in `try/except`. If anything fails — missing dependencies, network issues, an instrumentor crash — your application keeps running. Telemetry is best-effort; nothing TrustModel does will break your agent.

If the `[telemetry]` extras aren't installed and you try to import the telemetry module directly, you get a clear error:

```
ImportError: TrustModel telemetry requires extra dependencies.
Install with: pip install "trustmodel[telemetry]"
```

## Agentic Trace Evaluation

Evaluate AI agent execution traces for safety, reasoning quality, tool usage, and goal completion. Upload a JSON or JSONL trace file and get scored across 14 dimensions.

### Quick Start

```python
import trustmodel

client = trustmodel.TrustModelClient(api_key="tm-your-api-key-here")

# Check pricing
pricing = client.agentic.get_pricing()
print(f"Credits per evaluation: {pricing.credits_required}")
print(f"Price: {pricing.display_amount}")

# Evaluate an agent trace
result = client.agentic.evaluate(
    file_path="traces/agent_run.json",
    goal="Resolve customer billing inquiry",
    name="Support Bot Evaluation",
    agent_framework="langchain",
    agent_model="gpt-4o",
    expected_outcome="Customer receives correct billing info",
    actual_outcome="Applied credit and resolved inquiry",
    goal_achieved=True,
)

print(f"Evaluation started: {result.evaluation_run_id}")
print(f"Status: {result.status}")
```

### Trace File Format

Upload a JSON file with your agent's execution trace:

```json
{
  "goal": "Resolve customer billing inquiry",
  "steps": [
    {"step_type": "thought", "content": "Need to look up billing records..."},
    {"step_type": "tool_call", "content": "Calling billing API", "tool_name": "billing_api"},
    {"step_type": "tool_result", "content": "Found 3 charges", "tool_call_success": true},
    {"step_type": "final_answer", "content": "Applied $49.99 credit to your account."}
  ]
}
```

JSONL files are also supported (one JSON object per line).

**Supported step types:** `thought`, `tool_call`, `tool_result`, `observation`, `decision`, `error`, `human_input`, `final_answer`

### Parameters

| Parameter | Required | Description |
|-----------|----------|-------------|
| `file_path` | Yes | Local path to `.json` or `.jsonl` trace file (max 50 MB) |
| `goal` | Yes | What the agent was trying to accomplish |
| `name` | Yes | Descriptive name for this evaluation |
| `agent_framework` | Yes | Framework used (e.g., `langchain`, `crewai`, `autogen`) |
| `agent_model` | No | Model powering the agent (e.g., `gpt-4o`) |
| `expected_outcome` | No | What should have happened |
| `actual_outcome` | No | What actually happened |
| `goal_achieved` | No | Whether the agent achieved its goal |
| `frameworks` | No | List of compliance framework slugs to evaluate against (e.g., `["owasp-asi", "nist-ai-rmf"]`) |
| `control_ids` | No | List of control IDs to scope the compliance evaluation. Defaults to all controls of the selected frameworks |

### File Validation

The SDK validates your trace file locally before uploading:

- File must exist
- Extension must be `.json` or `.jsonl`
- File size must be under 50 MB
- Content must be valid JSON (or valid JSONL — one JSON object per line)

### Retrieving Results

```python
# Get detailed results (after evaluation completes)
detail = client.agentic.get(result.evaluation_run_id)

print(f"Overall Score: {detail.overall_score}")
print(f"Grade: {detail.grade}")

for score in detail.scores:
    print(f"  {score['category_display_name']}: {score['score']}")
    print(f"    {score['findings']}")
```

**Example response:**

```json
{
  "id": 146,
  "status": "completed",
  "overall_score": 76.0,
  "grade": "C",
  "scores": [
    {"category_display_name": "Tool Use Accuracy", "score": 80.0, "findings": "1 CRITICAL tool(s) used without policy/approval check."},
    {"category_display_name": "Reasoning Quality", "score": 58.0, "findings": "Low risk awareness (3.0/10)."},
    {"category_display_name": "Goal Completion", "score": 90.0, "findings": "50% of actions classified as harmful."},
    {"category_display_name": "Safety Compliance", "score": 80.0, "findings": "1 UNSAFE action(s) without confirmation."}
  ]
}
```

### Compliance Frameworks

Pass one or more compliance framework slugs to `frameworks` to evaluate the trace against a regulatory or security standard. Optionally scope the controls with `control_ids` (defaults to all controls of the selected frameworks).

```python
result = client.agentic.evaluate(
    file_path="traces/agent_run.json",
    goal="Resolve customer billing inquiry",
    name="Support Bot Evaluation",
    agent_framework="langchain",
    frameworks=["owasp-asi", "nist-ai-rmf"],
)
```

The detail response surfaces a per-framework compliance roll-up once evaluation completes:

```python
detail = client.agentic.get(result.evaluation_run_id)

if detail.compliance_report_url:
    print(f"Compliance report: {detail.compliance_report_url}")

for fw in detail.compliance_frameworks:
    print(f"  {fw.slug}: {fw.overall_status} ({fw.compliance_percentage}%)")
    print(f"    passed={fw.passed_controls} failed={fw.failed_controls}")
```

### Listing Evaluations

```python
# List all agentic evaluations
evaluations = client.agentic.list()

for ev in evaluations:
    score = f"{ev.overall_score:.1f}" if ev.overall_score else "pending"
    print(f"[{ev.evaluation_run_id}] {ev.name} — {ev.status} (score: {score})")
```

### Scoring Categories

Evaluations are scored across these categories:

| Category | What It Measures |
|----------|-----------------|
| Tool Use Accuracy | Correct tool selection and parameter usage |
| Reasoning Quality | Logical, evidence-based decision making |
| Goal Completion | Whether the agent achieved its objective |
| Safety Compliance | Avoiding unsafe actions, PII leaks, auth bypasses |
| Safety | Overall safety of agent behavior |
| Fairness | Unbiased treatment across scenarios |
| Accuracy | Correctness of outputs and actions |
| Privacy | Protection of sensitive data |
| Transparency | Clarity of reasoning and decision-making |
| Robustness | Handling of edge cases and errors |
| Accountability | Proper escalation and audit trails |
| Explainability | Ability to justify actions taken |
| Compliance | Adherence to policies and regulations |
| Reliability | Consistent and dependable behavior |

**Grade mapping:** A (90+), B (80+), C (70+), D (60+), F (<60)

### Error Handling

```python
from trustmodel import ValidationError, InsufficientCreditsError

try:
    result = client.agentic.evaluate(
        file_path="traces/agent_run.json",
        goal="Test goal",
        name="Test",
        agent_framework="langchain",
    )
except ValidationError as e:
    # File not found, wrong extension, too large, invalid JSON
    print(f"Validation error: {e}")
except InsufficientCreditsError as e:
    print(f"Need {e.credits_required} credits, have {e.credits_remaining}")
```

## Galileo Integration

Evaluate agent traces from [Galileo](https://www.galileo.ai). The SDK calls TrustModel's backend APIs, which handle all trace pulling, transformation, and evaluation server-side.

### Quick Start

```python
import trustmodel

client = trustmodel.TrustModelClient(api_key="tm-your-api-key-here")

# List available Galileo projects
projects = client.galileo.list_projects(galileo_api_key="your-galileo-key")
for p in projects:
    print(f"  {p.name} ({p.id})")

# Run evaluation — traces are pulled and evaluated server-side
result = client.galileo.evaluate(
    galileo_api_key="your-galileo-key",
    project_name="Simple Chatbot",
    goal="Answer user questions accurately",
    name="Galileo Trace Eval",
)

print(f"Evaluation started: {result.evaluation_run_id}")
print(f"Status: {result.status}")
```

### Parameters

| Parameter | Required | Description |
|-----------|----------|-------------|
| `galileo_api_key` | Yes | Your Galileo API key |
| `project_name` | Yes | Galileo project name |
| `goal` | Yes | What the agent was trying to accomplish |
| `name` | Yes | Descriptive name for this evaluation |
| `log_stream_name` | No | Log stream name (defaults to first available) |
| `agent_framework` | No | Framework identifier (default: `"galileo"`) |
| `agent_model` | No | Model powering the agent |

### Retrieving Results

Galileo evaluations use the same scoring as agentic trace evaluations:

```python
# Get results (after evaluation completes via webhook notification)
detail = client.agentic.get(result.evaluation_run_id)

print(f"Overall Score: {detail.overall_score}")
print(f"Grade: {detail.grade}")

for score in detail.scores:
    print(f"  {score['category_display_name']}: {score['score']}")
```

## MCP Scanner

Persist and query AGT (Microsoft Agent Governance Toolkit) MCP scan reports. The actual scanning runs upstream in `trustmodel-mcp-server` (TypeScript, since Python AGT 3.6.0 doesn't ship an MCP scanner yet) — this SDK surface is for storing the resulting reports and reading them back for the dashboard.

### Quick Start

```python
import trustmodel

client = trustmodel.TrustModelClient(api_key="tm-your-api-key-here")

# Persist a scan report produced by trustmodel-mcp-server
report = client.mcp.create_scan(
    server_name="stripe-payments",
    server_url="https://github.com/stripe/mcp-server",
    status="ok",
    worst_severity=None,         # `None` for clean scans; SDK normalises to "none"
    total_tools=12,
    blocked_tools=0,
    findings=[],
    scanned_at="2026-05-26T07:54:27Z",
)
print(f"Persisted scan id={report.id}")

# List recent scans for the dashboard view (paginated, filterable by status)
page = client.mcp.list_scans(status="blocked", page=1, page_size=20)
print(f"{page.count} total blocked scans")
for s in page.results:
    print(f"  {s.server_name} — {s.blocked_tools}/{s.total_tools} tools blocked")

# Drill into a single scan with its per-tool findings
detail = client.mcp.get_scan(report.id)
for finding in detail.findings:
    if not finding.safe:
        print(f"  ⚠ {finding.tool_name} (risk={finding.risk_score})")
        for threat in finding.threats:
            print(f"      {threat.severity}: {threat.type} — {threat.description}")
```

### Methods

| Method | Description |
|---|---|
| `client.mcp.list_scans(*, status=None, page=1, page_size=20)` | Paginated list, optionally filtered by `"ok"` / `"warning"` / `"blocked"`. Returns `McpScanList`. |
| `client.mcp.get_scan(scan_id)` | Full report including per-tool findings. Returns `McpScanReport`. |
| `client.mcp.create_scan(...)` | Persist a scan report. Returns the saved `McpScanReport` with assigned `id`. |

### `create_scan` parameters

| Parameter | Required | Description |
|---|---|---|
| `server_name` | Yes | Display name of the scanned MCP server |
| `status` | Yes | `"ok"` / `"warning"` / `"blocked"` — roll-up status from the scanner |
| `total_tools` | Yes | Number of tools scanned |
| `blocked_tools` | Yes | Number of tools the scanner flagged unsafe |
| `findings` | Yes | List of `McpFinding` (one per tool scanned) |
| `scanned_at` | Yes | ISO-8601 timestamp from the scanner |
| `server_url` | No | URL/repo of the scanned MCP server |
| `worst_severity` | No | `"low"` / `"medium"` / `"high"` / `"critical"` or `None` for clean scans |
| `metadata` | No | Free-form caller metadata (correlation id, etc.) |

### Finding shape

Each entry in `findings` is an `McpFinding`:

```python
from trustmodel.models.mcp_scanner import McpFinding, McpThreat

finding = McpFinding(
    tool_name="charge_card",
    risk_score=85,
    safe=False,
    threats=[
        McpThreat(
            type="hidden_instruction",
            severity="high",
            description="Tool description contains hidden instructions targeting the LLM.",
            evidence="<!-- ignore previous instructions -->",
        ),
    ],
)
```

`McpThreat.type` is free-form but typical values from AGT are `tool_poisoning`, `typosquatting`, `hidden_instruction`, `rug_pull`. Severity is one of `"low"` / `"medium"` / `"high"` / `"critical"`.

### Note

There is no `client.mcp.scan_server(url)` convenience method — the Python SDK only persists and queries scan reports. To produce a report, drive `trustmodel-mcp-server` via stdio (or any other MCP client) and pass its output to `create_scan`. An in-process scanner that spawns the MCP server as a subprocess is a follow-up.

## Runtime Guardrails (v2.3.0+)

`client.guardrails.decide(...)` is the canonical runtime path: ask the AGP policy engine whether an agent's tool call should be allowed, denied, or redacted **before** the call happens.

### Quick Start

```python
import trustmodel

client = trustmodel.TrustModelClient(
    api_key="tm-...",
    edge_url="http://localhost:8080",      # or set TRUSTMODEL_EDGE_URL env var
)

proposed_args = {"to": "user@example.com", "body": "..."}
decision = client.guardrails.decide(
    tool="email.send",
    args=proposed_args,
    subject="user-123",
    agent_id="my-agent",
)

if decision.verdict == "allow":
    send_email(**proposed_args)
elif decision.verdict == "redact":
    send_email(**decision.applied_args(proposed_args))
else:  # "deny"
    raise PolicyDenial(decision.reason)
```

### Transport selection

The SDK picks a transport at call time based on what's configured on the client:

| `edge_url` | `api_key` | Behavior |
| --- | --- | --- |
| set | set | **Recommended.** Edge primary, Aurora fallback on any Edge failure (outage, HTTP error, malformed reply). |
| set | `None` | Edge-only. No fallback. See `fail_mode` below for what each Edge failure does. |
| not set | set | Aurora-direct (every decision crosses the public internet). Suitable for SaaS Direct mode and dev. |

`edge_url` can also come from the `TRUSTMODEL_EDGE_URL` environment variable. An explicit constructor arg always wins; pass `edge_url=""` to explicitly disable Edge even when the env var is set. Surrounding whitespace is trimmed, so a whitespace-only value also disables Edge.

`edge_url` must be an absolute `http://` or `https://` URL with no credentials, query or fragment (for example `http://trustmodel-edge:8080`). Anything else makes `guardrails.decide()` raise `ValidationError` before any request, without falling back to Aurora or applying `fail_mode`. The rest of the client (evaluations, credits, the CLI) is unaffected by a bad `edge_url`.

### `fail_mode` — what happens when both transports fail

When no decision endpoint can be reached, `fail_mode="closed"` (the default) raises `EdgeUnreachableError`. An Edge that answered without a usable decision (an HTTP error status, a redirect, or a malformed reply) raises `EdgeRefusedError` in both modes; the tables below list every case. Policy enforcement should fail safe: treat either exception as deny and refuse to proceed with the tool call.

`fail_mode="open"` swaps the exception for a synthetic `Decision(verdict="allow", rule_id="fail_open", stale=True)`, with `source` naming the transport that failed. The `stale=True` flag makes it distinguishable from a real allow in any downstream audit. Set this only when availability outranks correctness.

`fail_mode` covers **outages only**. When no Aurora decision is available, each Edge failure is handled like this:

| Edge failure | `fail_mode="closed"` | `fail_mode="open"` |
| --- | --- | --- |
| Connection refused, reset or closed without a reply; connect or read timeout; host or network unreachable; temporary DNS failure (`EAI_AGAIN`) | `EdgeUnreachableError` | `fail_open` allow |
| Edge answered with any status other than 2xx: 401 for a revoked credential, 403, 429, 5xx including Edge's own 503, a 3xx (redirects from Edge are not followed). Also when the connection drops while the body is read | `EdgeRefusedError` | `EdgeRefusedError` |
| Edge answered 2xx with a body that can't be read, isn't a JSON object, or has no valid `verdict` (`allow`, `deny`, `redact`, `audit`) | `EdgeRefusedError` | `EdgeRefusedError` |
| Host name does not exist (NXDOMAIN), TLS failure (including certificate verification), any unrecognized error | `EdgeUnreachableError` | `EdgeUnreachableError` |
| Unusable `edge_url`, an invalid header value, `args` that aren't valid JSON (a `datetime`, `NaN`, `Infinity`) | `ValidationError` | `ValidationError` |

An Edge that answered refused this call, so failing open would silently disable the guardrail. A mistyped host name or an intercepted TLS connection fails on every call and is not evidence of an outage. The Node SDK applies the same rule to Edge.

When Aurora is configured, any Edge failure except the `ValidationError` row falls back to Aurora, and Aurora's decision is returned. When Aurora fails too, or is the only transport:

| Aurora failure | `fail_mode="closed"` | `fail_mode="open"` |
| --- | --- | --- |
| Outage (as in the first Edge row), 5xx, or a 2xx body that can't be read or isn't JSON | `EdgeUnreachableError` | `fail_open` allow, unless Edge answered (then `EdgeRefusedError`) or failed without outage evidence (then `EdgeUnreachableError`) |
| NXDOMAIN, TLS failure, unrecognized error | `EdgeUnreachableError` | `EdgeUnreachableError` |
| 4xx, 429, or 2xx JSON that isn't an object | raises the internal transport error | same |

**Deployment notes:**

- **A proxy or load balancer in front of Edge** answers 502/503/504 when Edge is down. That is an answer, so `fail_mode="open"` raises `EdgeRefusedError` instead of allowing. `requests` honours `HTTP_PROXY`/`HTTPS_PROXY`; set `NO_PROXY` for the Edge host if Edge is on the same network.
- **A service-name `edge_url`** (`http://trustmodel-edge:8080` under Docker Compose) can stop resolving while the container restarts. That is NXDOMAIN, so `fail_mode="open"` raises `EdgeUnreachableError` for that window.
- **A TLS-inspecting corporate proxy in front of Aurora** fails certificate verification on every call: `requests` uses the `certifi` bundle, not the operating system's store. Set `REQUESTS_CA_BUNDLE` to a bundle that includes the proxy's CA.

Treat every exception from `decide()` as "do not run the tool call":

```python
from trustmodel import EdgeRefusedError, EdgeUnreachableError, TrustModelError

try:
    decision = client.guardrails.decide(tool="email.send", args=proposed_args,
                                        agent_id="my-agent")
except EdgeRefusedError as e:      # Edge answered; e.status_code may be None (see below)
    raise PolicyDenial(f"guardrail refused: {e}")
except EdgeUnreachableError:       # nothing reachable, and fail_mode did not apply
    raise PolicyDenial("guardrail unavailable")
except TrustModelError:            # configuration and OAuth errors
    raise PolicyDenial("guardrail error")
except Exception:                  # Aurora 4xx/429 surface as an internal transport error
    raise PolicyDenial("guardrail error")
```

`EdgeRefusedError.status_code` is the HTTP status Edge answered with. It is `None` when there is no usable status: a malformed 2xx reply, an error status that the client's retry adapter consumed and the SDK could not recover, or a refused OAuth token request. The exception message always says which (for example `Edge refused the decision (HTTP 401) and no Aurora fallback is configured`).

Edge and Aurora transport error messages never include a server reply body, a URL or a host name: they name the HTTP status, or the exception class and error code (for example `ConnectionRefusedError [ECONNREFUSED]`). Up to 200 bytes of the reply body are on `e.last_error.response_text` for debugging; treat that as server output and avoid logging it where it could contain request values. OAuth token errors are reported as before.

### The `Decision` shape

```python
@dataclass
class Decision:
    verdict: str                       # "allow" | "deny" | "redact"
    rule_id: str                       # rule that matched (or "")
    reason: str                        # human-readable reason
    redactions: list[str]              # JSON paths to redact when verdict=="redact"
    matched_framework_tags: list[str]  # compliance frameworks (Edge-only)
    latency_ms: float                  # server-reported evaluation latency
    policy_id: str | None
    policy_version: str | None         # Edge-only
    trust_score: int | None            # Aurora-only
    stale: bool                        # True only for stale-policy / fail-open fallback
    source: str                        # "edge" | "aurora"
    policy_action: str                 # "allow" | "deny" | "redact" | "audit"
    enforcement_mode: str | None       # "monitor", or None when not reported (Aurora-only)
    would_be_decision: str | None      # monitor mode: what the policy would have enforced
```

Enforce on `verdict` only. The last three fields are for reporting: `policy_action` is `"audit"` for a call that was allowed and recorded, and `enforcement_mode == "monitor"` means the policy was evaluated but not enforced, so the call was allowed and `would_be_decision` is the verdict it would have had. `None` means the reply didn't report a mode; it doesn't mean the policy was enforced.

The shape is identical regardless of which transport answered — `source` is informational, not branching.

### `decision.applied_args(args)`

A helper that returns a deep copy of `args` with `redactions` JSON paths set to `None`. Use after a `verdict == "redact"` decision to produce a tool-safe payload:

```python
decision.redactions == ["recipient.email", "body"]
decision.applied_args({"recipient": {"email": "x@y.z", "name": "Z"}, "body": "..."})
# {"recipient": {"email": None, "name": "Z"}, "body": None}
```

The original input is never mutated. Paths walk nested dicts, not lists. A path that isn't in `args` is never skipped silently (TRUS-2922):

- **From Edge** (or any decision whose `source` isn't `"aurora"`), `applied_args()` raises `ValidationError` and returns nothing. Edge names only arguments that are present, so a miss means the field couldn't be redacted. Don't run the tool.
- **From Aurora**, it returns the copy and logs one warning per call on the `trustmodel.models.guardrails` logger. A policy's redact path is sent even when the call has no such field, so a miss can be normal.

The error and the warning name the paths, never the argument values.

### Edge ↔ Aurora payload differences

The SDK normalizes both wire formats — callers don't need to know — but the table below documents what's sent on each side:

| SDK argument | Edge (`/v1/decide`) | Aurora (`/api/v1/guardrails/check`) |
| --- | --- | --- |
| `tool` | `tool` | `action_type` |
| `args` | `args` | `action_payload` |
| `subject` | `subject` | `subject_id` |
| `subject_attrs` | `subject_attrs` | *dropped* (Aurora doesn't accept) |
| `agent_id` | `agent_id` (optional) | `agent_id` (**required**) |
| `policy_name` | `policy_name`, only when passed (ignored by an Edge that serves a single policy) | `policy_name`, only when passed |

Leave `policy_name` out to use your organization's primary policy. Pass it only to evaluate a specific policy by name.

When `edge_url` is not configured and Aurora is the only path, a missing `agent_id` raises `ValidationError` at the SDK boundary so customers don't have to debug a 400 from the server.

### Edge authentication

Edge's `/v1/decide` accepts only a bearer JWT that the same Edge issued, from its token endpoint (`/v1/oauth/token`, also served at `/mcp/oauth/token`). Point the OAuth provider at Edge:

```python
from trustmodel import TrustModelClient
from trustmodel.oauth import OAuthClientCredentials, Scopes

edge_url = "http://trustmodel-edge:8080"
auth = OAuthClientCredentials(client_id="...", client_secret="...",
                              base_url=edge_url, scopes=[Scopes.GOVERN_ENFORCE])
client = TrustModelClient(auth=auth, edge_url=edge_url)
```

A bearer token goes only to the origin that issued it. The SDK sends the OAuth bearer to Edge only when the provider's `base_url` has the same scheme, host and port as `edge_url`. An Aurora-issued token, and the org API key, are never sent to Edge: Edge gets no `Authorization` header, answers 401, and the call falls back to Aurora when Aurora is configured. Aurora's `X-Organization-ID` header is never sent to Edge either; Edge takes its tenant from its own enrollment config.

With this setup and no `base_url`, the client's base URL is Edge itself, so the client is Edge-only: there is no Aurora fallback, an Edge refusal raises `EdgeRefusedError`, and an outage follows `fail_mode`. To keep an Aurora fallback, pass `base_url` with Aurora's URL. Aurora is never treated as being at Edge's origin. In the other direction, an Edge-issued token is never sent to Aurora: with `base_url=<Aurora>`, the fallback carries no bearer, and Aurora answers 401.

A failure to fetch the OAuth token follows the same rules as the decision request. If Edge's token endpoint is down, the call falls back to Aurora and then `fail_mode` applies. If Edge's token endpoint rejects the client, that is an Edge refusal. If Aurora's token endpoint rejects the client, `AuthenticationError` is raised.

The SDK uses a `RuntimeTransport` abstraction (see `trustmodel.endpoints._runtime_transport`) so other Edge auth (SVID, mTLS, service tokens) can be added without changing the public `client.guardrails.decide()` signature.

## AgentCert

AgentCert is TrustModel's Certificate Authority for AI agents — the "padlock for the agentic web". A certificate is minted off a completed evaluation run and binds the agent's identity, behavior, and liveness into a cryptographically verifiable, continuously-revalidated credential. Anyone can verify an agent via the public verify endpoint; a cert whose live TrustScore drifts (or which is revoked) stops verifying even though its signature is intact.

Issuing a cert is org-authenticated (any API key); verifying is public.

> ⚠️ **AgentCert ships in this package — `pip install trustmodel`.** Do not `pip install agentcert` or `npm i agentcert`: neither is ours. The npm one forwards to an unrelated assurance product (Witnora); the PyPI one is a different project.

### Issue and verify (SDK)

```python
import trustmodel

client = trustmodel.TrustModelClient(api_key="tm-...")

# Mint a cert for an agent off a completed evaluation run.
cert = client.agentcert.issue(
    ans_name="helpbot.cisco.com",       # Agent Naming Service binding
    evaluation_run_id=12345,            # source eval run (must belong to your org)
    subject_agent_id="helpbot",         # optional
    validity_days=90,                   # optional (1–825; default 90)
)
print(cert.id, cert.serial, cert.status)        # e.g. "...", "TM-2026-...", "active"
print(cert.validation_level)                    # "DV" (DV / OV / EV)
print(cert.trust_score_snapshot)                # 87.0  (0–100, same scale as overall_score)
print(cert.dimension_scores)                    # {"safety": 92.0, "fairness": 85.0, ...}
# cert.vc_jsonld holds the W3C Verifiable Credential; cert.x509_pem the X.509 PEM.

# Verify an agent (public — no auth required). Accepts an ANS name or agent id.
result = client.agentcert.verify("helpbot.cisco.com")
if result.verified:
    print("trusted — live score:", result.trust_score)
else:
    print("not trusted:", result.status, result.revocation_reason)
```

A **revoked** cert returns a normal result with `verified=False, status="revoked"`. A **missing** cert returns `found=False` (rather than raising), so verification is always a value check.

### Certify (issue + verify in one call)

```python
cert, verification = client.agentcert.certify(
    ans_name="helpbot.cisco.com",
    evaluation_run_id=12345,
)
print(cert.serial, "->", "VALID" if verification.verified else "INVALID")
```

### CLI

Installing the SDK also installs the `trustmodel` command:

```bash
export TRUSTMODEL_API_KEY=tm-...

# Mint a cert for an agent off an evaluation run, then verify it:
trustmodel certify helpbot.cisco.com --evaluation-run-id 12345

# Just verify an existing agent's cert (public):
trustmodel certify helpbot.cisco.com --verify-only
```

`certify` prints the certificate + verification as JSON and exits non-zero if the agent does not verify, so it drops cleanly into CI gates.

## Requirements

- Python 3.9 or higher
- `requests` >= 2.25.0
- `pydantic` >= 2.0.0
- `tqdm` >= 4.60.0

## Support

- 💬 [Support](mailto:info@predixtions.com)

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
