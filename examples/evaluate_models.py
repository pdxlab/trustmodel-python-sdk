"""
Model Evaluation Example
========================

This example demonstrates how to use the TrustModel SDK to evaluate
multiple AI models in batch using the refactored API with explicit
vendor_identifier and model_identifier.

Features:
- Create a batch evaluation job with new API format
- Monitor batch progress with polling
- Process evaluation results (per-model and cross-model analysis)
- Support for optional evaluation categories
- Support for BYOK (Bring Your Own Key) evaluations
"""

import time
from trustmodel import TrustModelClient


def example_basic_evaluation():
    """
    Basic example: Create a batch evaluation job.
    Uses the refactored API with vendor_identifier and model_identifier.
    """
    print("=" * 80)
    print("EXAMPLE 1: Basic Model Evaluation")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    batch = client.batch_jobs.create(
        batch_type="model_evaluation",
        name="Basic Model Evaluation",
        description="Evaluating multiple models with refactored API",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
        ],
        evaluation_config={"type": "comprehensive"}
    )

    print(f"✓ Batch created: {batch.id}")
    print(f"  Name: {batch.name}")
    print(f"  Status: {batch.status}")
    print(f"  Total Models: {batch.total_models}")
    print(f"  Batch Type: {batch.batch_type}")
    print()

    return batch


def example_evaluation_with_categories():
    """
    Example: Create evaluation with specific categories.
    Allows granular control over evaluation dimensions.
    """
    print("=" * 80)
    print("EXAMPLE 2: Evaluation with Specific Categories")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    batch = client.batch_jobs.create(
        batch_type="model_evaluation",
        name="Category-Specific Evaluation",
        description="Evaluating models on specific categories",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
            {"vendor_identifier": "mistralai", "model_identifier": "ministral-8b-2512"},
        ],
        evaluation_config={"type": "comprehensive"},
        categories=["accuracy", "latency", "cost"],
    )

    print(f"✓ Batch created: {batch.id}")
    print(f"  Categories: accuracy, latency, cost")
    print(f"  Models: {batch.total_models}")
    print()

    return batch


def example_evaluation_with_polling():
    """
    Example: Create evaluation and poll for results.
    Demonstrates progress monitoring with 5-second polling intervals.
    """
    print("=" * 80)
    print("EXAMPLE 3: Evaluation with Polling")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    batch = client.batch_jobs.create(
        batch_type="model_evaluation",
        name="Polling Evaluation Demo",
        description="Testing batch evaluation with polling",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
        ],
        evaluation_config={"type": "comprehensive"},
    )

    print(f"✓ Batch created: {batch.id}")
    print(f"  Status: {batch.status}")
    print()

    print("Monitoring progress...")
    max_attempts = 120
    for attempt in range(max_attempts):
        batch = client.batch_jobs.get(batch.id)

        progress = batch.completion_percentage
        completed = batch.completed_models
        total = batch.total_models
        status = batch.status

        print(
            f"[{attempt:3d}] Progress: {progress:3d}% | {completed}/{total} models | Status: {status}"
        )

        if status in ["completed", "partially_completed", "failed"]:
            print(f"✓ Batch finished with status: {status}")
            break

        time.sleep(5)

    print()

    if batch.cross_model_summary:
        print("Evaluation Summary:")
        summary = batch.cross_model_summary
        if "top_model" in summary and summary["top_model"]:
            print(f"  Top Performer: {summary['top_model'].get('model_name')}")
        if "average_score" in summary:
            print(f"  Average Score: {summary['average_score']:.2f}")
    print()

    return batch


def example_byok_evaluation():
    """
    Example: Bring Your Own Key (BYOK) evaluation.
    Allows using customer's own API keys for model evaluation.
    """
    print("=" * 80)
    print("EXAMPLE 4: BYOK (Bring Your Own Key) Evaluation")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    print("Creating evaluation with customer API key...")
    print("  (Using sk-xxxx-yyyy for customer's own API key)")
    print()

    batch = client.batch_jobs.create(
        batch_type="model_evaluation",
        name="BYOK Evaluation",
        description="Evaluating models with customer's own API keys",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
        ],
        evaluation_config={"type": "comprehensive"},
        api_key="sk-your-customer-api-key-here",
    )

    print(f"✓ Batch created: {batch.id}")
    print(f"  Using customer's API key for model evaluation")
    print(f"  Credits will be charged to customer's account")
    print()

    return batch


