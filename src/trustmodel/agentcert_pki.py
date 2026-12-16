"""Offline AgentCert verification (TRUS-1575).

Verifies an AgentCert X.509 leaf entirely client-side against the bundled
**TrustModel Agent Trust Root** — no server round-trip. Confirms the leaf chains
to our root, is inside its validity window, and reads the TrustScore, validation
level, transparency-log URL, and dimension scores from the custom-OID extensions
that the issuing CA stamps on every leaf (EPIC TRUS-1568).

AgentCert is a *private* PKI, so the trust anchor is distributed with the SDK
(the Let's-Encrypt model), not via OS/browser trust stores. Root resolution
order: explicit ``root_pem`` arg -> ``TRUSTMODEL_AGENTCERT_ROOT_PEM`` env (a PEM
value or a path to one) -> the packaged ``data/trustmodel_agentcert_root.pem``.

Requires the ``verify`` extra for ``cryptography``::

    pip install "trustmodel[verify]"

``cryptography`` is imported lazily so the base SDK stays dependency-light.
"""

from __future__ import annotations

import json
import os
from typing import List, Optional

from .models.agentcert import AgentCertVerification

# Custom trust extensions live under the TrustModel OID arc. Provisional value —
# kept in lockstep with aurora-gateway AGENTCERT_OID_ARC (TRUS-1570).
OID_ARC = "1.3.6.1.4.1.58888.1"
OID_TRUST_SCORE = OID_ARC + ".1"
OID_VALIDATION_LEVEL = OID_ARC + ".2"
OID_TRANSPARENCY_URL = OID_ARC + ".3"
OID_DIMENSION_SCORES = OID_ARC + ".4"

_ROOT_ENV = "TRUSTMODEL_AGENTCERT_ROOT_PEM"
_PACKAGED_ROOT = os.path.join(
    os.path.dirname(__file__), "data", "trustmodel_agentcert_root.pem"
)


class TrustAnchorError(Exception):
    """No TrustModel root trust anchor is configured."""


def _require_crypto():
    try:
        from cryptography import x509  # noqa: F401
        from cryptography.hazmat.primitives import hashes  # noqa: F401

        import cryptography  # noqa: F401
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise ImportError(
            "Offline AgentCert verification needs the 'cryptography' package. "
            "Install it with:  pip install \"trustmodel[verify]\""
        ) from exc
    from cryptography import x509

    return x509


def _der_read_utf8(der: bytes) -> str:
    """Decode an ASN.1 DER UTF8String (tag 0x0C) written by the issuer."""
    if not der or der[0] != 0x0C:
        raise ValueError("extension value is not a DER UTF8String")
    length = der[1]
    idx = 2
    if length & 0x80:
        num = length & 0x7F
        length = int.from_bytes(der[idx : idx + num], "big")
        idx += num
    return der[idx : idx + length].decode("utf-8")


def _resolve_root_pem(root_pem: Optional[str]) -> str:
    if root_pem:
        return root_pem
    env_val = os.environ.get(_ROOT_ENV)
    if env_val:
        if "BEGIN CERTIFICATE" in env_val:
            return env_val
        if os.path.exists(env_val):
            with open(env_val, "r", encoding="utf-8") as fh:
                return fh.read()
    if os.path.exists(_PACKAGED_ROOT):
        with open(_PACKAGED_ROOT, "r", encoding="utf-8") as fh:
            data = fh.read()
        if "BEGIN CERTIFICATE" in data:
            return data
    raise TrustAnchorError(
        "No TrustModel AgentCert root configured. Pass root_pem=, set "
        f"{_ROOT_ENV}, or ship data/trustmodel_agentcert_root.pem."
    )


def _load_certs(pem: str) -> List:
    from cryptography import x509

    certs, chunk = [], []
    for line in pem.splitlines():
        chunk.append(line)
        if "END CERTIFICATE" in line:
            certs.append(x509.load_pem_x509_certificate("\n".join(chunk).encode()))
            chunk = []
    return certs


def _not_after(cert):
    return getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after


