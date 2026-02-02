# Rate Limiting

The TrustModel API implements per-API key rate limiting to ensure fair usage and prevent abuse. This guide explains how rate limiting works and how to handle rate-limited responses in your client code.

## Overview

- **Rate limits are per API key** - Each API key has its own independent rate limit counter
- **Hourly reset** - Limits reset every hour (UTC)
- **Plan-based limits** - Your subscription plan determines your rate limits
- **HTTP 429 response** - When you exceed the limit, you'll receive an HTTP 429 Too Many Requests response

## Plan-Based Limits

Rate limits vary by subscription plan:

| Plan       | Quota/Hour | Burst/Minute | Use Case |
|-----------|-----------|--------------|----------|
| Free      | 100       | 10           | Testing & development |
| Starter   | 1,000     | 50           | Small production apps |
| Pro       | 10,000    | 500          | Growing businesses |
| Enterprise| Unlimited | Unlimited    | Large-scale deployments |

**Note:** Limits are expressed in quota units. Different HTTP methods consume different amounts of quota (see below).

## Method-Based Quota Costs

Different request types consume different amounts of your quota:

| HTTP Method | Quota Cost | Reason |
|-----------|-----------|--------|
| GET       | 1         | Read-only, low server impact |
| POST      | 2         | Creates data, higher processing |
| PATCH     | 2         | Updates data, moderate processing |
| PUT       | 2         | Replaces data, moderate processing |
| DELETE    | 3         | Removes data, highest impact |
| HEAD      | 1         | Metadata only |
| OPTIONS   | 1         | No data transfer |

### Example Quota Consumption

**Free Plan (100 quota/hour):**
- 50 GET requests = 50 quota (50 × 1)
- 25 POST requests = 50 quota (25 × 2)
- Total: 100 quota used ✓

**vs. with different mix:**
- 60 GET requests = 60 quota (60 × 1)
- 15 DELETE requests = 45 quota (15 × 3)
- Total: 105 quota used ✗ (exceeds limit)

### Enterprise Plan

Enterprise plan customers enjoy equal pricing across all methods - each request costs 1 quota unit regardless of HTTP method.

## Rate Limit Headers

Every response includes rate limit information in HTTP headers:

```
X-RateLimit-Limit:     100          # Max requests per hour
X-RateLimit-Remaining: 42           # Requests remaining in current hour
X-RateLimit-Reset:     1706515200   # UNIX timestamp when limit resets
```

Example response headers:
```
HTTP/1.1 200 OK
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 99
X-RateLimit-Reset: 1706515200
Content-Type: application/json

{"credits": 45.5}
```

## Handling Rate Limits

### Python Example

#### Basic Handling

```python
from trustmodel import TrustModelClient
from requests.exceptions import HTTPError

client = TrustModelClient(api_key="tm-prod-xxx_yyy")

try:
    result = client.evaluations.create(
        model_identifier="gpt-4",
        vendor_identifier="openai",
        # ... other parameters
    )
except HTTPError as e:
    if e.response.status_code == 429:
        # Rate limited
        retry_after = int(e.response.headers.get('Retry-After', 60))
        print(f"Rate limited. Retry after {retry_after} seconds")
    else:
        raise
```

#### With Automatic Retry

```python
import time
from trustmodel import TrustModelClient
from requests.exceptions import HTTPError

def create_evaluation_with_retry(client, **kwargs):
    """Create evaluation with automatic retry on rate limit."""
    max_retries = 3
    retry_count = 0

    while retry_count < max_retries:
        try:
            return client.evaluations.create(**kwargs)
        except HTTPError as e:
            if e.response.status_code == 429:
                retry_after = int(e.response.headers.get('Retry-After', 60))
                retry_count += 1

                if retry_count >= max_retries:
                    raise

                print(f"Rate limited. Retrying in {retry_after} seconds...")
                time.sleep(retry_after)
            else:
                raise

client = TrustModelClient(api_key="tm-prod-xxx_yyy")
result = create_evaluation_with_retry(
    client,
    model_identifier="gpt-4",
    vendor_identifier="openai",
    # ... other parameters
)
```

#### Proactive Rate Limit Management

```python
from trustmodel import TrustModelClient

client = TrustModelClient(api_key="tm-prod-xxx_yyy")

# Check credit balance before making requests
response = client.credits.get()
remaining_credits = response.credits_remaining
requests_until_limit = response.x_rate_limit_remaining

if requests_until_limit < 10:
    print(f"Warning: Only {requests_until_limit} requests remaining in this hour")

# Make your request
result = client.evaluations.create(
    model_identifier="gpt-4",
    vendor_identifier="openai",
    # ... other parameters
)

# Access rate limit info from response headers
if hasattr(result, '_response'):
    remaining = result._response.headers.get('X-RateLimit-Remaining')
    print(f"Requests remaining: {remaining}")
```

## Error Response Format

