"""Tests for offline AgentCert verification (TRUS-1575).

Each test builds a throwaway PKI shaped like what GCP CAS issues for
AgentCert (root -> issuing CA -> leaf with an ``ans:`` URI SAN, clientAuth
EKU, a CRL distribution point and the custom-OID trust extensions; see
aurora-gateway ``agentcert/services/cas.py``). HTTP goes to a fake session,
so nothing touches the network.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Dict, List, Optional, Tuple

import pytest

pytest.importorskip("cryptography.x509.verification")

from cryptography import x509  # noqa: E402
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID  # noqa: E402

from trustmodel.pki import ERROR, FAIL, PASS, SKIPPED, TrustAnchorError  # noqa: E402
from trustmodel.pki import verify as verify_module  # noqa: E402
from trustmodel.pki._der import (  # noqa: E402
    decode_string_or_integer,
    decode_utf8_string,
    read_tlv,
)

verify_agentcert = verify_module.verify_agentcert

NOW = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.timezone.utc)
ARC = "1.3.6.1.4.1.58888.1"
CRL_URL = "http://crl.example.test/agentcert-issuing.crl"
API = "https://api.example.test"
LOG_SERIAL = "5d46c03ced766dc25756c751cda1af48"
ANS = "apexon-agent01"


# --------------------------------------------------------------------------- #
# Test PKI
# --------------------------------------------------------------------------- #


def _name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def _utf8(value: str) -> bytes:
    body = value.encode()
    assert len(body) < 0x80
    return b"\x0c" + bytes([len(body)]) + body


def _ca(cn, key, issuer_cn, issuer_key, pathlen, days=3650):
    builder = (
        x509.CertificateBuilder()
        .subject_name(_name(cn))
        .issuer_name(_name(issuer_cn))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - dt.timedelta(days=30))
        .not_valid_after(NOW + dt.timedelta(days=days))
        .add_extension(x509.BasicConstraints(ca=True, path_length=pathlen), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
    )
    if issuer_key is not key:
        builder = builder.add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
            critical=False,
        )
    return builder.sign(issuer_key, hashes.SHA256())


class PKI:
    def __init__(self) -> None:
        self.root_key = _key()
        self.root = _ca(
            "Test Agent Trust Root", self.root_key, "Test Agent Trust Root", self.root_key, 1
        )
        self.issuing_key = _key()
        self.issuing = _ca(
            "Test AgentCert Issuing CA", self.issuing_key, "Test Agent Trust Root", self.root_key, 0
        )

    def leaf(
        self,
        *,
        ans: Optional[str] = ANS,
        extensions: Optional[Dict[int, bytes]] = None,
        crl_url: Optional[str] = CRL_URL,
        eku: Optional[List[x509.ObjectIdentifier]] = None,
        not_after: Optional[dt.datetime] = None,
        signer: Optional[Tuple[x509.Certificate, ec.EllipticCurvePrivateKey]] = None,
        key: Optional[ec.EllipticCurvePrivateKey] = None,
    ) -> x509.Certificate:
        issuer, issuer_key = signer or (self.issuing, self.issuing_key)
        key = key or _key()
        if extensions is None:
            extensions = {
                1: _utf8("76.00"),
                2: _utf8("DV"),
                3: _utf8(f"https://api.trustmodel.ai/v1/agentcert/transparency/{LOG_SERIAL}"),
                4: _utf8(json.dumps({"safety": 80.5, "privacy": 71}, sort_keys=True)),
            }
        builder = (
            x509.CertificateBuilder()
            .subject_name(_name(ans or "no-ans"))
            .issuer_name(issuer.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(NOW - dt.timedelta(hours=1))
            .not_valid_after(not_after or NOW + dt.timedelta(days=90))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(True, False, False, False, False, False, False, False, False),
                critical=True,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                critical=False,
            )
        )
        sans: List[x509.GeneralName] = [x509.DNSName("agent.example.test")]
        if ans is not None:
            sans.append(x509.UniformResourceIdentifier(f"ans:{ans}"))
        builder = builder.add_extension(x509.SubjectAlternativeName(sans), critical=False)
        builder = builder.add_extension(
            x509.ExtendedKeyUsage(eku or [ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False
        )
        if crl_url:
            builder = builder.add_extension(
                x509.CRLDistributionPoints(
                    [
                        x509.DistributionPoint(
                            [x509.UniformResourceIdentifier(crl_url)], None, None, None
                        )
                    ]
                ),
                critical=False,
            )
        for sub, value in extensions.items():
            builder = builder.add_extension(
                x509.UnrecognizedExtension(x509.ObjectIdentifier(f"{ARC}.{sub}"), value),
                critical=False,
            )
        return builder.sign(issuer_key, hashes.SHA256())

    def crl(
        self,
        revoked: Tuple[x509.Certificate, ...] = (),
        *,
        signer_key: Optional[ec.EllipticCurvePrivateKey] = None,
        next_update: Optional[dt.datetime] = None,
        extension: Optional[x509.ExtensionType] = None,
    ) -> bytes:
        builder = (
            x509.CertificateRevocationListBuilder()
            .issuer_name(self.issuing.subject)
            .last_update(NOW - dt.timedelta(hours=1))
            .next_update(next_update or NOW + dt.timedelta(days=1))
        )
        for cert in revoked:
            builder = builder.add_revoked_certificate(
                x509.RevokedCertificateBuilder()
                .serial_number(cert.serial_number)
                .revocation_date(NOW - dt.timedelta(minutes=30))
                .build()
            )
        if extension is not None:
            builder = builder.add_extension(extension, critical=True)
        crl = builder.sign(signer_key or self.issuing_key, hashes.SHA256())
        return crl.public_bytes(serialization.Encoding.DER)


def _log_body(serial=LOG_SERIAL, ans=ANS, revoked=False) -> bytes:
    entries = [{"sequence": 39729, "action": "issue", "cert_serial": serial, "ans_name": ans}]
    if revoked:
        entries.append(
            {"sequence": 39800, "action": "revoke", "cert_serial": serial, "ans_name": ans}
        )
    return json.dumps({"found": True, "serial": serial, "entries": entries}).encode()


class _Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status_code = status
        self._body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def iter_content(self, chunk_size: int = 1):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i : i + chunk_size]


class FakeSession:
    """Maps URL -> (status, body), or URL -> Exception to raise."""

    def __init__(self, routes: Dict[str, object]) -> None:
        self.routes = routes
        self.requested: List[str] = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        assert kwargs.get("allow_redirects") is False
        route = self.routes.get(url)
        if route is None:
            return _Response(404, b"")
        if isinstance(route, Exception):
            raise route
        status, body = route  # type: ignore[misc]
        return _Response(status, body)


LOG_URL = f"{API}/v1/agentcert/transparency/{LOG_SERIAL}/"


@pytest.fixture(scope="module")
def pki() -> PKI:
    return PKI()


def _session(pki: PKI, *, crl: Optional[bytes] = None, log: Optional[object] = None) -> FakeSession:
    return FakeSession(
        {
            CRL_URL: (200, crl if crl is not None else pki.crl()),
            LOG_URL: log if log is not None else (200, _log_body()),
        }
    )


def _verify(pki: PKI, leaf: x509.Certificate, session: Optional[FakeSession] = None, **kwargs):
    kwargs.setdefault("chain", [pki.issuing])
    kwargs.setdefault("trust_roots", [pki.root])
    kwargs.setdefault("api_base_url", API)
    kwargs.setdefault("at", NOW)
    return verify_agentcert(leaf, session=session or _session(pki), **kwargs)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Happy path
# --------------------------------------------------------------------------- #


def test_valid_cert_passes_every_check_and_exposes_claims(pki):
    result = _verify(pki, pki.leaf(), expected_ans_name=ANS)

    assert result.valid, result.errors
    assert {name: check.status for name, check in result.checks.items()} == {
        "chain": PASS,
        "identity": PASS,
        "extensions": PASS,
        "revocation": PASS,
        "transparency": PASS,
    }
    assert result.ans_name == ANS
    assert result.trust_score == 76.0
    assert result.validation_level == "DV"
    assert result.dimension_scores == {"privacy": 71.0, "safety": 80.5}
    assert result.log_serial == LOG_SERIAL
    assert result.errors == []


def test_accepts_pem_bundle_with_leaf_then_chain(pki):
    leaf = pki.leaf()
    bundle = b"".join(c.public_bytes(serialization.Encoding.PEM) for c in (leaf, pki.issuing))

    result = _verify(pki, bundle.decode(), chain=None)

    assert result.valid, result.errors


def test_accepts_der(pki):
    der = pki.leaf().public_bytes(serialization.Encoding.DER)
    assert _verify(pki, der).valid


def test_ans_v2_name_keeps_its_scheme(pki):
    name = "ans://v1.0.0.corn-futures.aginttest.net"
    session = _session(pki, log=(200, _log_body(ans=name)))
    result = _verify(pki, pki.leaf(ans=name), session, expected_ans_name=name)
    assert result.valid, result.errors
    assert result.ans_name == name


def test_integer_score_is_accepted(pki):
    exts = {1: b"\x02\x01\x4c", 2: _utf8("EV"), 3: _utf8(f"https://x/{LOG_SERIAL}")}
    result = _verify(pki, pki.leaf(extensions=exts))
    assert result.valid, result.errors
    assert result.trust_score == 76.0
    assert result.dimension_scores is None


# --------------------------------------------------------------------------- #
# Chain
# --------------------------------------------------------------------------- #


def test_untrusted_root_fails_and_hides_claims(pki):
    other = PKI()
    session = _session(pki)

    result = _verify(pki, other.leaf(), session, chain=[other.issuing])

    assert not result.valid
    assert result.checks["chain"].status == FAIL
    for name in ("identity", "extensions", "revocation", "transparency"):
        assert result.checks[name].status == SKIPPED
    assert result.ans_name is None and result.trust_score is None
    assert session.requested == []  # never follow URLs from an unvalidated cert


def test_leaf_cannot_act_as_an_intermediate(pki):
    """An agent holds its leaf's private key (CAS returns it for mTLS). It must
    not be able to sign a leaf for another agent that chains through its own."""
    agent_key = _key()
    agent_leaf = pki.leaf(key=agent_key)
    forged = pki.leaf(ans="helpbot.cisco.com", signer=(agent_leaf, agent_key))

    result = _verify(pki, forged, chain=[agent_leaf, pki.issuing])

    assert result.checks["chain"].status == FAIL
    assert not result.valid
    assert result.trust_score is None


def test_missing_intermediate_fails(pki):
    assert _verify(pki, pki.leaf(), chain=None).checks["chain"].status == FAIL


def test_expired_cert_fails(pki):
    leaf = pki.leaf(not_after=NOW + dt.timedelta(days=1))
    result = _verify(pki, leaf, at=NOW + dt.timedelta(days=2))
    assert result.checks["chain"].status == FAIL


def test_cert_whose_eku_excludes_client_auth_fails(pki):
    leaf = pki.leaf(eku=[ExtendedKeyUsageOID.SERVER_AUTH])
    assert _verify(pki, leaf).checks["chain"].status == FAIL


def test_naive_verification_time_is_rejected(pki):
    with pytest.raises(ValueError, match="timezone-aware"):
        _verify(pki, pki.leaf(), at=NOW.replace(tzinfo=None))


def test_garbage_input_raises_value_error(pki):
    with pytest.raises(ValueError):
        _verify(pki, "not a certificate")


def test_no_bundled_root_raises(pki, tmp_path, monkeypatch):
    monkeypatch.setattr(verify_module, "_ANCHOR_DIR", tmp_path)
    with pytest.raises(TrustAnchorError):
        verify_agentcert(pki.leaf(), at=NOW)


def test_bundled_root_and_intermediate_are_used(pki, tmp_path, monkeypatch):
    (tmp_path / "agentcert-roots.pem").write_bytes(
        pki.root.public_bytes(serialization.Encoding.PEM)
    )
    (tmp_path / "agentcert-intermediates.pem").write_bytes(
        pki.issuing.public_bytes(serialization.Encoding.PEM)
    )
    monkeypatch.setattr(verify_module, "_ANCHOR_DIR", tmp_path)

    result = verify_agentcert(pki.leaf(), session=_session(pki), api_base_url=API, at=NOW)  # type: ignore[arg-type]

    assert result.valid, result.errors


# --------------------------------------------------------------------------- #
# Identity
# --------------------------------------------------------------------------- #


def test_wrong_expected_name_fails(pki):
    result = _verify(pki, pki.leaf(), expected_ans_name="someone-else")
    assert not result.valid
    assert result.checks["identity"].status == FAIL


def test_cert_without_ans_san_fails(pki):
    result = _verify(pki, pki.leaf(ans=None))
    assert result.checks["identity"].status == FAIL
    assert result.checks["transparency"].status == SKIPPED
    assert not result.valid


# --------------------------------------------------------------------------- #
# Trust extensions
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "exts",
    [
        {2: _utf8("DV")},  # no score
        {1: _utf8("76.00")},  # no level
        {1: _utf8("high"), 2: _utf8("DV")},
        {1: _utf8("101"), 2: _utf8("DV")},
        {1: _utf8("nan"), 2: _utf8("DV")},
        {1: _utf8("76.00"), 2: _utf8("XV")},
        {1: _utf8("76.00"), 2: _utf8("DV"), 4: _utf8("[1, 2]")},
        {1: _utf8("76.00"), 2: _utf8("DV"), 4: _utf8('{"safety": true}')},
        {1: b'{"value": 76}', 2: _utf8("DV")},  # raw JSON, as the CI/CD issuer writes
    ],
)
def test_bad_trust_extensions_fail(pki, exts):
    result = _verify(pki, pki.leaf(extensions=exts), check_transparency=False)
    assert result.checks["extensions"].status == FAIL
    assert not result.valid


def test_custom_oid_arc(pki):
    result = _verify(pki, pki.leaf(), oid_arc="1.3.6.1.4.1.99999.1", check_transparency=False)
    assert result.checks["extensions"].status == FAIL


# --------------------------------------------------------------------------- #
# Revocation
# --------------------------------------------------------------------------- #


def test_revoked_cert_fails(pki):
    leaf = pki.leaf()
    result = _verify(pki, leaf, _session(pki, crl=pki.crl((leaf,))))
    assert result.checks["revocation"].status == FAIL
    assert not result.valid


def test_crl_signed_by_another_key_is_unusable(pki):
    result = _verify(pki, pki.leaf(), _session(pki, crl=pki.crl(signer_key=_key())))
    assert result.checks["revocation"].status == ERROR
    assert not result.valid


def test_stale_crl_is_unusable(pki):
    crl = pki.crl(next_update=NOW - dt.timedelta(minutes=1))
    assert _verify(pki, pki.leaf(), _session(pki, crl=crl)).checks["revocation"].status == ERROR


def test_ca_only_crl_is_unusable(pki):
    idp = x509.IssuingDistributionPoint(
        full_name=None,
        relative_name=None,
        only_contains_user_certs=False,
        only_contains_ca_certs=True,
        only_some_reasons=None,
        indirect_crl=False,
        only_contains_attribute_certs=False,
    )
    crl = pki.crl(extension=idp)
    assert _verify(pki, pki.leaf(), _session(pki, crl=crl)).checks["revocation"].status == ERROR


def test_unreachable_crl_fails_closed(pki):
    import requests

    session = FakeSession({CRL_URL: requests.ConnectionError("down"), LOG_URL: (200, _log_body())})
    result = _verify(pki, pki.leaf(), session)
    assert result.checks["revocation"].status == ERROR
    assert not result.valid


def test_oversized_crl_is_rejected(pki, monkeypatch):
    monkeypatch.setattr(verify_module, "_MAX_CRL_BYTES", 10)
    assert _verify(pki, pki.leaf()).checks["revocation"].status == ERROR


def test_cert_without_crl_dp_fails_closed(pki):
    result = _verify(pki, pki.leaf(crl_url=None))
    assert result.checks["revocation"].status == ERROR
    assert not result.valid


def test_revocation_check_can_be_skipped(pki):
    result = _verify(pki, pki.leaf(crl_url=None), check_revocation=False)
    assert result.checks["revocation"].status == SKIPPED
    assert result.valid


# --------------------------------------------------------------------------- #
# Transparency log
# --------------------------------------------------------------------------- #


def test_log_lookup_uses_api_base_not_the_url_in_the_cert(pki):
    session = _session(pki)
    _verify(pki, pki.leaf(), session)
    assert LOG_URL in session.requested
    assert not any("api.trustmodel.ai" in url for url in session.requested)


def test_cert_missing_from_log_fails(pki):
    result = _verify(pki, pki.leaf(), _session(pki, log=(404, b'{"found": false}')))
    assert result.checks["transparency"].status == FAIL


def test_log_revocation_fails(pki):
    result = _verify(pki, pki.leaf(), _session(pki, log=(200, _log_body(revoked=True))))
    assert result.checks["transparency"].status == FAIL


def test_log_entry_for_another_agent_fails(pki):
    result = _verify(pki, pki.leaf(), _session(pki, log=(200, _log_body(ans="impostor"))))
    assert result.checks["transparency"].status == FAIL


def test_log_server_error_fails_closed(pki):
    result = _verify(pki, pki.leaf(), _session(pki, log=(503, b"")))
    assert result.checks["transparency"].status == ERROR
    assert not result.valid


def test_cert_without_log_url_fails(pki):
    exts = {1: _utf8("76.00"), 2: _utf8("DV")}
    assert _verify(pki, pki.leaf(extensions=exts)).checks["transparency"].status == FAIL


def test_log_check_can_be_skipped(pki):
    session = _session(pki)
    result = _verify(pki, pki.leaf(), session, check_transparency=False)
    assert result.checks["transparency"].status == SKIPPED
    assert result.valid
    assert LOG_URL not in session.requested


# --------------------------------------------------------------------------- #
# DER helpers
# --------------------------------------------------------------------------- #


def test_der_long_form_length():
    body = b"a" * 200
    assert decode_utf8_string(b"\x0c\x81\xc8" + body) == "a" * 200


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"\x0c",
        b"\x0c\x02a",  # short
        b"\x0c\x01ab",  # trailing byte
        b"\x0c\x81\x01a",  # non-minimal length
        b"\x04\x01a",  # wrong tag
    ],
)
def test_der_rejects_malformed(data):
    with pytest.raises(ValueError):
        decode_utf8_string(data)


def test_der_integer():
    assert decode_string_or_integer(b"\x02\x01\x4c") == 76
    assert decode_string_or_integer(b"\x02\x02\x00\x80") == 128
    with pytest.raises(ValueError):
        decode_string_or_integer(b"\x02\x02\x00\x01")  # non-minimal
    with pytest.raises(ValueError):
        decode_string_or_integer(b"\x02\x00")


def test_read_tlv_rejects_multibyte_tag():
    with pytest.raises(ValueError):
        read_tlv(b"\x1f\x01\x00")
