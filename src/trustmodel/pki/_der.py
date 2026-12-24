"""The few DER decoders AgentCert's trust extensions need (TRUS-1575).

The issuer writes each trust extension as a single ASN.1 value inside the
extension's OCTET STRING. Today every value is a UTF8String (see
aurora-gateway ``agentcert/services/cas.py``); ``standards.md`` describes the
score as an INTEGER, so INTEGER is accepted too, in case the issuer moves to it.

Decoding is strict on purpose: one TLV, minimal length, no trailing bytes.
These values come out of a certificate we have already chain-validated, so a
malformed one means an issuer bug, and we would rather fail than guess.
"""

from __future__ import annotations

from typing import Tuple, Union

TAG_INTEGER = 0x02
TAG_UTF8_STRING = 0x0C


def read_tlv(data: bytes) -> Tuple[int, bytes]:
    """Return ``(tag, contents)`` for a buffer holding exactly one DER TLV."""
    if len(data) < 2:
        raise ValueError("DER value is too short")
    tag = data[0]
    if tag & 0x1F == 0x1F:
        raise ValueError("multi-byte DER tags are not supported")
    first = data[1]
    offset = 2
    if first & 0x80:
        count = first & 0x7F
        if count == 0 or count > 4:
            raise ValueError("unsupported DER length encoding")
        if len(data) < offset + count:
            raise ValueError("DER length is truncated")
        length = int.from_bytes(data[offset : offset + count], "big")
        if length < 0x80 or data[offset] == 0:
            raise ValueError("DER length is not minimally encoded")
        offset += count
    else:
        length = first
    if len(data) != offset + length:
        raise ValueError("DER value length does not match its contents")
    return tag, data[offset:]


def decode_utf8_string(data: bytes) -> str:
    tag, body = read_tlv(data)
    if tag != TAG_UTF8_STRING:
        raise ValueError(f"expected a UTF8String, got tag 0x{tag:02x}")
    return body.decode("utf-8")


def decode_string_or_integer(data: bytes) -> Union[str, int]:
    """Decode a UTF8String or an INTEGER."""
    tag, body = read_tlv(data)
    if tag == TAG_UTF8_STRING:
        return body.decode("utf-8")
    if tag == TAG_INTEGER:
        if not body:
            raise ValueError("empty DER INTEGER")
        if len(body) > 1 and (
            (body[0] == 0x00 and not body[1] & 0x80) or (body[0] == 0xFF and body[1] & 0x80)
        ):
            raise ValueError("DER INTEGER is not minimally encoded")
        return int.from_bytes(body, "big", signed=True)
    raise ValueError(f"expected a UTF8String or INTEGER, got tag 0x{tag:02x}")
