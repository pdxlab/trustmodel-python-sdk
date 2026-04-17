"""
Galileo → TrustModel agentic evaluation — light client example.

Pulls traces from Galileo using their SDK and runs them through
TrustModel's agentic evaluation pipeline.

Usage:
    export TRUSTMODEL_API_KEY="tm-..."
    export GALILEO_API_KEY="your-galileo-api-key"
    python examples/galileo_agentic_evaluation.py
"""

import os
import sys

import trustmodel
from trustmodel import AuthenticationError


def main():
    tm_api_key = os.getenv("TRUSTMODEL_API_KEY", "tm-your-api-key-here")
    galileo_api_key = os.getenv(
        "GALILEO_API_KEY",
        "tfXJZLcb4MGZaRvPilt6hMmuZH-gpexTvf29BshEeJw",
    )
    galileo_project = os.getenv("GALILEO_PROJECT", "Simple Chatbot")
    base_url = os.getenv("TRUSTMODEL_BASE_URL", "http://localhost:8000")

    # ── 1. Initialize TrustModel client ────────────────────────────
    try:
        client = trustmodel.TrustModelClient(api_key=tm_api_key, base_url=base_url)
        print(f"[OK] TrustModel client initialized ({base_url})")
    except (AuthenticationError, Exception) as e:
        print(f"[FAIL] Could not initialize client: {e}")
        sys.exit(1)

    # ── 2. List Galileo projects ───────────────────────────────────
    print("\nListing Galileo projects...")
    try:
        projects = client.galileo.list_projects(galileo_api_key=galileo_api_key)
        print(f"[OK] Found {len(projects)} projects:")
        for p in projects:
            print(f"  - {p.name} ({p.id})")
    except Exception as e:
        print(f"[WARN] Could not list projects: {e}")

    # ── 3. List log streams ────────────────────────────────────────
    print(f"\nLog streams in '{galileo_project}':")
    try:
        streams = client.galileo.list_log_streams(
            galileo_api_key=galileo_api_key,
            project=galileo_project,
        )
        for s in streams:
            print(f"  - {s.name} ({s.id})")
    except Exception as e:
        print(f"[WARN] Could not list log streams: {e}")

    # ── 4. Pull traces ─────────────────────────────────────────────
    print(f"\nPulling traces from '{galileo_project}'...")
    try:
        traces = client.galileo.pull(
            galileo_api_key=galileo_api_key,
            project=galileo_project,
        )
        print(f"[OK] Pulled {len(traces)} traces")
        for i, t in enumerate(traces[:3]):
            print(f"  Trace {i+1}: {str(t.get('input', ''))[:80]}...")
    except Exception as e:
        print(f"[FAIL] Could not pull traces: {e}")
        sys.exit(1)

    if not traces:
        print("\n[INFO] No traces found. Nothing to evaluate.")
        sys.exit(0)

    # ── 5. Run agentic evaluation ──────────────────────────────────
    print(f"\nSubmitting {len(traces)} traces for TrustModel agentic evaluation...")
    try:
        result = client.galileo.evaluate(
            galileo_api_key=galileo_api_key,
            project=galileo_project,
            goal="Evaluate agent performance from Galileo traces",
            name=f"Galileo Eval: {galileo_project}",
            agent_framework="galileo",
        )
        print(f"[OK] Evaluation submitted!")
        print(f"  Run ID:  {result.evaluation_run_id}")
        print(f"  Status:  {result.status}")
        print(f"  Message: {result.message}")
    except Exception as e:
        print(f"[FAIL] Evaluation failed: {e}")
        sys.exit(1)

    print("\nDone.")


if __name__ == "__main__":
    main()