When you exceed the rate limit, you'll receive an HTTP 429 response:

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

Response headers also include:
```
HTTP/1.1 429 Too Many Requests
Retry-After: 3600
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 0
X-RateLimit-Reset: 1706515200
```

## Best Practices

### 1. **Always Check Rate Limit Headers**

After each request, check the `X-RateLimit-Remaining` header to be aware of your quota:

```python
response = client.evaluations.create(...)
remaining = response.headers.get('X-RateLimit-Remaining')
limit = response.headers.get('X-RateLimit-Limit')
print(f"{remaining}/{limit} requests remaining")
```

### 2. **Implement Exponential Backoff**

When rate limited, wait before retrying. Use exponential backoff to avoid overwhelming the server:

```python
import time

def request_with_backoff(client, **kwargs):
    """Request with exponential backoff on rate limit."""
    base_wait = 1  # seconds
    max_retries = 5

    for attempt in range(max_retries):
        try:
            return client.evaluations.create(**kwargs)
        except HTTPError as e:
            if e.response.status_code != 429:
                raise

            if attempt == max_retries - 1:
                raise

            wait_time = base_wait * (2 ** attempt)
            print(f"Rate limited. Waiting {wait_time}s before retry...")
            time.sleep(wait_time)
```

### 3. **Monitor Rate Limit Usage Over Time**

Track your rate limit usage to identify patterns and plan accordingly:

```python
import json
from datetime import datetime

def log_rate_limit_status(client, operation):
    """Log current rate limit status."""
    response = client.credits.get()

    log_entry = {
        "timestamp": datetime.now().isoformat(),
        "operation": operation,
        "requests_remaining": response.headers.get('X-RateLimit-Remaining'),
        "limit": response.headers.get('X-RateLimit-Limit'),
        "reset_time": response.headers.get('X-RateLimit-Reset'),
    }

    with open('rate_limit_log.jsonl', 'a') as f:
        f.write(json.dumps(log_entry) + '\n')
```

### 4. **Batch Operations When Possible**

Instead of making many small requests, batch your operations to stay under the rate limit:

```python
# Less efficient - 10 individual requests
for model_id in model_ids:
    client.evaluations.create(model_identifier=model_id, ...)

# More efficient - 1 batch request
# (if your use case supports it)
client.batch_jobs.create(
    batch_type="model_evaluation",
    models=[{"model_identifier": m} for m in model_ids],
    test_set_id="...",
)
```

### 5. **Use Bulk/Batch APIs for High Volume**

If you're running bulk evaluations, use the Batch Jobs API instead of individual evaluation requests:

```python
# Create a batch job for multiple models
batch = client.batch_jobs.create(
    batch_type="model_score_comparison",
    test_set_id="test-set-123",
    models=[
        {"model_id": 1, "categories": ["safety", "bias"]},
        {"model_id": 2, "categories": ["safety", "bias"]},
    ]
)

print(f"Batch job {batch.id} created")
```

### 6. **Upgrade Your Plan When Needed**

If you're consistently hitting rate limits, upgrade to a higher-tier plan:

- **Free → Starter**: 10x more requests (100 → 1,000 per hour)
- **Starter → Pro**: 10x more requests (1,000 → 10,000 per hour)
- **Pro → Enterprise**: Unlimited requests (custom SLA)

## Upgrade Path

To upgrade your subscription plan:

1. Log in to your TrustModel account
2. Go to **Settings → Billing → Subscription Plans**
3. Select your desired plan
4. Update your payment method (if needed)
5. Confirm the upgrade

Your new rate limits take effect immediately after upgrade.

## Support

If you have questions about rate limiting or need a higher limit, contact support:

- **Email**: support@trustmodel.ai
- **Status Page**: https://status.trustmodel.ai/
- **Rate Limit Documentation**: https://docs.trustmodel.ai/rate-limiting

## FAQ

### Q: Why am I getting rate limited?

A: You've exceeded the hourly request limit for your API key's subscription plan. Check the `X-RateLimit-Remaining` header to monitor your quota.

### Q: When does the rate limit reset?

A: Rate limits reset every hour. The exact reset time is provided in the `X-RateLimit-Reset` header (UNIX timestamp).

### Q: Can I get a temporary rate limit increase?

A: Contact our support team at support@trustmodel.ai with details about your use case and traffic patterns.

### Q: How do I calculate my rate limit consumption?

A: Each API request counts as 1 against your hourly limit, regardless of response status. Use the `X-RateLimit-Remaining` header to track your consumption.

### Q: What's the difference between burst and sustained limits?

A: Sustained limit is the average rate per hour (e.g., 100/hour = ~1.67 per minute). Burst allowance lets you exceed this briefly (e.g., 10 in a single minute) as long as the hourly total doesn't exceed the limit.

### Q: Do failed requests count against the limit?

A: Yes, all requests (including failed ones) count toward your rate limit. Only rate-limited (429) responses don't increment the counter.
