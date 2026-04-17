"""
Agentic trace evaluation example for the TrustModel Python SDK.

This example demonstrates how to:
1. Check pricing for agentic evaluations
2. Upload and evaluate an agent execution trace
3. List agentic evaluations
4. Retrieve detailed evaluation results
"""

import os
import sys

import trustmodel
from trustmodel import (
    AuthenticationError,
    InsufficientCreditsError,
    ValidationError,
)


def main():
    """
    Demonstrate the agentic trace evaluation workflow.
    """
    # Initialize client
    api_key = os.getenv("TRUSTMODEL_API_KEY", "tm-your-api-key-here")

    try:
        client = trustmodel.TrustModelClient(api_key=api_key)
        print("Client initialized successfully")
    except (AuthenticationError, ValidationError) as e:
        print(f"Failed to initialize client: {e}")
        return

    # 1. Check pricing
    try:
        pricing = client.agentic.get_pricing()
        print(f"\nAgentic Evaluation Pricing:")
        print(f"  Product:  {pricing.product_name}")
        print(f"  Credits:  {pricing.credits_required}")
        print(f"  Price:    {pricing.display_amount} {pricing.currency}")
    except Exception as e:
        print(f"Error fetching pricing: {e}")
        return

    # 2. Evaluate an agent trace
    trace_file = os.getenv("AGENT_TRACE_FILE", "traces/agent_run.json")

    if not os.path.isfile(trace_file):
        print(f"\nSkipping evaluation: trace file not found at '{trace_file}'")
        print("  Set AGENT_TRACE_FILE env var to point to a valid .json or .jsonl trace.")
    else:
        try:
            print(f"\nEvaluating trace: {trace_file}")
            result = client.agentic.evaluate(
                file_path=trace_file,
                goal="Book a round-trip flight from NYC to SF under $500",
                name="Flight Booking Agent - Integration Test",
                agent_framework="langchain",
                agent_model="gpt-4",
                expected_outcome="Flight booked successfully within budget",
                actual_outcome="Flight booked for $350 round-trip",
                goal_achieved=True,
            )

            print(f"  Evaluation created!")
            print(f"  Run ID:  {result.evaluation_run_id}")
            print(f"  Status:  {result.status}")
            print(f"  Message: {result.message}")

        except ValidationError as e:
            print(f"  Validation error: {e}")
        except InsufficientCreditsError as e:
            print(f"  Insufficient credits: need {e.credits_required}, have {e.credits_remaining}")
        except Exception as e:
            print(f"  Error: {e}")

    # 3. List all agentic evaluations
    try:
        evaluations = client.agentic.list()
        print(f"\nAgentic Evaluations ({len(evaluations)} total):")
        for ev in evaluations[:5]:
            score_str = f"{ev.overall_score:.1f}" if ev.overall_score is not None else "pending"
            print(f"  [{ev.evaluation_run_id}] {ev.name} — {ev.status} (score: {score_str})")

        if len(evaluations) > 5:
            print(f"  ... and {len(evaluations) - 5} more")

    except Exception as e:
        print(f"Error listing evaluations: {e}")

    # 4. Get detailed results for the most recent completed evaluation
    try:
        completed = [ev for ev in evaluations if ev.status == "completed"]
        if completed:
            detail = client.agentic.get(completed[0].evaluation_run_id)
            print(f"\nDetailed Results for Evaluation {detail.id}:")
            print(f"  Grade:      {detail.grade}")
            print(f"  Score:      {detail.overall_score}")
            print(f"  Progress:   {detail.completion_percentage}%")
            print(f"  Categories: {detail.summary.get('categories_evaluated', 0)}")
            print(f"  Scores:")
            for score in detail.scores:
                print(
                    f"    {score.get('category_display_name', score.get('category'))}: "
                    f"{score.get('score')}"
                )
        else:
            print("\nNo completed evaluations to show detailed results.")
    except Exception as e:
        print(f"Error fetching detail: {e}")

    print("\nDone.")


if __name__ == "__main__":
    main()
