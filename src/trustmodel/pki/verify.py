"""Verify an AgentCert X.509 certificate yourself (TRUS-1575).

``client.agentcert.verify()`` asks TrustModel's API whether an agent is
certified. This module checks the certificate itself, the way a TLS client
checks a web certificate:

1. **chain** - the cert chains to the TrustModel AgentCert root bundled with
   this SDK (RFC 5280 path validation via ``cryptography``'s client-cert
   verifier: signatures, validity windows, CA constraints, clientAuth EKU).
2. **identity** - exactly one ``ans:`` URI SAN, optionally matched against the
   agent you expected.
3. **extensions** - the custom-OID trust extensions: TrustScore, validation
   level, dimension scores, transparency-log URL.
4. **revocation** - the leaf is not on its issuing CA's CRL. GCP CAS, which
   issues AgentCerts, publishes CRLs and runs no OCSP responder, so there is
   no OCSP check.
5. **transparency** - the cert's issue entry is in TrustModel's transparency
   log, and the log records no revocation for it.

AgentCert is a private PKI: its root is in no browser or OS trust store. Trust
comes from the root bundled in ``anchors/`` (the Let's Encrypt model), and
from ANS TLSA records.

Everything after the chain check reads values out of the certificate, so it
only runs once the chain has validated. Until then the certificate's contents,
including its URLs, are attacker-controlled. For the same reason the
transparency check calls ``api_base_url``, not the URL inside the cert; it only
takes the log serial from that URL.

Checks fail closed: if a CRL can't be fetched or the log can't be reached, the
result is not valid. Pass ``check_revocation=False`` or
``check_transparency=False`` to skip a check deliberately.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import quote, urlsplit

import requests
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, ed448, ed25519, rsa
from cryptography.x509.verification import PolicyBuilder, Store, VerificationError

from ._der import decode_string_or_integer, decode_utf8_string

DEFAULT_API_BASE_URL = "https://api.trustmodel.ai"

#: Provisional OID arc until TrustModel's IANA PEN is assigned (TRUS-1570).
#: Pass ``oid_arc=`` to verify certs issued under a different arc.
DEFAULT_OID_ARC = "1.3.6.1.4.1.58888.1"

# Sub-OIDs under the arc, as aurora-gateway's cas.py and CP-CPS define them.
# (standards.md lists .2-.4 in a different order; the code is what is issued.)
_SUB_SCORE = 1
_SUB_LEVEL = 2
_SUB_LOG_URL = 3
_SUB_DIMENSIONS = 4

VALIDATION_LEVELS = frozenset({"DV", "OV", "EV", "IV"})

PASS = "pass"
FAIL = "fail"
ERROR = "error"
SKIPPED = "skipped"

CertInput = Union[str, bytes, x509.Certificate]
CertsInput = Union[str, bytes, Sequence[x509.Certificate]]

_ANCHOR_DIR = Path(__file__).parent / "anchors"
_ROOTS_FILE = "agentcert-roots.pem"
_INTERMEDIATES_FILE = "agentcert-intermediates.pem"

_MAX_CRL_BYTES = 20 * 1024 * 1024
_MAX_LOG_BYTES = 1024 * 1024
_CLOCK_SKEW = _dt.timedelta(minutes=5)
# Key types that can sign a CRL (the issuing CA's key is EC P-256 or RSA).
_CRL_SIGNER_KEY_TYPES = (
    ec.EllipticCurvePublicKey,
    rsa.RSAPublicKey,
    ed25519.Ed25519PublicKey,
    ed448.Ed448PublicKey,
)
_LOG_SERIAL_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


class TrustAnchorError(Exception):
    """No TrustModel AgentCert root is available to verify against."""


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one verification step."""

    status: str
    detail: str = ""

    @property
    def ok(self) -> bool:
        """True for a pass, or for a check the caller chose to skip."""
        return self.status in (PASS, SKIPPED)


