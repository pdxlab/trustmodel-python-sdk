"""
Galileo → TrustModel agentic evaluation — SDK example.

Uses the TrustModel SDK to manage Galileo connections, list projects,
and run evaluations. All trace pulling happens server-side.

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
    galileo_api_key = os.getenv("GALILEO_API_KEY", "your-galileo-api-key")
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

    # ── 3. Run evaluation ──────────────────────────────────────────
    print(f"\nStarting evaluation for '{galileo_project}'...")
    try:
        result = client.galileo.evaluate(
            galileo_api_key=galileo_api_key,
            project_name=galileo_project,
            goal="Evaluate agent performance from Galileo traces",
            name=f"Galileo Eval: {galileo_project}",
        )
        print("[OK] Evaluation submitted!")
        print(f"  Run ID:       {result.evaluation_run_id}")
        print(f"  Status:       {result.status}")
        print(f"  Trace Pull:   {result.trace_pull_id}")
        print(f"  Message:      {result.message}")
    except Exception as e:
        print(f"[FAIL] Evaluation failed: {e}")
        sys.exit(1)

    print("\nDone.")


if __name__ == "__main__":
    main()
