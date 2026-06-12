"""Runtime guardrails — gating a tool call with ``client.guardrails.decide()``.

The canonical TrustModel integration path: ask the AGP policy engine
whether an agent's tool call should be allowed, denied, or redacted —
*before* the call happens.

Two deployment shapes are demonstrated below:

  1. In-VPC mode (Edge sidecar primary, Aurora SaaS fallback). Customer
     deploys ``trustmodel-edge`` next to the agent (Helm chart, Docker
     sidecar, or embedded). The SDK calls the local Edge first and
     falls back to Aurora on transport failure.

  2. SaaS-direct mode (no Edge). The SDK calls Aurora
     ``/api/v1/guardrails/check`` directly. Suitable for laptops and
     permissive cloud — not recommended for production scale because
     every decision crosses the public internet.

Run this example after starting an Edge sidecar locally:

    $ docker run -d --name trustmodel-edge -p 8080:8080 \
        -e EDGE_BOOTSTRAP_TOKEN=<token> \
        -e EDGE_CONTROL_PLANE_URL=https://api.trustmodel.ai \
        -e EDGE_TENANT_ID=<your-org-uuid> \
        ghcr.io/pdxlab/trustmodel-edge:0.1.0

Or against a hosted demo Edge (replace the URL).
"""

from __future__ import annotations

import os

import trustmodel


def example_in_vpc_with_aurora_fallback() -> None:
    """The recommended production shape: Edge primary, Aurora fallback.

    Edge serves the local decision (<5ms) on the hot path. If Edge is
    down or stale, the SDK transparently falls back to Aurora. Either
    way the customer gets a normalized :class:`Decision` object.
    """
    client = trustmodel.TrustModelClient(
        api_key=os.environ["TRUSTMODEL_API_KEY"],
        edge_url="http://localhost:8080",  # or TRUSTMODEL_EDGE_URL env
        fail_mode="closed",  # default — fail safe
    )

    proposed_args = {
        "to": "user@example.com",
        "subject": "Your invoice",
        "body": "Account number: 1234-5678",  # may contain PII
    }

    decision = client.guardrails.decide(
        tool="email.send",
        args=proposed_args,
        subject="user-123",  # subject-of-decision
        subject_attrs={"role": "external"},  # Edge-only metadata
        agent_id="invoice-agent",
    )

    print(f"verdict={decision.verdict} source={decision.source}")
    print(f"  rule_id={decision.rule_id}")
    print(f"  reason={decision.reason}")
    print(f"  latency_ms={decision.latency_ms:.2f}")

    if decision.verdict == "allow":
        send_email(**proposed_args)
    elif decision.verdict == "redact":
        # The SDK ships a helper that nulls redacted JSON paths
        # in-place. Idempotent, deep-copies, never mutates the input.
        safe_args = decision.applied_args(proposed_args)
        send_email(**safe_args)
    else:  # "deny"
        raise PolicyDenial(decision.reason or "policy denied the action")


def example_saas_direct() -> None:
    """No Edge — every decision goes to Aurora.

    Suitable for early experimentation and non-VPC environments.
    Not recommended for high-RPS agents because Aurora is across the
    public internet.
    """
    client = trustmodel.TrustModelClient(
        api_key=os.environ["TRUSTMODEL_API_KEY"],
        # No edge_url → SDK calls Aurora directly.
    )

    decision = client.guardrails.decide(
        tool="email.send",
        args={"to": "user@example.com"},
        agent_id="invoice-agent",  # required when Aurora is the only path
    )

    print(f"verdict={decision.verdict} source={decision.source}")


def example_edge_only_fail_open() -> None:
    """In-VPC with no Aurora fallback — and availability over safety.

    Use ``fail_mode="open"`` only when you'd rather take the action
    than block on Edge unavailability. The synthetic verdict carries
    ``rule_id="fail_open"`` and ``stale=True`` so the audit trail
    distinguishes it from a real allow.
    """
    client = trustmodel.TrustModelClient(
        edge_url="http://localhost:8080",
        api_key=None,  # no Aurora fallback
        fail_mode="open",
    )

    decision = client.guardrails.decide(tool="email.send", args={"to": "user@example.com"})

    # When Edge is up, decision.verdict reflects the real policy.
    # When Edge is down, decision = Decision(verdict="allow",
    # rule_id="fail_open", stale=True, source="edge").
    print(decision)


# Stub helpers so the example file stays self-contained.


class PolicyDenial(Exception):
    """Raised when the agent's proposed action was denied by policy."""


def send_email(**kwargs) -> None:
    print(f"[email] would send: {kwargs}")


if __name__ == "__main__":
    example_in_vpc_with_aurora_fallback()
