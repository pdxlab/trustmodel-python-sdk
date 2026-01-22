"""
Basic usage examples for the TrustModel Python SDK.
"""

import os
import trustmodel
from trustmodel import (
    AuthenticationError,
    InsufficientCreditsError,
    ValidationError,
)


def main():
    """
    Demonstrate basic SDK usage patterns.
    """
    # Initialize client with API key from environment
    api_key = os.getenv("TRUSTMODEL_API_KEY", "tm-your-api-key-here")

    try:
        client = trustmodel.TrustModelClient(api_key=api_key)
        print("✅ Client initialized successfully")
    except AuthenticationError:
        print("❌ Invalid API key")
        return
    except ValidationError as e:
        print(f"❌ Validation error: {e}")
        return

    # Check credit balance
    try:
        credits = client.credits.get_balance()
        print(f"\n💳 Credit Balance:")
        print(f"   API Key: {credits.api_key_name}")
        print(f"   Used: {credits.credits_used}")
        print(f"   Remaining: {credits.credits_remaining}")
        print(f"   Limit: {credits.credit_limit}")
        print(f"   Status: {credits.status}")
    except Exception as e:
        print(f"❌ Error checking credits: {e}")
        return

    # List available models
    try:
        print(f"\n🤖 Available Models:")
        models, api_sources = client.models.list()

        print(f"   Platform key available: {api_sources.trust_model_key_available}")
        print(f"   BYOK vendors: {len(api_sources.byok_vendors)}")

        # Show first 5 models as examples
        for i, model in enumerate(models[:5]):
            print(f"   {i+1}. {model.name} ({model.vendor_identifier})")
            print(f"      Model ID: {model.model_identifier}")
            print(f"      Platform key: {'✅' if model.available_via_trust_model_key else '❌'}")
            print(f"      BYOK: {'✅' if model.available_via_byok else '❌'}")

        if len(models) > 5:
            print(f"   ... and {len(models) - 5} more models")

    except Exception as e:
        print(f"❌ Error listing models: {e}")
        return

    # Get configuration options
    try:
        print(f"\n⚙️ Configuration Options:")
        config = client.config.get()

        print(f"   Categories: {', '.join(config.categories[:5])}...")
        print(f"   Credits per category: {config.credits_per_category}")
        print(f"   Default application type: {config.defaults.get('application_type')}")
        print(f"   Default user personas: {config.defaults.get('user_personas')}")

    except Exception as e:
        print(f"❌ Error getting config: {e}")
        return

    # Create an evaluation (if we have enough credits)
    if credits.credits_remaining >= config.credits_per_category:
        try:
            print(f"\n🚀 Creating Evaluation:")

            # Find a model that's available via platform key
            available_model = None
            for model in models:
                if model.available_via_trust_model_key:
                    available_model = model
                    break

            if available_model:
                print(f"   Using model: {available_model.name}")
                print(f"   Vendor: {available_model.vendor_identifier}")

                evaluation = client.evaluations.create(
                    model_identifier=available_model.model_identifier,
                    vendor_identifier=available_model.vendor_identifier,
                    categories=["safety"],  # Just one category for demo
                    application_type="generic",
                    model_config_name="SDK Demo Evaluation"
                )

                print(f"   ✅ Evaluation created!")
                print(f"   ID: {evaluation.id}")
                print(f"   Status: {evaluation.status}")
                print(f"   Model Config: {evaluation.model_config_name}")

                # Check status
                status = client.evaluations.get_status(evaluation.id)
                print(f"   Progress: {status['completion_percentage']}%")

                # Note: You'll receive a webhook notification when the evaluation completes
                print(f"   💡 Use client.evaluations.get({evaluation.id}) to retrieve results after webhook notification")

            else:
                print("   ❌ No models available via platform key")

        except InsufficientCreditsError as e:
            print(f"   ❌ Insufficient credits: need {e.credits_required}, have {e.credits_remaining}")
        except Exception as e:
            print(f"   ❌ Error creating evaluation: {e}")

    else:
        print(f"\n⚠️  Not enough credits for evaluation (need {config.credits_per_category}, have {credits.credits_remaining})")

    print(f"\n🎉 Demo complete!")


if __name__ == "__main__":
    main()