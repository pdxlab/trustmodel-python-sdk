"""
Model Comparison Example
========================

This example demonstrates how to use the TrustModel SDK to compare
multiple AI models in parallel using batch jobs with webhook notifications.

Features:
- Create a model comparison batch job with new API format
- Configure webhooks to receive notifications
- Monitor batch progress with polling
- Process comparison results (per-model and cross-model analysis)
"""

import time
from trustmodel import TrustModelClient


def example_basic_comparison():
    """
    Basic example: Create a model comparison batch job without webhooks.
    Uses the refactored API with vendor_identifier and model_identifier.
    """
    print("=" * 80)
    print("EXAMPLE 1: Basic Model Comparison (No Webhooks)")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="GPT-5.2 vs Claude Comparison",
        description="Comprehensive comparison between GPT-5.2 and Claude models",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
        ],
        evaluation_config={"type": "comprehensive"}
    )

    print(f"✓ Batch created: {comparison.id}")
    print(f"  Name: {comparison.name}")
    print(f"  Status: {comparison.status}")
    print(f"  Models: {comparison.total_models}")
    print()

    return comparison


def example_comparison_with_polling():
    """
    Example: Create comparison and poll for results.
    Demonstrates progress monitoring with 30-second polling intervals.
    """
    print("=" * 80)
    print("EXAMPLE 2: Model Comparison with Polling")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="Multi-Model Comparison",
        description="Comparing 3 models with polling",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
            {"vendor_identifier": "mistralai", "model_identifier": "ministral-8b-2512"},
        ],
        evaluation_config={
            "type": "comprehensive",
        }
    )

    print(f"✓ Batch created: {comparison.id}")
    print(f"  Status: {comparison.status}")
    print()

    print("Monitoring progress...")
    max_attempts = 120
    for attempt in range(max_attempts):
        batch = client.batch_jobs.get(comparison.id)

        pct = batch.completion_percentage
        done = batch.completed_models
        total = batch.total_models
        status = batch.status

        print(f"[{attempt:3d}] {pct:3d}% | {done}/{total} models | {status}")

        if status in ["completed", "partially_completed", "failed"]:
            print(f"✓ Batch completed with status: {status}")
            break

        time.sleep(30)

    print()

    if batch.cross_model_summary:
        print("Comparison Results:")
        print(f"  Top Model: {batch.cross_model_summary.get('top_model', {}).get('model_name')}")
        print(f"  Average Score: {batch.cross_model_summary.get('average_score'):.2f}")
        print(f"  Score Range: {batch.cross_model_summary.get('score_range', {})}")
    print()

    return batch


def example_comparison_with_webhooks():
    """
    Example: Create comparison with webhook configuration for notifications.

    Webhooks are configured at the account level. The gateway automatically
    triggers webhooks when batch completes with sdk_report_model_comparison_completed
    or sdk_report_model_comparison_failed events.
    """
    print("=" * 80)
    print("EXAMPLE 3: Model Comparison with Webhook Notifications")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    print("Step 1: Configure webhook endpoints")
    print("  (Configure via account settings or webhooks API)")
    print()

    print("Step 2: Create comparison batch")
    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="Production Model Comparison",
        description="Evaluating new models for production",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
            {"vendor_identifier": "mistralai", "model_identifier": "ministral-8b-2512"},
        ],
        evaluation_config={"type": "comprehensive"}
    )

    print(f"✓ Batch created: {comparison.id}")
    print(f"  When complete, webhook will be triggered with results")
    print()

    print("Step 3: Webhook receiver setup")
    print("""
    # On your application:
    @app.route('/webhooks/model-comparison', methods=['POST'])
    def handle_comparison_webhook():
        signature = request.headers.get('X-Webhook-Signature')
        payload = request.get_data()

        secret = 'your-webhook-secret'
        expected_sig = hmac.new(
            secret.encode(),
            payload,
            hashlib.sha256
        ).hexdigest()

        if signature != expected_sig:
            return {'error': 'Invalid signature'}, 401

        event = json.loads(payload)
        event_type = event['event_type']

        if event_type == 'sdk_report_model_comparison_completed':
            batch_results = event
            print(f"Comparison complete: {batch_results['name']}")
            print(f"Winner: {batch_results['cross_model_summary']['top_model']['model_name']}")

        elif event_type == 'sdk_report_model_comparison_failed':
            print(f"Comparison failed: {event['error_message']}")

        return {'success': True}, 200
    """)
    print()

    return comparison


