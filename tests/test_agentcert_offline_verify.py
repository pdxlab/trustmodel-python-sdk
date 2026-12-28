"""Offline AgentCert verification tests (TRUS-1575).

Builds a throwaway root -> issuing CA -> agent leaf (with the same custom-OID
trust extensions the gateway CAS backend stamps) and checks the SDK verifier.
Skipped unless the ``verify`` extra (cryptography) is installed.
"""

import datetime

import pytest

pytest.importorskip("cryptography")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.x509.oid import NameOID  # noqa: E402

from trustmodel import agentcert_pki as pki  # noqa: E402

UTC = datetime.timezone.utc


def _der_utf8(value: str) -> bytes:
    body = value.encode()
    if len(body) < 0x80:
        return b"\x0c" + bytes([len(body)]) + body
    length = len(body)
    out = bytearray()
    while length:
        out.insert(0, length & 0xFF)
        length >>= 8
    return b"\x0c" + bytes([0x80 | len(out)]) + bytes(out) + body


def _name(cn):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _ca(subject_cn, *, signer_key=None, signer_name=None, is_ca=True):
    key = ec.generate_private_key(ec.SECP256R1())
    subject = _name(subject_cn)
    issuer = signer_name or subject
    signing_key = signer_key or key
    now = datetime.datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=is_ca, path_length=None), critical=True)
        .sign(signing_key, hashes.SHA256())
    )
    return key, cert


def _leaf(ans_name, issuing_key, issuing_cert, *, score="88.00", level="OV",
          not_after_days=90, dims='{"accuracy":80.0,"safety":90.0}',
          turl="https://api.trustmodel.ai/v1/agentcert/transparency/deadbeef"):
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.datetime.now(UTC)
    arc = pki.OID_ARC
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(ans_name))
        .issuer_name(issuing_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=not_after_days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"ans:{ans_name}")]),
            critical=False,
        )
        .add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(arc + ".1"), _der_utf8(score)), critical=False)
        .add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(arc + ".2"), _der_utf8(level)), critical=False)
        .add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(arc + ".3"), _der_utf8(turl)), critical=False)
        .add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier(arc + ".4"), _der_utf8(dims)), critical=False)
    )
    return builder.sign(issuing_key, hashes.SHA256()).public_bytes(
        serialization.Encoding.PEM
    ).decode()


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture
def pki_chain():
    root_key, root = _ca("TrustModel Agent Trust Root")
    iss_key, iss = _ca("TrustModel AgentCert Issuing CA", signer_key=root_key, signer_name=root.subject)
    return root_key, root, iss_key, iss


def test_valid_leaf_verifies_and_parses_extensions(pki_chain):
    _rk, root, iss_key, iss = pki_chain
    leaf = _leaf("acme.support-bot.v1", iss_key, iss)

    res = pki.verify_certificate(leaf, chain_pem=_pem(iss), root_pem=_pem(root))

    assert res.verified is True
    assert res.chain_verified is True
    assert res.offline is True
    assert res.status == "active"
    assert res.trust_score == 88.0
    assert res.validation_level == "OV"
    assert res.ans_name == "acme.support-bot.v1"
    assert res.transparency_url.endswith("/deadbeef")
    assert res.dimension_scores == {"accuracy": 80.0, "safety": 90.0}


def test_wrong_root_fails_chain(pki_chain):
    _rk, _root, iss_key, iss = pki_chain
    leaf = _leaf("acme.bot.v1", iss_key, iss)
    other_key, other_root = _ca("Someone Else Root")

    res = pki.verify_certificate(leaf, chain_pem=_pem(iss), root_pem=_pem(other_root))

    assert res.chain_verified is False
    assert res.verified is False


def test_expired_leaf_is_not_verified(pki_chain):
    _rk, root, iss_key, iss = pki_chain
    leaf = _leaf("acme.bot.v1", iss_key, iss, not_after_days=-1)

    res = pki.verify_certificate(leaf, chain_pem=_pem(iss), root_pem=_pem(root))

    assert res.status == "expired"
    assert res.verified is False


def test_missing_trust_anchor_raises(monkeypatch, pki_chain):
    _rk, _root, iss_key, iss = pki_chain
    leaf = _leaf("acme.bot.v1", iss_key, iss)
    monkeypatch.delenv(pki._ROOT_ENV, raising=False)
    monkeypatch.setattr(pki, "_PACKAGED_ROOT", "/nonexistent/root.pem")

    with pytest.raises(pki.TrustAnchorError):
        pki.verify_certificate(leaf, chain_pem=_pem(iss))


def test_der_utf8_roundtrip_long_and_short():
    assert pki._der_read_utf8(_der_utf8("hi")) == "hi"
    assert pki._der_read_utf8(_der_utf8("x" * 300)) == "x" * 300
