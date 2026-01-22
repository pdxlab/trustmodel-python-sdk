# TrustModel Python SDK - Quickstart Guide

## Installation

```bash
pip install trustmodel
```

## Basic Setup

```python
import trustmodel

# Initialize with your API key
client = trustmodel.TrustModelClient(api_key="tm_your_api_key_here")
```

## Quick Examples

### 1. Check Available Models

```python
models, sources = client.models.list()
print(f"Found {len(models)} models")

for model in models[:3]:  # Show first 3
    print(f"- {model.name} ({model.vendor_identifier})")
    print(f"  Platform key: {'✅' if model.available_via_trust_model_key else '❌'}")
    print(f"  BYOK: {'✅' if model.available_via_byok else '❌'}")
```

### 2. Create Evaluation (Platform Key)

```python
# Evaluate using TrustModel's platform key
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    categories=["safety", "bias"]
)

print(f"Evaluation {evaluation.id} created with status: {evaluation.status}")
```

### 3. Create Evaluation (BYOK)

```python
# Evaluate using your own API key
evaluation = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    api_key="sk-your-openai-key",  # Your OpenAI key
    categories=["safety", "performance"]
)
```

### 4. Custom Endpoint Evaluation

```python
# Evaluate your custom model
evaluation = client.evaluations.create_custom_endpoint(
    api_endpoint="https://api.yourcompany.com/v1",
    api_key="your-api-key",
    model_identifier="custom-model-v1"
)
```

### 5. Monitor Progress

```python
# Check status
status = client.evaluations.get_status(evaluation.id)
print(f"Progress: {status['completion_percentage']}%")

# Get results after webhook notification
completed = client.evaluations.get(evaluation.id)
print(f"Final score: {completed.overall_score}")
```

### 6. Check Credits

```python
credits = client.credits.get_balance()
print(f"Credits remaining: {credits.credits_remaining}")
```

## Error Handling

```python
from trustmodel import InsufficientCreditsError, AuthenticationError

try:
    evaluation = client.evaluations.create(...)
except InsufficientCreditsError as e:
    print(f"Need {e.credits_required} credits, have {e.credits_remaining}")
except AuthenticationError:
    print("Invalid API key")
```

## Environment Variables

For production, use environment variables:

```bash
export TRUSTMODEL_API_KEY="tm_your_key_here"
export OPENAI_API_KEY="sk-your-openai-key"  # For BYOK
```

```python
import os
client = trustmodel.TrustModelClient(api_key=os.getenv("TRUSTMODEL_API_KEY"))
```

## Complete Example

```python
import os
import trustmodel
from trustmodel import InsufficientCreditsError

# Setup
client = trustmodel.TrustModelClient(api_key=os.getenv("TRUSTMODEL_API_KEY"))

# Check credits
credits = client.credits.get_balance()
print(f"Credits available: {credits.credits_remaining}")

# List models
models, _ = client.models.list()
gpt4_model = None
for model in models:
    if model.model_identifier == "gpt-4" and model.available_via_trust_model_key:
        gpt4_model = model
        break

if gpt4_model:
    try:
        # Create evaluation
        evaluation = client.evaluations.create(
            model_identifier="gpt-4",
            vendor_identifier="openai",
            categories=["safety", "bias"],
            application_type="chatbot",
            model_config_name="My GPT-4 Safety Evaluation"
        )

        print(f"✅ Evaluation {evaluation.id} created")
        print(f"Status: {evaluation.status}")

        # Get results after receiving webhook notification
        # result = client.evaluations.get(evaluation.id)
        # print(f"Score: {result.overall_score}")

    except InsufficientCreditsError as e:
        print(f"❌ Need {e.credits_required} credits")
else:
    print("❌ GPT-4 not available")
```

## Next Steps

- Read the full [README](README.md) for detailed documentation
- Check out [examples/](examples/) for more usage patterns
- See the [API documentation](https://docs.trustmodel.ai/sdk/python) for complete reference