def example_process_comparison_results():
    """
    Example: Process and analyze comparison results.
    Demonstrates result processing for both per-model and cross-model analysis.
    """
    print("=" * 80)
    print("EXAMPLE 4: Processing Comparison Results")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="Result Processing Demo",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
        ],
        evaluation_config={"type": "comprehensive"}
    )

    print(f"Batch: {comparison.id}")
    print()

    print("Analyzing results...")
    print()

    if comparison.per_model_results:
        print("Per-Model Results:")
        for model_id, result in comparison.per_model_results.items():
            if 'overall_score' in result:
                print(f"  {result.get('model_name', model_id)} ({result.get('vendor', 'N/A')})")
                print(f"    Score: {result['overall_score']:.2f}")
                if 'scores' in result:
                    for category, score in result['scores'].items():
                        print(f"      {category}: {score:.2f}")
            else:
                print(f"  {result.get('model_name', model_id)}: FAILED")
                if 'error_message' in result:
                    print(f"    Error: {result['error_message']}")
        print()

    if comparison.cross_model_summary:
        summary = comparison.cross_model_summary
        print("Cross-Model Summary:")
        print(f"  Top Performer: {summary.get('top_model', {}).get('model_name')}")
        print(f"  Average Score: {summary.get('average_score', 0):.2f}")

        score_range = summary.get('score_range', {})
        print(f"  Score Range: {score_range.get('min', 0):.2f} - {score_range.get('max', 0):.2f}")

        if 'all_scores_sorted' in summary:
            print("  Ranking:")
            for i, result in enumerate(summary['all_scores_sorted'], 1):
                print(f"    {i}. {result['model_name']}: {result['score']:.2f}")
        print()

    return comparison


def example_filter_batches():
    """
    Example: Filter and search comparison batches.
    """
    print("=" * 80)
    print("EXAMPLE 5: Filtering Batch Jobs")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    # Get completed comparisons
    print("Getting completed comparison batches...")
    completed = client.batch_jobs.list_by_status("completed")
    print(f"  Found: {completed['count']} completed batches")
    print()

    # Get by type
    print("Getting all model_score_comparison batches...")
    comparisons = client.batch_jobs.list_by_type("model_score_comparison")
    print(f"  Found: {comparisons['count']} comparison batches")
    print()

    # List with limit
    print("Latest 5 batches:")
    batches = client.batch_jobs.list(limit=5)
    for batch in batches['results']:
        print(f"  {batch['name']}: {batch['status']} ({batch['completion_percentage']}%)")
    print()


