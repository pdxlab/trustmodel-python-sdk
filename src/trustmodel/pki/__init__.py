"""Verify AgentCert certificates against the bundled TrustModel root (TRUS-1575).

Needs the ``verify`` extra::

    pip install "trustmodel[verify]"

    from trustmodel.pki import verify_agentcert

    result = verify_agentcert(pem, expected_ans_name="helpbot.cisco.com")
    if not result.valid:
        print(result.errors)
"""

try:
    from cryptography.x509.verification import ClientVerifier  # noqa: F401
except ImportError as exc:  # pragma: no cover - depends on the environment
    raise ImportError(
        'AgentCert verification needs cryptography 43 or later: pip install "trustmodel[verify]"'
    ) from exc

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
    "DEFAULT_API_BASE_URL",
    "DEFAULT_OID_ARC",
    "ERROR",
    "FAIL",
    "PASS",
    "SKIPPED",
    "CertificateVerification",
    "CheckResult",
    "TrustAnchorError",
    "verify_agentcert",
]