def _not_before(cert):
    return getattr(cert, "not_valid_before_utc", None) or cert.not_valid_before


def _chain_to_root(leaf, intermediates: List, roots: List) -> bool:
    """Walk leaf -> ... -> a trusted root using signature + issuer/subject links."""
    pool = list(intermediates) + list(roots)
    current = leaf
    seen = 0
    while seen <= len(pool) + 1:
        # a trusted, self-issued root terminates the chain
        for root in roots:
            if current.issuer == root.subject:
                try:
                    current.verify_directly_issued_by(root)
                    return True
                except Exception:
                    continue
        issuer = next((c for c in pool if c.subject == current.issuer), None)
        if issuer is None:
            return False
        try:
            current.verify_directly_issued_by(issuer)
        except Exception:
            return False
        current = issuer
        seen += 1
    return False


def _ext_str(leaf, oid_str: str) -> Optional[str]:
    from cryptography import x509

    try:
        ext = leaf.extensions.get_extension_for_oid(x509.ObjectIdentifier(oid_str))
    except x509.ExtensionNotFound:
        return None
    raw = getattr(ext.value, "value", None)
    if raw is None:
        return None
    try:
        return _der_read_utf8(raw)
    except ValueError:
        return None


def _ans_name(leaf) -> Optional[str]:
    from cryptography import x509

    try:
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return None
    for uri in san.get_values_for_type(x509.UniformResourceIdentifier):
        if uri.startswith("ans:"):
            return uri[len("ans:") :]
    return None


def verify_certificate(
    leaf_pem: str,
    *,
    chain_pem: Optional[str] = None,
    root_pem: Optional[str] = None,
    at_time=None,
) -> AgentCertVerification:
    """Verify an AgentCert X.509 leaf offline against the TrustModel root.

    Args:
        leaf_pem: PEM of the agent leaf certificate.
        chain_pem: PEM of the issuer chain (as returned by issuance). Optional
            if the intermediates are already in the trust anchor bundle.
        root_pem: Override the trust anchor (else env / packaged root).
        at_time: Verify validity at this ``datetime`` (default: now, UTC).

    Returns:
        An :class:`AgentCertVerification` with ``verified``, ``chain_verified``,
        the parsed TrustScore / validation level / transparency URL / dimensions,
        and ``offline=True``.
    """
    x509 = _require_crypto()
    from datetime import datetime, timezone

    now = at_time or datetime.now(timezone.utc)

    leaf = _load_certs(leaf_pem)[0]
    intermediates = _load_certs(chain_pem) if chain_pem else []
    roots = _load_certs(_resolve_root_pem(root_pem))

    chain_ok = _chain_to_root(leaf, intermediates, roots)

    not_after = _not_after(leaf)
    not_before = _not_before(leaf)
    # normalise for naive/aware comparison
    if not_after.tzinfo is None:
        now_cmp = now.replace(tzinfo=None)
    else:
        now_cmp = now
    expired = now_cmp > not_after
    not_yet_valid = now_cmp < not_before

    if expired:
        status = "expired"
    elif chain_ok:
        status = "active"
    else:
        status = None

    score_str = _ext_str(leaf, OID_TRUST_SCORE)
    dims_str = _ext_str(leaf, OID_DIMENSION_SCORES)
    try:
        dimension_scores = json.loads(dims_str) if dims_str else {}
    except (ValueError, TypeError):
        dimension_scores = {}

    return AgentCertVerification(
        found=True,
        verified=bool(chain_ok and not expired and not not_yet_valid),
        signature_valid=chain_ok,
        chain_verified=chain_ok,
        offline=True,
        status=status,
        validation_level=_ext_str(leaf, OID_VALIDATION_LEVEL),
        transparency_url=_ext_str(leaf, OID_TRANSPARENCY_URL),
        trust_score=float(score_str) if score_str else None,
        dimension_scores={k: float(v) for k, v in dimension_scores.items()},
        ans_name=_ans_name(leaf),
        serial=format(leaf.serial_number, "x"),
        expires_at=not_after.isoformat(),
    )