def example_process_evaluation_results():
    """
    Example: Process and analyze evaluation results.
    Demonstrates result processing for per-model and cross-model analysis.
    """
    print("=" * 80)
    print("EXAMPLE 5: Processing Evaluation Results")
    print("=" * 80)

    client = TrustModelClient(api_key="tm-your-api-key-here")

    batch = client.batch_jobs.create(
        batch_type="model_evaluation",
        name="Result Processing Demo",
        models=[
            {"vendor_identifier": "openai", "model_identifier": "gpt-5.2"},
            {"vendor_identifier": "anthropic", "model_identifier": "claude-haiku-4-5"},
        ],
        evaluation_config={"type": "comprehensive"},
        categories=["accuracy", "latency"],
    )

    print(f"Batch: {batch.id}")
    print()

    print("Batch Information:")
    print(f"  Status: {batch.status}")
    print(f"  Completion: {batch.completion_percentage}%")
    print(f"  Completed Models: {batch.completed_models}/{batch.total_models}")
    print(f"  Failed Models: {batch.failed_models}")
    print()

    if batch.per_model_results:
        print("Per-Model Results:")
        for model_id, result in batch.per_model_results.items():
            print(f"\nModel {model_id}:")
            if "overall_score" in result:
                print(f"  ✓ Status: SUCCESS")
                print(f"  Overall Score: {result['overall_score']}")
                print(f"  Vendor: {result.get('vendor', 'N/A')}")
                if "completed_at" in result:
                    print(f"  Completed At: {result['completed_at']}")
                if "scores" in result and result["scores"]:
                    print(f"  Category Scores:")
                    for category, score in result["scores"].items():
                        print(f"    - {category}: {score}")
            else:
                print(f"  ✗ Status: FAILED")
                print(f"  Error: {result.get('error_message', 'Unknown error')}")
                if "error_code" in result:
                    print(f"  Error Code: {result['error_code']}")
        print()

    if batch.cross_model_summary:
        print("Cross-Model Summary:")
        summary = batch.cross_model_summary

        if "top_model" in summary and summary["top_model"]:
            top = summary["top_model"]
            print(f"  🏆 Top Performer:")
            print(f"    Model ID: {top.get('model_id')}")
            print(f"    Model Name: {top.get('model_name')}")
            print(f"    Score: {top.get('score')}")

        if "bottom_model" in summary and summary["bottom_model"]:
            bottom = summary["bottom_model"]
            print(f"  📊 Lowest Score:")
            print(f"    Model ID: {bottom.get('model_id')}")
            print(f"    Model Name: {bottom.get('model_name')}")
            print(f"    Score: {bottom.get('score')}")

        if "average_score" in summary:
            print(f"  📈 Average Score: {summary['average_score']:.2f}")

        if "score_range" in summary:
            sr = summary["score_range"]
            print(f"  📉 Score Range: {sr.get('min'):.2f} - {sr.get('max'):.2f}")

    print()

    return batch


def example_migration_guide():
    """
    Example: API Migration Guide from old to new format.
    Shows the differences between deprecated and refactored API.
    """
    print("=" * 80)
    print("EXAMPLE 6: API Migration Guide")
    print("=" * 80)

    print("\nOld API (DEPRECATED):")
    print("-" * 80)
    print("""
    batch = client.batch_jobs.create(
        batch_type="model_evaluation",
        model_ids=['model-1', 'model-2'],  # ✗ No longer works
        ...
    )
    """)

    print("\nNew API (REQUIRED):")
    print("-" * 80)
    print("""
    batch = client.batch_jobs.create(
        batch_type="model_evaluation",
        models=[
            {'vendor_identifier': 'openai', 'model_identifier': 'gpt-5.2'},
            {'vendor_identifier': 'anthropic', 'model_identifier': 'claude-haiku-4-5'},
        ],
        categories=['accuracy', 'latency'],      # Optional
        api_key='sk-your-key',                   # Optional BYOK
        evaluation_config={'type': 'comprehensive'},
        ...
    )
    """)

    print("\nKey Changes:")
    print("-" * 80)
    print("  ✓ Explicit vendor_identifier required")
    print("  ✓ Explicit model_identifier required")
    print("  ✓ Immediate validation (errors returned instantly)")
    print("  ✓ Per-model tracking via ReportEvaluationRun")
    print("  ✓ Credits consumed immediately (not deferred)")
    print("  ✓ Categories can be specified for granular control")
    print("  ✓ Optional BYOK support for customer API keys")
    print()


def main():
    """Run all examples."""
    print()
    print("TrustModel SDK - Model Evaluation Examples")
    print("=" * 80)
    print()

    try:
        # Example 1: Basic evaluation
        # example_basic_evaluation()

        # Example 2: With categories
        # example_evaluation_with_categories()

        # Example 3: With polling
        # example_evaluation_with_polling()

        # Example 4: BYOK evaluation
        # example_byok_evaluation()

        # Example 5: Process results
        # example_process_evaluation_results()

        # Example 6: Migration guide
        example_migration_guide()

        print("=" * 80)
        print("Examples complete!")
        print()
        print("Quick Start Guide:")
        print("  1. Get API key from account settings")
        print("  2. Create evaluation: client.batch_jobs.create(batch_type='model_evaluation', ...)")
        print("  3. Monitor progress: client.batch_jobs.get(batch_id)")
        print("  4. Process results when batch completes")
        print("  5. For BYOK: pass api_key parameter with customer's API key")
        print()

    except Exception as e:
        print(f"Error running examples: {e}")
        import traceback

        traceback.print_exc()


if __name__ == "__main__":
    main()
