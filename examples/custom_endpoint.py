"""
Example of evaluating a custom OpenAI-compatible endpoint.
"""

import os
import trustmodel
from trustmodel import ValidationError, ConnectionValidationError


def main():
    """
    Demonstrate custom endpoint evaluation.
    """
    # Initialize client
    api_key = os.getenv("TRUSTMODEL_API_KEY", "tm_your_api_key_here")
    client = trustmodel.TrustModelClient(api_key=api_key)

    # Custom endpoint details (replace with your actual endpoint)
    custom_endpoint = "https://api.yourcompany.com/v1"
    custom_api_key = "your-custom-api-key"
    model_identifier = "custom-model-v1"

    print(f"🔧 Testing Custom Endpoint: {custom_endpoint}")

    # Step 1: Validate the connection first (optional but recommended)
    try:
        print(f"\n1️⃣ Validating connection...")
        result = client.config.validate_connection(
            api_endpoint=custom_endpoint,
            api_key=custom_api_key,
            model_identifier=model_identifier
        )

        if result["is_valid"]:
            print(f"   ✅ Connection successful!")
            if "details" in result:
                print(f"   Details: {result['details']}")
        else:
            print(f"   ❌ Connection failed: {result['message']}")
            print(f"   💡 Please check your endpoint URL, API key, and model identifier")
            return

    except Exception as e:
        print(f"   ⚠️  Could not validate connection: {e}")
        print(f"   💡 Proceeding anyway - validation is optional")

    # Step 2: Create the evaluation
    try:
        print(f"\n2️⃣ Creating custom endpoint evaluation...")

        evaluation = client.evaluations.create_custom_endpoint(
            api_endpoint=custom_endpoint,
            api_key=custom_api_key,
            model_identifier=model_identifier,
            model_name="My Custom Model",  # Human-readable name
            model_config_name="Custom Endpoint Demo",
            application_type="generic",
            user_personas=["external-customer"],
            application_description="Demo evaluation of custom model endpoint"
        )

        print(f"   ✅ Evaluation created!")
        print(f"   ID: {evaluation.id}")
        print(f"   Status: {evaluation.status}")
        print(f"   Model: {evaluation.model_config_name}")

        # Step 3: Monitor progress
        print(f"\n3️⃣ Monitoring progress...")
        status = client.evaluations.get_status(evaluation.id)
        print(f"   Current status: {status['status']}")
        print(f"   Progress: {status['completion_percentage']}%")

        # Step 4: Wait for completion (optional)
        wait_for_completion = input("\nWait for completion? (y/n): ").lower().strip()
        if wait_for_completion == 'y':
            print(f"   Waiting for evaluation to complete...")
            print(f"   💡 This may take several minutes...")

            try:
                completed_evaluation = client.evaluations.wait_for_completion(
                    evaluation.id,
                    timeout=1800  # 30 minutes
                )

                print(f"\n🎉 Evaluation completed!")
                print(f"   Final status: {completed_evaluation.status}")

                if completed_evaluation.overall_score is not None:
                    print(f"   Overall score: {completed_evaluation.overall_score:.3f}")

                if completed_evaluation.scores:
                    print(f"   Category scores:")
                    for score in completed_evaluation.scores:
                        print(f"      {score.category}: {score.score:.3f}")

            except TimeoutError:
                print(f"   ⏰ Evaluation didn't complete within timeout")
                print(f"   💡 You can check status later with evaluation ID: {evaluation.id}")

        else:
            print(f"\n💡 Evaluation is running in background")
            print(f"   Check status with: client.evaluations.get_status({evaluation.id})")
            print(f"   Get results with: client.evaluations.get({evaluation.id})")

    except ValidationError as e:
        print(f"   ❌ Validation error: {e}")
    except Exception as e:
        print(f"   ❌ Error creating evaluation: {e}")


def advanced_example():
    """
    More advanced custom endpoint usage with error handling.
    """
    api_key = os.getenv("TRUSTMODEL_API_KEY")
    if not api_key:
        print("❌ Please set TRUSTMODEL_API_KEY environment variable")
        return

    client = trustmodel.TrustModelClient(api_key=api_key)

    # Multiple endpoints to test
    endpoints = [
        {
            "name": "Production Model",
            "endpoint": "https://api.yourcompany.com/v1",
            "api_key": "prod-api-key",
            "model": "production-model-v2"
        },
        {
            "name": "Staging Model",
            "endpoint": "https://staging-api.yourcompany.com/v1",
            "api_key": "staging-api-key",
            "model": "staging-model-v2"
        }
    ]

    print(f"🔄 Testing multiple endpoints...")

    for i, config in enumerate(endpoints, 1):
        print(f"\n{i}. Testing {config['name']}")

        try:
            # Validate first
            result = client.config.validate_connection(
                api_endpoint=config["endpoint"],
                api_key=config["api_key"],
                model_identifier=config["model"]
            )

            if not result["is_valid"]:
                print(f"   ❌ Connection failed: {result['message']}")
                continue

            # Create evaluation
            evaluation = client.evaluations.create_custom_endpoint(
                api_endpoint=config["endpoint"],
                api_key=config["api_key"],
                model_identifier=config["model"],
                model_name=config["name"],
                categories=["safety", "bias"],  # Multiple categories
                application_type="chatbot"
            )

            print(f"   ✅ Evaluation created: ID {evaluation.id}")

        except Exception as e:
            print(f"   ❌ Error: {e}")


if __name__ == "__main__":
    print("Choose example:")
    print("1. Basic custom endpoint evaluation")
    print("2. Advanced multi-endpoint testing")

    choice = input("Enter choice (1 or 2): ").strip()

    if choice == "1":
        main()
    elif choice == "2":
        advanced_example()
    else:
        print("Invalid choice")