@dataclass(frozen=True)
class CertificateVerification:
    """Result of :func:`verify_agentcert`.

    The claim fields (``ans_name``, ``trust_score`` and so on) are ``None``
    unless the chain validated: until then they're unauthenticated.
    """

    valid: bool
    checks: Dict[str, CheckResult]
    ans_name: Optional[str] = None
    trust_score: Optional[float] = None
    validation_level: Optional[str] = None
    dimension_scores: Optional[Dict[str, float]] = None
    transparency_url: Optional[str] = None
    log_serial: Optional[str] = None
    not_valid_before: Optional[_dt.datetime] = None
    not_valid_after: Optional[_dt.datetime] = None

    @property
    def errors(self) -> List[str]:
        """One ``"<check>: <detail>"`` line per check that didn't pass."""
        return [f"{name}: {check.detail}" for name, check in self.checks.items() if not check.ok]


def verify_agentcert(
    cert: CertInput,
    *,
    chain: Optional[CertsInput] = None,
    expected_ans_name: Optional[str] = None,
    trust_roots: Optional[CertsInput] = None,
    check_revocation: bool = True,
    check_transparency: bool = True,
    api_base_url: str = DEFAULT_API_BASE_URL,
    oid_arc: str = DEFAULT_OID_ARC,
    session: Optional[requests.Session] = None,
    timeout: float = 10.0,
    at: Optional[_dt.datetime] = None,
) -> CertificateVerification:
    """Verify an AgentCert X.509 certificate against the TrustModel root.

    Args:
        cert: The agent's certificate: PEM (str or bytes), DER bytes, or a
            ``cryptography`` certificate. A PEM bundle is read as the leaf
            followed by its chain.
        chain: Intermediate certificates, if the agent sent them. The issuing
            CA bundled with this SDK is always tried as well.
        expected_ans_name: The agent you meant to talk to, e.g.
            ``"helpbot.cisco.com"``. Without it any valid AgentCert passes the
            identity check, so pass it whenever you know who you expect.
        trust_roots: Roots to trust instead of the bundled TrustModel root.
            Meant for tests and staging. When set, the bundled intermediates
            are not used either.
        check_revocation: Fetch the issuing CA's CRL and check the leaf is not
            on it.
        check_transparency: Look the cert up in TrustModel's transparency log.
        api_base_url: Where the transparency log lives.
        oid_arc: OID arc of the trust extensions.
        session: ``requests`` session for the CRL and log fetches.
        timeout: Per-request timeout, in seconds.
        at: Verification time (timezone-aware). Defaults to now.

    Returns:
        A :class:`CertificateVerification`. ``valid`` is True only if every
        check that ran passed.

    Raises:
        ValueError: ``cert`` or ``chain`` can't be parsed as certificates.
        TrustAnchorError: No root to verify against: ``trust_roots`` wasn't
            given and this SDK version doesn't bundle one.
    """
    leaf, extra = _load_leaf(cert)
    intermediates = extra + (_load_certs(chain) if chain is not None else [])
    if trust_roots is not None:
        roots = _load_certs(trust_roots)
    else:
        roots = _bundled(_ROOTS_FILE)
        intermediates += _bundled(_INTERMEDIATES_FILE)
    if not roots:
        raise TrustAnchorError(
            "This version of the TrustModel SDK doesn't bundle an AgentCert root. "
            "Upgrade the SDK, or pass trust_roots= explicitly."
        )
    if at is None:
        now = _dt.datetime.now(_dt.timezone.utc)
    elif at.tzinfo is None:
        raise ValueError("verify_agentcert(): `at` must be timezone-aware")
    else:
        now = at

    checks: Dict[str, CheckResult] = {}

    # 1. chain - nothing below trusts the certificate until this passes.
    verifier = PolicyBuilder().store(Store(roots)).time(now).build_client_verifier()
    try:
        verified = verifier.verify(leaf, intermediates)
    except VerificationError as exc:
        checks["chain"] = CheckResult(FAIL, f"does not chain to a trusted root: {exc}")
        not_run = CheckResult(SKIPPED, "not checked: the chain did not validate")
        for name in ("identity", "extensions", "revocation", "transparency"):
            checks[name] = not_run
        return CertificateVerification(valid=False, checks=checks)
    validated = verified.chain
    issuer = validated[1] if len(validated) > 1 else validated[0]
    checks["chain"] = CheckResult(PASS, f"chains to {validated[-1].subject.rfc4514_string()}")

    # 2. identity
    ans_name, checks["identity"] = _check_identity(verified.subjects, expected_ans_name)

    # 3. trust extensions
    claims, checks["extensions"] = _read_trust_extensions(leaf, oid_arc)

    http = session if session is not None else requests.Session()

    # 4. revocation (CRL)
    if check_revocation:
        checks["revocation"] = _check_crl(leaf, issuer, http, timeout, now)
    else:
        checks["revocation"] = CheckResult(SKIPPED, "skipped by the caller")

    # 5. transparency log
    log_serial = _log_serial(claims.log_url)
    if not check_transparency:
        checks["transparency"] = CheckResult(SKIPPED, "skipped by the caller")
    elif log_serial is None:
        checks["transparency"] = CheckResult(
            FAIL, "the certificate has no usable transparency-log URL"
        )
    elif ans_name is None:
        checks["transparency"] = CheckResult(
            SKIPPED, "not checked: the certificate has no single ans: identity"
        )
    else:
        checks["transparency"] = _check_log(log_serial, ans_name, api_base_url, http, timeout)

    return CertificateVerification(
        valid=all(check.ok for check in checks.values()),
        checks=checks,
        ans_name=ans_name,
        trust_score=claims.trust_score,
        validation_level=claims.validation_level,
        dimension_scores=claims.dimension_scores,
        transparency_url=claims.log_url,
        log_serial=log_serial,
        not_valid_before=leaf.not_valid_before_utc,
        not_valid_after=leaf.not_valid_after_utc,
    )


