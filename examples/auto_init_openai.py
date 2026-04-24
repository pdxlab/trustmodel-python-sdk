"""
Example: Auto-capture OpenAI calls with TrustModel telemetry.

Prerequisites:
    pip install trustmodel[telemetry] openinference-instrumentation-openai openai

Usage:
    export OPENAI_API_KEY="sk-..."
    python examples/auto_init_openai.py
"""

from trustmodel.telemetry import auto_init, flush

# Initialize TrustModel telemetry — must be called BEFORE importing openai
installed = auto_init(api_key="tm-your-api-key-here", environment="production")
print(f"Installed instrumentors: {installed}")

# Now import and use OpenAI as normal — calls are automatically captured
import openai

client = openai.OpenAI()

response = client.chat.completions.create(
    model="gpt-4",
    messages=[
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "What is the capital of France?"},
    ],
)

print(f"Response: {response.choices[0].message.content}")

# Flush traces to trigger evaluation
flush(api_key="tm-your-api-key-here", environment="production")
print("Traces flushed — evaluation triggered!")
