"""AgentCert certificates: verify them, and gate servers on them.

Needs the ``verify`` extra::

    pip install "trustmodel[verify]"

Verify a certificate (TRUS-1575)::

    from trustmodel.pki import verify_agentcert

    result = verify_agentcert(pem, expected_ans_name="helpbot.cisco.com")
    if not result.valid:
        print(result.errors)

Only let agents with a good AgentCert into an HTTP MCP server (TRUS-1582)::

    from trustmodel.pki import AgentCertGate, GatePolicy

    app = AgentCertGate(app, authority="mcp.example.com", policy=GatePolicy(min_score=70))

Call such a server as an agent: :func:`agentcert_httpx_auth` or
:class:`AgentCertRequestsAuth`.
"""

try:
    from cryptography.x509.verification import ClientVerifier  # noqa: F401
except ImportError as exc:  # pragma: no cover - depends on the environment
    raise ImportError(
        'AgentCert verification needs cryptography 43 or later: pip install "trustmodel[verify]"'
    ) from exc

from .auth import AgentCertRequestsAuth, agentcert_httpx_auth
from .gate import (
    ALLOW,
    BLOCK,
    CHALLENGE,
    AgentCertGate,
    AgentIdentity,
    GateDecision,
    GatePolicy,
    NonceStore,
    evaluate,
)
from .httpsig import SignatureError, SignedRequest, sign_request, verify_request_signature
from .verify import (
    DEFAULT_API_BASE_URL,
    DEFAULT_OID_ARC,
    ERROR,
    FAIL,
    PASS,
    SKIPPED,
    CertificateVerification,
    CheckResult,
    TrustAnchorError,
    verify_agentcert,
)

__all__ = [
    "ALLOW",
    "BLOCK",
    "CHALLENGE",
    "DEFAULT_API_BASE_URL",
    "DEFAULT_OID_ARC",
    "ERROR",
    "FAIL",
    "PASS",
    "SKIPPED",
    "AgentCertGate",
    "AgentCertRequestsAuth",
    "AgentIdentity",
    "CertificateVerification",
    "CheckResult",
    "GateDecision",
    "GatePolicy",
    "NonceStore",
    "SignatureError",
    "SignedRequest",
    "TrustAnchorError",
    "agentcert_httpx_auth",
    "evaluate",
    "sign_request",
    "verify_agentcert",
    "verify_request_signature",
]