# --------------------------------------------------------------------------- #
# Loading certificates
# --------------------------------------------------------------------------- #


def _load_certs(value: CertsInput) -> List[x509.Certificate]:
    if isinstance(value, str):
        value = value.encode("ascii")
    if isinstance(value, bytes):
        if b"-----BEGIN" in value:
            return x509.load_pem_x509_certificates(value)
        return [x509.load_der_x509_certificate(value)]
    certs = list(value)
    for item in certs:
        if not isinstance(item, x509.Certificate):
            raise ValueError("expected cryptography x509.Certificate objects")
    return certs


def _load_leaf(value: CertInput) -> Tuple[x509.Certificate, List[x509.Certificate]]:
    if isinstance(value, x509.Certificate):
        return value, []
    certs = _load_certs(value)
    return certs[0], certs[1:]


def _bundled(filename: str) -> List[x509.Certificate]:
    path = _ANCHOR_DIR / filename
    if not path.is_file():
        return []
    data = path.read_bytes()
    if b"-----BEGIN CERTIFICATE-----" not in data:
        return []
    return x509.load_pem_x509_certificates(data)


# --------------------------------------------------------------------------- #
# Identity and trust extensions
# --------------------------------------------------------------------------- #


def _check_identity(
    subjects: Optional[Sequence[x509.GeneralName]], expected: Optional[str]
) -> Tuple[Optional[str], CheckResult]:
    names = [
        name.value[len("ans:") :]
        for name in subjects or []
        if isinstance(name, x509.UniformResourceIdentifier) and name.value.startswith("ans:")
    ]
    if len(names) != 1:
        return None, CheckResult(FAIL, f"expected exactly one ans: URI SAN, found {len(names)}")
    ans_name = names[0]
    if expected is not None and ans_name != expected:
        return ans_name, CheckResult(
            FAIL, f"certificate is for {ans_name!r}, expected {expected!r}"
        )
    if expected is None:
        return ans_name, CheckResult(PASS, f"{ans_name} (no expected name given)")
    return ans_name, CheckResult(PASS, ans_name)


@dataclass(frozen=True)
class _Claims:
    trust_score: Optional[float] = None
    validation_level: Optional[str] = None
    dimension_scores: Optional[Dict[str, float]] = None
    log_url: Optional[str] = None


