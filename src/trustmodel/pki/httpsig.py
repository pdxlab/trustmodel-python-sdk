"""Sign HTTP requests with an AgentCert key, and verify those signatures
(RFC 9421 HTTP Message Signatures; TRUS-1582).

A certificate is public, so presenting one proves nothing. A caller proves it
*is* the agent named in its AgentCert by signing each request with the
certificate's private key. This module implements the narrow RFC 9421 profile
AgentCert uses:

* signature label ``agentcert``, ``tag="trustmodel-agentcert"``
* algorithm ``ecdsa-p256-sha256`` (AgentCert leaf keys are EC P-256)
* covered components, all required: ``@method``, ``@authority``, ``@path``,
  ``@query``, ``content-digest`` (RFC 9530, SHA-256 of the body) and
  ``agentcert-chain`` (the certificate chain itself)
* ``created`` and ``nonce`` required; ``expires`` optional

The ``AgentCert-Chain`` header carries the leaf, then any intermediates, as a
Structured Field List of DER Byte Sequences.

``@authority`` is the server's own, configured name, never the request's
``Host`` header. Otherwise a request signed for one server could be replayed,
with its ``Host`` header intact, against another server that gates on
AgentCert.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import (
    decode_dss_signature,
    encode_dss_signature,
)

from . import _sf

LABEL = "agentcert"
TAG = "trustmodel-agentcert"
ALG = "ecdsa-p256-sha256"
CHAIN_HEADER = "agentcert-chain"
COMPONENTS: Tuple[str, ...] = (
    "@method",
    "@authority",
    "@path",
    "@query",
    "content-digest",
    CHAIN_HEADER,
)
#: Value for an ``Accept-Signature`` response header, telling a client what to send.
ACCEPT_SIGNATURE = (
    LABEL
    + "="
    + _sf.serialize_member(
        _sf.InnerList(
            tuple(_sf.Item(c, {}) for c in COMPONENTS),
            {"alg": ALG, "tag": TAG},
        )
    )
)

DEFAULT_MAX_AGE = 60
CLOCK_SKEW = 5
_MAX_NONCE_LENGTH = 128
_P256_COORDINATE_BYTES = 32


class SignatureError(Exception):
    """The request's AgentCert signature is missing or doesn't verify.

    ``code`` is a short, stable machine-readable reason.
    """

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class SignedRequest:
    """A request whose AgentCert signature verified.

    The certificates are **not validated yet**: the signature proves the
    caller holds ``leaf``'s private key, not that ``leaf`` is a genuine
    AgentCert. Pass them to :func:`trustmodel.pki.verify_agentcert`.
    """

    leaf: x509.Certificate
    chain: List[x509.Certificate]
    nonce: str
    created: int


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #


def normalize_authority(authority: str) -> str:
    """Lower-case host[:port], with the default port for http/https removed."""
    value = authority.strip().lower()
    for default in (":443", ":80"):
        if value.endswith(default):
            return value[: -len(default)]
    return value


def content_digest(body: bytes) -> str:
    return "sha-256=" + _sf.serialize_bare_item(hashlib.sha256(body).digest())


def _signature_base(values: Mapping[str, str], params: _sf.InnerList) -> bytes:
    names = [str(item.value) for item in params.items]
    lines = [f'"{name}": {values[name]}' for name in names]
    lines.append(f'"@signature-params": {_sf.serialize_member(params)}')
    return "\n".join(lines).encode("ascii")


def _component_values(
    *, method: str, authority: str, path: str, query: str, digest: str, chain: str
) -> Dict[str, str]:
    return {
        "@method": method.upper(),
        "@authority": normalize_authority(authority),
        "@path": path or "/",
        "@query": "?" + query,
        "content-digest": digest,
        CHAIN_HEADER: chain,
    }


def _chain_header(certs: Sequence[x509.Certificate]) -> str:
    return ", ".join(
        _sf.serialize_bare_item(c.public_bytes(serialization.Encoding.DER)) for c in certs
    )


# --------------------------------------------------------------------------- #
# Client side
# --------------------------------------------------------------------------- #


def sign_request(
    *,
    method: str,
    url: str,
    body: bytes = b"",
    certificate_chain: Union[str, bytes, Sequence[x509.Certificate]],
    private_key: ec.EllipticCurvePrivateKey,
    created: Optional[int] = None,
    expires_in: Optional[int] = DEFAULT_MAX_AGE,
    nonce: Optional[str] = None,
) -> Dict[str, str]:
    """Return the headers that sign this request with an AgentCert key.

    Add every returned header to the request, and send ``body`` byte for byte
    as signed.

    Args:
        method: HTTP method.
        url: Full request URL. Its host and port must be the name the server
            is configured to expect.
        body: Exact request body.
        certificate_chain: Your AgentCert, then any intermediates: PEM, or
            ``cryptography`` certificates.
        private_key: The AgentCert's EC P-256 private key.
        created: Signature time (Unix seconds). Defaults to now.
        expires_in: Seconds until the signature expires; ``None`` for no
            ``expires`` parameter.
        nonce: Unique per request. Generated if omitted.
    """
    if isinstance(certificate_chain, (str, bytes)):
        raw = (
            certificate_chain.encode("ascii")
            if isinstance(certificate_chain, str)
            else certificate_chain
        )
        certs = x509.load_pem_x509_certificates(raw)
    else:
        certs = list(certificate_chain)
    if not certs:
        raise ValueError("sign_request(): certificate_chain is empty")
    if not isinstance(private_key, ec.EllipticCurvePrivateKey) or not isinstance(
        private_key.curve, ec.SECP256R1
    ):
        raise ValueError("sign_request(): private_key must be an EC P-256 key")
    if certs[0].public_key() != private_key.public_key():
        raise ValueError("sign_request(): private_key does not match the certificate")

    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("sign_request(): url must be an absolute http(s) URL")
    created = int(time.time()) if created is None else created
    params: _sf.Params = {"created": created}
    if expires_in is not None:
        params["expires"] = created + expires_in
    params["nonce"] = nonce or secrets.token_urlsafe(24)
    params["alg"] = ALG
    params["tag"] = TAG
    covered = _sf.InnerList(tuple(_sf.Item(c, {}) for c in COMPONENTS), params)

    digest = content_digest(body)
    chain = _chain_header(certs)
    values = _component_values(
        method=method,
        authority=parts.netloc.rsplit("@", 1)[-1],
        path=parts.path,
        query=parts.query,
        digest=digest,
        chain=chain,
    )
    der = private_key.sign(_signature_base(values, covered), ec.ECDSA(hashes.SHA256()))
    r, s = decode_dss_signature(der)
    raw_sig = r.to_bytes(_P256_COORDINATE_BYTES, "big") + s.to_bytes(_P256_COORDINATE_BYTES, "big")

    return {
        "Content-Digest": digest,
        "AgentCert-Chain": chain,
        "Signature-Input": f"{LABEL}={_sf.serialize_member(covered)}",
        "Signature": f"{LABEL}={_sf.serialize_bare_item(raw_sig)}",
    }


# --------------------------------------------------------------------------- #
# Server side
# --------------------------------------------------------------------------- #


def verify_request_signature(
    *,
    method: str,
    authority: str,
    path: str,
    query: str,
    headers: Mapping[str, str],
    body: bytes,
    max_age: int = DEFAULT_MAX_AGE,
    now: Optional[float] = None,
) -> SignedRequest:
    """Check a request's AgentCert signature.

    Args:
        method: HTTP method.
        authority: This server's own host[:port], as clients address it.
            Never pass the request's ``Host`` header.
        path: Request path as received (percent-encoding intact).
        query: Query string without the ``?``; empty if none.
        headers: Request headers, keys lower-cased. Repeated headers must
            already be joined with ``", "``.
        body: Exact request body.
        max_age: Oldest acceptable ``created`` time, in seconds.
        now: Current Unix time. Defaults to now.

    Returns:
        The :class:`SignedRequest`. Replay protection (rejecting a reused
        nonce) is the caller's job; see ``SignedRequest.nonce``.

    Raises:
        SignatureError: missing, malformed, stale, or invalid.
    """
    now = time.time() if now is None else now
    sig_input = headers.get("signature-input")
    sig_value = headers.get("signature")
    chain_value = headers.get(CHAIN_HEADER)
    if not sig_input or not sig_value or not chain_value:
        raise SignatureError(
            "signature_missing",
            "send Signature-Input, Signature and AgentCert-Chain headers",
        )

    try:
        inputs = _sf.parse_dictionary(sig_input)
        signatures = _sf.parse_dictionary(sig_value)
        chain_members = _sf.parse_list(chain_value)
    except ValueError as exc:
        raise SignatureError("signature_malformed", str(exc)) from None

    covered = inputs.get(LABEL)
    signature = signatures.get(LABEL)
    if not isinstance(covered, _sf.InnerList):
        raise SignatureError("signature_malformed", f"no {LABEL!r} entry in Signature-Input")
    if not isinstance(signature, _sf.Item) or not isinstance(signature.value, bytes):
        raise SignatureError("signature_malformed", f"no {LABEL!r} entry in Signature")

    names = [item.value for item in covered.items]
    if (
        len(names) != len(COMPONENTS)
        or set(names) != set(COMPONENTS)
        or any(item.params for item in covered.items)
    ):
        raise SignatureError(
            "signature_components", f"the signature must cover exactly {', '.join(COMPONENTS)}"
        )

    params = covered.params
    if params.get("tag") != TAG:
        raise SignatureError("signature_malformed", f'tag must be "{TAG}"')
    if "alg" in params and params["alg"] != ALG:
        raise SignatureError("signature_malformed", f'alg must be "{ALG}"')
    unknown = set(params) - {"created", "expires", "nonce", "alg", "tag", "keyid"}
    if unknown:
        raise SignatureError("signature_malformed", f"unknown parameters {sorted(unknown)}")
    created = params.get("created")
    if isinstance(created, bool) or not isinstance(created, int):
        raise SignatureError("signature_malformed", "created is required")
    if created > now + CLOCK_SKEW:
        raise SignatureError("signature_stale", "created is in the future")
    if created < now - max_age - CLOCK_SKEW:
        raise SignatureError("signature_stale", f"signature is older than {max_age}s")
    expires = params.get("expires")
    if expires is not None:
        if isinstance(expires, bool) or not isinstance(expires, int):
            raise SignatureError("signature_malformed", "expires must be an integer")
        if expires < now - CLOCK_SKEW:
            raise SignatureError("signature_stale", "signature has expired")
    nonce = params.get("nonce")
    if not isinstance(nonce, str) or not 0 < len(nonce) <= _MAX_NONCE_LENGTH:
        raise SignatureError("signature_malformed", "nonce is required")

    digest_header = headers.get("content-digest", "")
    try:
        digests = _sf.parse_dictionary(digest_header)
    except ValueError:
        digests = {}
    sent = digests.get("sha-256")
    if not isinstance(sent, _sf.Item) or not isinstance(sent.value, bytes):
        raise SignatureError("digest_mismatch", "Content-Digest must carry a sha-256 value")
    if not hmac.compare_digest(sent.value, hashlib.sha256(body).digest()):
        raise SignatureError("digest_mismatch", "Content-Digest does not match the body")

    certs: List[x509.Certificate] = []
    for member in chain_members:
        if not isinstance(member, _sf.Item) or not isinstance(member.value, bytes):
            raise SignatureError("chain_malformed", "AgentCert-Chain must be DER byte sequences")
        try:
            certs.append(x509.load_der_x509_certificate(member.value))
        except ValueError:
            raise SignatureError(
                "chain_malformed", "AgentCert-Chain holds an invalid certificate"
            ) from None
    if not certs:
        raise SignatureError("chain_malformed", "AgentCert-Chain is empty")
    leaf = certs[0]
    public_key = leaf.public_key()
    if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(
        public_key.curve, ec.SECP256R1
    ):
        raise SignatureError("signature_invalid", "the certificate key is not EC P-256")

    raw_sig = signature.value
    if len(raw_sig) != 2 * _P256_COORDINATE_BYTES:
        raise SignatureError("signature_invalid", "ecdsa-p256-sha256 signatures are 64 bytes")
    der_sig = encode_dss_signature(
        int.from_bytes(raw_sig[:_P256_COORDINATE_BYTES], "big"),
        int.from_bytes(raw_sig[_P256_COORDINATE_BYTES:], "big"),
    )
    values = _component_values(
        method=method,
        authority=authority,
        path=path,
        query=query,
        digest=digest_header.strip(),
        chain=chain_value.strip(),
    )
    try:
        public_key.verify(der_sig, _signature_base(values, covered), ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        raise SignatureError(
            "signature_invalid", "the signature does not verify for this request"
        ) from None

    return SignedRequest(leaf=leaf, chain=certs[1:], nonce=nonce, created=created)
