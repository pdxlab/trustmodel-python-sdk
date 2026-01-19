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

## Features

- 🚀 **Simple Interface**: Easy-to-use client for all TrustModel operations
- 🔒 **Secure**: API key authentication with built-in validation
- 🎯 **Type Safe**: Full type hints for excellent IDE support
- 🔄 **Reliable**: Automatic retries and comprehensive error handling
- 📊 **Comprehensive**: Support for all evaluation types and configurations
- 🌍 **Framework Agnostic**: Works with any Python framework or standalone scripts

## Installation

```bash
pip install trustmodel
```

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

# Wait for completion (optional)
completed_evaluation = client.evaluations.wait_for_completion(evaluation.id)
print(f"Overall score: {completed_evaluation.overall_score}")

# Check your credit balance
credits = client.credits.get_balance()
print(f"Credits remaining: {credits.credits_remaining}")
```

## Authentication

Get your API key from the [TrustModel Dashboard](https://app.trustmodel.ai/api-keys) and use it to initialize the client:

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

## Core Concepts

### Models

Discover and get information about available AI models:

```python
# List all available models
models, api_sources = client.models.list()

for model in models:
    print(f"Model: {model.name}")
    print(f"Vendor: {model.vendor_identifier}")
    print(f"Available via platform key: {model.available_via_trust_model_key}")
    print(f"Available via BYOK: {model.available_via_byok}")
    print("---")

# Get specific model
model = client.models.get("openai", "gpt-4")
print(f"Found model: {model.name}")
```

### Evaluations

Create and manage AI model evaluations:

#### Public Model Evaluation

```python
# Using TrustModel platform key (default)
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    categories=["safety", "bias"],
    application_type="chatbot",
    user_personas=["external-customer", "technical-user"]
)

# Using your own API key (BYOK)
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    api_key="sk-your-openai-key",
    categories=["safety", "bias"]
)
```

#### Custom Endpoint Evaluation

```python
# Evaluate your own model or custom endpoint
evaluation = client.evaluations.create_custom_endpoint(
    api_endpoint="https://api.yourcompany.com/v1",
    api_key="your-api-key",
    model_identifier="custom-model-v1",
    model_name="My Custom Model"
)
```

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

### Connection Validation

Test custom endpoints before evaluation:

```python
# Validate custom endpoint
result = client.config.validate_connection(
    api_endpoint="https://api.yourcompany.com/v1",
    api_key="your-api-key",
    model_identifier="custom-model"
)

if result["is_valid"]:
    print("✅ Connection successful!")
else:
    print(f"❌ Connection failed: {result['message']}")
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
    InsufficientCreditsError,
    RateLimitError,
    ValidationError,
    APIError
)

try:
    client = trustmodel.TrustModelClient(api_key="tm-invalid-key")
    evaluation = client.evaluations.create(
        model_identifier="gpt-4",
        vendor_identifier="openai"
    )
except AuthenticationError:
    print("Invalid API key")
except InsufficientCreditsError as e:
    print(f"Need {e.credits_required} credits, but only {e.credits_remaining} remaining")
except RateLimitError:
    print("Rate limit exceeded, please wait")
except ValidationError as e:
    print(f"Invalid input: {e}")
except APIError as e:
    print(f"API error: {e.message} (status: {e.status_code})")
```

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
# Custom base URL and timeouts
client = trustmodel.TrustModelClient(
    api_key="tm-your-key",
    base_url="https://api-staging.trustmodel.ai",  # Use staging environment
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

## Requirements

- Python 3.9 or higher
- `requests` >= 2.25.0
- `pydantic` >= 2.0.0

## Support

- 📚 [Documentation](https://docs.trustmodel.ai/sdk/python)
- 🐛 [Issues](https://github.com/trustmodel/trustmodel-python-sdk/issues)
- 💬 [Support](mailto:support@trustmodel.ai)

## License

This project is licensed under a proprietary license - see the [LICENSE](LICENSE) file for details.

**Important**: This SDK is provided exclusively for use with TrustModel's official API services. Modification, redistribution, or reverse engineering is prohibited.