def _read_trust_extensions(leaf: x509.Certificate, oid_arc: str) -> Tuple[_Claims, CheckResult]:
    raw: Dict[int, bytes] = {}
    prefix = oid_arc.rstrip(".") + "."
    for ext in leaf.extensions:
        dotted = ext.oid.dotted_string
        if dotted.startswith(prefix) and isinstance(ext.value, x509.UnrecognizedExtension):
            sub = dotted[len(prefix) :]
            if sub.isdigit():
                raw[int(sub)] = ext.value.value

    problems: List[str] = []

    score: Optional[float] = None
    if _SUB_SCORE not in raw:
        problems.append("TrustScore extension is missing")
    else:
        try:
            score = _parse_score(raw[_SUB_SCORE])
        except ValueError as exc:
            problems.append(f"TrustScore: {exc}")

    level: Optional[str] = None
    if _SUB_LEVEL not in raw:
        problems.append("validation-level extension is missing")
    else:
        try:
            level = decode_utf8_string(raw[_SUB_LEVEL])
            if level not in VALIDATION_LEVELS:
                problems.append(f"validation level {level!r} is not one of DV/OV/EV/IV")
                level = None
        except ValueError as exc:
            problems.append(f"validation level: {exc}")

    dims: Optional[Dict[str, float]] = None
    if _SUB_DIMENSIONS in raw:
        try:
            dims = _parse_dimensions(raw[_SUB_DIMENSIONS])
        except ValueError as exc:
            problems.append(f"dimension scores: {exc}")

    log_url: Optional[str] = None
    if _SUB_LOG_URL in raw:
        try:
            log_url = decode_utf8_string(raw[_SUB_LOG_URL]) or None
        except ValueError as exc:
            problems.append(f"transparency-log URL: {exc}")

    claims = _Claims(score, level, dims, log_url)
    if problems:
        return claims, CheckResult(FAIL, "; ".join(problems))
    return claims, CheckResult(PASS, f"TrustScore {score:.2f}, {level}")


def _finite_number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{value!r} is not a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{value!r} is not finite")
    return number


def _parse_score(der: bytes) -> float:
    value = decode_string_or_integer(der)
    if isinstance(value, str):
        try:
            score = float(value)
        except ValueError:
            raise ValueError(f"{value!r} is not a number") from None
    else:
        score = float(value)
    score = _finite_number(score)
    if not 0 <= score <= 100:
        raise ValueError(f"{score} is outside 0-100")
    return score