def example_webhook_receiver_implementation():
    """
    Complete example of webhook receiver implementation.
    This would run on the user's application server.
    """
    print("=" * 80)
    print("EXAMPLE 6: Webhook Receiver Implementation")
    print("=" * 80)

    example_code = '''
"""
Flask webhook receiver for model comparison notifications.
"""

import hmac
import hashlib
import json
from flask import Flask, request

app = Flask(__name__)

# Secret configured in TrustModel account settings
WEBHOOK_SECRET = "your-webhook-secret-from-trustmodel"


def verify_signature(payload, signature):
    """Verify HMAC-SHA256 signature."""
    expected = hmac.new(
        WEBHOOK_SECRET.encode(),
        payload,
        hashlib.sha256
    ).hexdigest()
    return signature == expected


@app.route('/webhooks/comparison', methods=['POST'])
def handle_comparison_webhook():
    """
    Handle model comparison completion/failure webhooks.
    """
    # Verify signature
    signature = request.headers.get('X-Webhook-Signature')
    payload = request.get_data()

    if not signature or not verify_signature(payload, signature):
        return {'error': 'Invalid signature'}, 401

    # Parse event
    event = json.loads(payload)
    event_type = event['event_type']
    batch_id = event['batch_job_id']

    print(f"Received webhook: {event_type} for batch {batch_id}")

    try:
        if event_type == 'sdk_report_model_comparison_completed':
            handle_comparison_completed(event)
        elif event_type == 'sdk_report_model_comparison_failed':
            handle_comparison_failed(event)

        return {'success': True}, 200

    except Exception as e:
        print(f"Error processing webhook: {e}")
        return {'error': 'Processing failed'}, 500


def handle_comparison_completed(event):
    """
    Process completed model comparison.

    Event contains:
    - batch_job_id: Batch ID
    - total_models: Number of models evaluated
    - completed_models: Number completed successfully
    - failed_models: Number that failed
    - completion_percentage: 0-100
    - status: "completed" or "partially_completed"
    - per_model_results: Detailed scores for each model
    - cross_model_summary: Comparative analysis
    - completed_at: ISO timestamp
    """
    batch_id = event['batch_job_id']
    name = event['name']

    print(f"Processing completed comparison: {name}")

    # Extract results
    summary = event['cross_model_summary']
    top_model = summary.get('top_model', {})
    average_score = summary.get('average_score', 0)

    print(f"  Winner: {top_model.get('model_name')} ({top_model.get('score'):.2f})")
    print(f"  Average: {average_score:.2f}")

    # Store in database
    comparison_result = {
        'batch_id': batch_id,
        'name': name,
        'status': 'completed',
        'total_models': event['total_models'],
        'results': event['per_model_results'],
        'summary': event['cross_model_summary'],
        'completed_at': event['completed_at'],
    }
    # db.comparisons.insert_one(comparison_result)

    # Send notification to user
    # notify_user(f"Model comparison completed: {top_model['model_name']} won!")

    # Update UI or trigger downstream processes
    # publish_event('comparison_complete', comparison_result)


def handle_comparison_failed(event):
    """
    Process failed model comparison.

    Event contains:
    - batch_job_id: Batch ID
    - total_models: Number of models that were evaluated
    - failed_models: Number that failed
    - status: "failed"
    - error_message: Why it failed
    - failed_at: ISO timestamp
    """
    batch_id = event['batch_job_id']
    error = event['error_message']

    print(f"Comparison failed: {error}")

    # Store failure
    failure_record = {
        'batch_id': batch_id,
        'status': 'failed',
        'error': error,
        'failed_at': event['failed_at'],
    }
    # db.failed_comparisons.insert_one(failure_record)

    # Notify user
    # notify_user(f"Model comparison failed: {error}")

    # Retry or escalate
    # if should_retry(batch_id):
    #     retry_batch(batch_id)


if __name__ == '__main__':
    app.run(port=5000)
'''

    print(example_code)
    print()


def main():
    """Run all examples."""
    print()
    print("TrustModel SDK - Model Comparison Examples")
    print("=" * 80)
    print()

    # Note: These examples assume a real API key and configured models
    # In practice, you'd need:
    # 1. A valid TrustModel API key
    # 2. Configured model vendors and models
    # 3. For webhook examples: Webhook endpoints configured in TrustModel

    try:
        # Example 1: Basic comparison
        # example_basic_comparison()

        # Example 2: With polling
        # example_comparison_with_polling()

        # Example 3: With webhooks
        # example_comparison_with_webhooks()

        # Example 4: Process results
        # example_process_comparison_results()

        # Example 5: Filter batches
        # example_filter_batches()

        # Example 6: Webhook receiver
        example_webhook_receiver_implementation()

        print("=" * 80)
        print("Examples complete!")
        print()
        print("Quick Start Guide:")
        print("  1. Get API key from account settings")
        print("  2. Create comparison: client.batch_jobs.create(...)")
        print("  3. Monitor progress: client.batch_jobs.get(batch_id)")
        print("  4. Configure webhooks for automatic notifications")
        print("  5. Process results when webhook received")
        print()

    except Exception as e:
        print(f"Error running examples: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
