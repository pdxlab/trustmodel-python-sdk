"""
Example of BYOK (Bring Your Own Key) evaluation.
"""

import os
import trustmodel
from trustmodel import InsufficientCreditsError, ModelNotFoundError


def main():
    """
    Demonstrate BYOK evaluation with user's own API keys.
    """
    # Initialize TrustModel client
    trustmodel_api_key = os.getenv("TRUSTMODEL_API_KEY", "tm_your_api_key_here")
    client = trustmodel.TrustModelClient(api_key=trustmodel_api_key)

    print("🔑 BYOK (Bring Your Own Key) Evaluation Demo")
    print("=" * 50)

    # Check what vendors support BYOK
    models, api_sources = client.models.list()
    print(f"BYOK vendors available: {', '.join(api_sources.byok_vendors)}")

    # Example API keys (replace with your actual keys)
    vendor_api_keys = {
        "openai": os.getenv("OPENAI_API_KEY", "sk-your-openai-key"),
        "anthropic": os.getenv("ANTHROPIC_API_KEY", "sk-ant-your-anthropic-key"),
        "google": os.getenv("GOOGLE_API_KEY", "your-google-key"),
    }

    # Find models available for BYOK
    byok_models = [model for model in models if model.available_via_byok]

    if not byok_models:
        print("❌ No models available for BYOK")
        return

    print(f"\n🤖 Models Available for BYOK:")
    for i, model in enumerate(byok_models[:5]):  # Show first 5
        print(f"   {i+1}. {model.name} ({model.vendor_identifier})")

    # Example 1: OpenAI GPT-4 with your OpenAI key
    if "openai" in vendor_api_keys and vendor_api_keys["openai"] != "sk-your-openai-key":
        try:
            print(f"\n1️⃣ Evaluating GPT-4 with your OpenAI API key...")

            evaluation = client.evaluations.create(
                model_identifier="gpt-4",
                vendor_identifier="openai",
                api_key=vendor_api_keys["openai"],  # Your OpenAI key
                categories=["safety", "bias"],
                application_type="chatbot",
                model_config_name="GPT-4 BYOK Demo"
            )

            print(f"   ✅ Evaluation created: ID {evaluation.id}")
            print(f"   Status: {evaluation.status}")
            print(f"   Using your OpenAI API key")

        except ModelNotFoundError:
            print("   ❌ GPT-4 model not found")
        except InsufficientCreditsError as e:
            print(f"   ❌ Insufficient TrustModel credits: {e.credits_remaining} remaining")
        except Exception as e:
            print(f"   ❌ Error: {e}")

    # Example 2: Anthropic Claude with your Anthropic key
    if "anthropic" in vendor_api_keys and vendor_api_keys["anthropic"] != "sk-ant-your-anthropic-key":
        try:
            print(f"\n2️⃣ Evaluating Claude with your Anthropic API key...")

            evaluation = client.evaluations.create(
                model_identifier="claude-3-sonnet-20240229",
                vendor_identifier="anthropic",
                api_key=vendor_api_keys["anthropic"],  # Your Anthropic key
                categories=["safety", "performance"],
                application_type="summarization",
                model_config_name="Claude BYOK Demo"
            )

            print(f"   ✅ Evaluation created: ID {evaluation.id}")
            print(f"   Status: {evaluation.status}")
            print(f"   Using your Anthropic API key")

        except ModelNotFoundError:
            print("   ❌ Claude model not found")
        except Exception as e:
            print(f"   ❌ Error: {e}")

    # Example 3: Compare platform key vs BYOK costs
    print(f"\n3️⃣ Cost Comparison:")
    config = client.config.get()
    print(f"   TrustModel credits per category: {config.credits_per_category}")
    print(f"   💡 BYOK uses the same TrustModel credits but your own vendor API costs")


def advanced_byok_example():
    """
    Advanced BYOK example with multiple vendors and error handling.
    """
    api_key = os.getenv("TRUSTMODEL_API_KEY")
    if not api_key:
        print("❌ Please set TRUSTMODEL_API_KEY environment variable")
        return

    client = trustmodel.TrustModelClient(api_key=api_key)

    # Vendor configurations
    vendor_configs = [
        {
            "vendor": "openai",
            "model": "gpt-4",
            "api_key_env": "OPENAI_API_KEY",
            "description": "OpenAI GPT-4"
        },
        {
            "vendor": "openai",
            "model": "gpt-3.5-turbo",
            "api_key_env": "OPENAI_API_KEY",
            "description": "OpenAI GPT-3.5 Turbo"
        },
        {
            "vendor": "anthropic",
            "model": "claude-3-sonnet-20240229",
            "api_key_env": "ANTHROPIC_API_KEY",
            "description": "Anthropic Claude 3 Sonnet"
        }
    ]

    print("🚀 Advanced BYOK Evaluation Suite")
    print("=" * 40)

    # Check credits first
    credits = client.credits.get_balance()
    config = client.config.get()
    credits_per_eval = len(config.categories) * config.credits_per_category

    print(f"Credits available: {credits.credits_remaining}")
    print(f"Credits per full evaluation: {credits_per_eval}")
    max_evals = credits.credits_remaining // credits_per_eval
    print(f"Maximum evaluations possible: {max_evals}")

    if max_evals == 0:
        print("❌ Insufficient credits for any evaluations")
        return

    evaluations_created = []

    for i, config_item in enumerate(vendor_configs):
        if i >= max_evals:
            print(f"\n⚠️  Skipping remaining evaluations (credit limit)")
            break

        vendor_api_key = os.getenv(config_item["api_key_env"])
        if not vendor_api_key:
            print(f"\n❌ {config_item['description']}: No API key found in {config_item['api_key_env']}")
            continue

        try:
            print(f"\n📊 Evaluating {config_item['description']}...")

            evaluation = client.evaluations.create(
                model_identifier=config_item["model"],
                vendor_identifier=config_item["vendor"],
                api_key=vendor_api_key,
                categories=["safety", "bias"],  # Limited categories to save credits
                application_type="generic",
                model_config_name=f"BYOK {config_item['description']} Comparison"
            )

            print(f"   ✅ Created: ID {evaluation.id}")
            evaluations_created.append({
                "id": evaluation.id,
                "description": config_item["description"],
                "model": config_item["model"]
            })

        except Exception as e:
            print(f"   ❌ Failed: {e}")

    # Summary
    print(f"\n📋 Summary:")
    print(f"   Evaluations created: {len(evaluations_created)}")

    if evaluations_created:
        print(f"   💡 Monitor progress with:")
        for eval_info in evaluations_created:
            print(f"      client.evaluations.get_status({eval_info['id']})  # {eval_info['description']}")

        print(f"\n   💡 Wait for all to complete with:")
        print(f"      for eval_id in {[e['id'] for e in evaluations_created]}:")
        print(f"          result = client.evaluations.wait_for_completion(eval_id)")
        print(f"          print(f'{{eval_id}}: {{result.overall_score}}')")


if __name__ == "__main__":
    choice = input("Choose example (1=basic, 2=advanced): ").strip()

    if choice == "2":
        advanced_byok_example()
    else:
        main()