def _parse_dimensions(der: bytes) -> Dict[str, float]:
    try:
        data = json.loads(decode_utf8_string(der))
    except json.JSONDecodeError as exc:
        raise ValueError(f"not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return {str(key): _finite_number(value) for key, value in data.items()}


def _log_serial(log_url: Optional[str]) -> Optional[str]:
    if not log_url:
        return None
    serial = urlsplit(log_url).path.rstrip("/").rsplit("/", 1)[-1]
    return serial if _LOG_SERIAL_RE.match(serial) else None


# --------------------------------------------------------------------------- #
# Network checks
# --------------------------------------------------------------------------- #


class _FetchError(Exception):
    pass


def _fetch(http: requests.Session, url: str, timeout: float, max_bytes: int) -> Tuple[int, bytes]:
    try:
        with http.get(url, timeout=timeout, stream=True, allow_redirects=False) as resp:
            body = bytearray()
            for chunk in resp.iter_content(chunk_size=65536):
                body += chunk
                if len(body) > max_bytes:
                    raise _FetchError(f"{url}: response is larger than {max_bytes} bytes")
            return resp.status_code, bytes(body)
    except requests.RequestException as exc:
        raise _FetchError(f"{url}: {exc}") from exc


def _crl_urls(leaf: x509.Certificate) -> List[str]:
    try:
        points = leaf.extensions.get_extension_for_class(x509.CRLDistributionPoints).value
    except x509.ExtensionNotFound:
        return []
    return [
        name.value
        for point in points
        for name in point.full_name or []
        if isinstance(name, x509.UniformResourceIdentifier)
        and name.value.lower().startswith(("http://", "https://"))
    ]


def _crl_scope_problem(crl: x509.CertificateRevocationList) -> Optional[str]:
    """A reason this CRL can't vouch for an end-entity cert, or None."""
    for ext in crl.extensions:
        if isinstance(ext.value, x509.DeltaCRLIndicator):
            return "it is a delta CRL"
        if isinstance(ext.value, x509.IssuingDistributionPoint):
            idp = ext.value
            if (
                idp.only_contains_ca_certs
                or idp.only_contains_attribute_certs
                or idp.only_some_reasons is not None
                or idp.indirect_crl
            ):
                return "its issuing distribution point limits its scope"
    return None


def _check_crl(
    leaf: x509.Certificate,
    issuer: x509.Certificate,
    http: requests.Session,
    timeout: float,
    now: _dt.datetime,
) -> CheckResult:
    urls = _crl_urls(leaf)
    if not urls:
        return CheckResult(
            ERROR, "the certificate has no HTTP CRL distribution point; revocation status unknown"
        )
    problems: List[str] = []
    for url in urls:
        try:
            status, data = _fetch(http, url, timeout, _MAX_CRL_BYTES)
        except _FetchError as exc:
            problems.append(str(exc))
            continue
        if status != 200:
            problems.append(f"{url}: HTTP {status}")
            continue
        try:
            if b"-----BEGIN" in data[:64]:
                crl = x509.load_pem_x509_crl(data)
            else:
                crl = x509.load_der_x509_crl(data)
        except ValueError as exc:
            problems.append(f"{url}: not a CRL ({exc})")
            continue
        issuer_key = issuer.public_key()
        if (
            crl.issuer != issuer.subject
            or not isinstance(issuer_key, _CRL_SIGNER_KEY_TYPES)
            or not crl.is_signature_valid(issuer_key)
        ):
            problems.append(f"{url}: CRL is not signed by the certificate's issuer")
            continue
        scope = _crl_scope_problem(crl)
        if scope:
            problems.append(f"{url}: unusable CRL, {scope}")
            continue
        next_update = crl.next_update_utc
        if next_update is None or next_update < now:
            problems.append(f"{url}: CRL is out of date")
            continue
        if crl.last_update_utc > now + _CLOCK_SKEW:
            problems.append(f"{url}: CRL is dated in the future")
            continue
        entry = crl.get_revoked_certificate_by_serial_number(leaf.serial_number)
        if entry is not None:
            return CheckResult(FAIL, f"revoked on {entry.revocation_date_utc.isoformat()}")
        return CheckResult(PASS, f"not on the CRL at {url}")
    return CheckResult(ERROR, "revocation status unknown: " + "; ".join(problems))


def _check_log(
    serial: str,
    ans_name: str,
    api_base_url: str,
    http: requests.Session,
    timeout: float,
) -> CheckResult:
    url = f"{api_base_url.rstrip('/')}/v1/agentcert/transparency/{quote(serial, safe='')}/"
    try:
        status, data = _fetch(http, url, timeout, _MAX_LOG_BYTES)
    except _FetchError as exc:
        return CheckResult(ERROR, f"transparency log unreachable: {exc}")
    if status == 404:
        return CheckResult(FAIL, f"serial {serial} is not in the transparency log")
    if status != 200:
        return CheckResult(ERROR, f"transparency log returned HTTP {status}")
    try:
        body = json.loads(data)
    except ValueError:
        return CheckResult(ERROR, "transparency log returned invalid JSON")
    entries = body.get("entries") if isinstance(body, dict) else None
    if not isinstance(entries, list):
        return CheckResult(ERROR, "transparency log response has no entries list")

    mine = [e for e in entries if isinstance(e, dict) and e.get("cert_serial") == serial]
    issued = [e for e in mine if e.get("action") == "issue"]
    if not issued:
        return CheckResult(FAIL, f"no issue entry for serial {serial} in the transparency log")
    for entry in issued:
        if entry.get("ans_name") != ans_name:
            return CheckResult(
                FAIL,
                f"log entry is for {entry.get('ans_name')!r}, certificate is for {ans_name!r}",
            )
    if any(e.get("action") == "revoke" for e in mine):
        return CheckResult(FAIL, "the transparency log records a revocation of this certificate")
    return CheckResult(PASS, f"issue entry #{issued[0].get('sequence')} in the log")
