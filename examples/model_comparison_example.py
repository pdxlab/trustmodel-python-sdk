"""
Model Comparison Example
========================

This example demonstrates how to use the TrustModel SDK to compare
multiple AI models in parallel using batch jobs with webhook notifications.

Features:
- Create a model comparison batch job
- Configure webhooks to receive notifications
- Monitor batch progress
- Process comparison results
"""

import time
import hmac
import hashlib
import json
from trustmodel import TrustModelClient
from trustmodel.models.batch_job import BatchJobCreate


def example_basic_comparison():
    """
    Basic example: Create a model comparison batch job without webhooks.
    """
    print("=" * 80)
    print("EXAMPLE 1: Basic Model Comparison (No Webhooks)")
    print("=" * 80)

    # Initialize client
    client = TrustModelClient(api_key="tm-your-api-key-here")

    # Create comparison batch with 2 models
    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="GPT-4 vs Claude 3 Comparison",
        description="Comprehensive comparison between GPT-4 and Claude 3 Opus",
        model_ids=[
            "openai/gpt-4",
            "anthropic/claude-3-opus",
        ],
        evaluation_config={
            "type": "comprehensive",
            "test_count": 100,
        }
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
    """
    print("=" * 80)
    print("EXAMPLE 2: Model Comparison with Polling")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    # Create batch
    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="Multi-Model Comparison",
        description="Comparing 3 models",
        model_ids=[
            "openai/gpt-4",
            "anthropic/claude-3-opus",
            "google/gemini-pro",
        ],
        evaluation_config={
            "type": "comprehensive",
        }
    )

    print(f"✓ Batch created: {comparison.id}")
    print(f"  Status: {comparison.status}")
    print()

    # Poll for completion
    print("Monitoring progress...")
    max_wait = 300  # 5 minutes
    start_time = time.time()

    while True:
        batch = client.batch_jobs.get(comparison.id)

        print(
            f"  Progress: {batch.completion_percentage}% "
            f"({batch.completed_models + batch.failed_models}/{batch.total_models} complete)"
        )

        if batch.status in ["completed", "partially_completed", "failed"]:
            print(f"✓ Batch completed with status: {batch.status}")
            break

        elapsed = time.time() - start_time
        if elapsed > max_wait:
            print(f"⚠ Timeout after {max_wait}s")
            break

        time.sleep(5)  # Poll every 5 seconds

    print()

    # Print results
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

    Note: This example shows the SDK side. The gateway handles webhook
    triggering automatically when batch completes.
    """
    print("=" * 80)
    print("EXAMPLE 3: Model Comparison with Webhook Notifications")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    # Step 1: Configure webhooks (would be done via account settings or API)
    # In a real scenario, the user would configure webhooks like this:
    print("Step 1: Configure webhook endpoints")
    print("  (In a real app, configure via account settings or webhooks API)")
    print()

    # Step 2: Create batch job
    print("Step 2: Create comparison batch")
    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="Production Model Comparison",
        description="Evaluating new models for production",
        model_ids=[
            "openai/gpt-4",
            "anthropic/claude-3-opus",
            "meta/llama-2-70b",
        ],
        evaluation_config={
            "type": "production-grade",
            "test_count": 500,
        }
    )

    print(f"✓ Batch created: {comparison.id}")
    print(f"  When complete, webhook will be triggered with results")
    print()

    # Step 3: Implement webhook receiver (on user's side)
    print("Step 3: Webhook receiver setup")
    print("""
    # On your application:
    @app.route('/webhooks/model-comparison', methods=['POST'])
    def handle_comparison_webhook():
        # Verify signature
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

        # Process notification
        event = json.loads(payload)
        event_type = event['event_type']

        if event_type == 'sdk_report_model_comparison_completed':
            batch_results = event
            print(f"Comparison complete: {batch_results['name']}")
            print(f"Winner: {batch_results['cross_model_summary']['top_model']['model_name']}")
            # Store results, notify user, etc.

        elif event_type == 'sdk_report_model_comparison_failed':
            print(f"Comparison failed: {event['error_message']}")
            # Handle failure

        return {'success': True}, 200
    """)
    print()

    return comparison


def example_process_comparison_results():
    """
    Example: Process and analyze comparison results.
    """
    print("=" * 80)
    print("EXAMPLE 4: Processing Comparison Results")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    # Create and wait for batch (simplified)
    comparison = client.batch_jobs.create(
        batch_type="model_score_comparison",
        name="Result Processing Demo",
        model_ids=[
            "openai/gpt-4",
            "anthropic/claude-3-opus",
        ],
        evaluation_config={"type": "comprehensive"}
    )

    print(f"Batch: {comparison.id}")
    print()

    # Process results
    print("Analyzing results...")
    print()

    if comparison.per_model_results:
        print("Per-Model Results:")
        for model_id, result in comparison.per_model_results.items():
            if 'overall_score' in result:
                print(f"  {result['model_name']} ({result['vendor']})")
                print(f"    Score: {result['overall_score']:.2f}")
                if 'scores' in result:
                    for category, score in result['scores'].items():
                        print(f"      {category}: {score:.2f}")
            else:
                print(f"  {result['model_name']}: FAILED")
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
