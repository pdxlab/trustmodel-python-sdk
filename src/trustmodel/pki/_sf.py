"""The subset of RFC 8941 Structured Field Values that AgentCert request
signing uses (TRUS-1582).

Supported: Dictionaries and Lists whose members are Items or Inner Lists,
with Parameters. Bare Items: Integer, String, Token, Byte Sequence, Boolean.
Decimals are not supported (no AgentCert header uses them) and are rejected.

The parser is strict: anything RFC 8941 says must fail to parse raises
``ValueError``. Signature headers decide who gets in, so a lenient parser is
a bypass waiting to happen.
"""

from __future__ import annotations

import base64
import binascii
import string
from dataclasses import dataclass
from typing import Dict, List, Tuple, Union

BareItem = Union[int, str, bytes, bool, "Token"]
Params = Dict[str, BareItem]


@dataclass(frozen=True)
class Token:
    value: str


@dataclass(frozen=True)
class Item:
    value: BareItem
    params: Params


@dataclass(frozen=True)
class InnerList:
    items: Tuple[Item, ...]
    params: Params


Member = Union[Item, InnerList]

_KEY_FIRST = string.ascii_lowercase + "*"
_KEY_CHARS = string.ascii_lowercase + string.digits + "_-.*"
_TOKEN_FIRST = string.ascii_letters + "*"
_TOKEN_CHARS = string.ascii_letters + string.digits + "!#$%&'*+-.^_`|~:/"
_BASE64_CHARS = string.ascii_letters + string.digits + "+/="


class _Parser:
    def __init__(self, text: str) -> None:
        if any(ord(c) > 0x7E or (ord(c) < 0x20 and c != "\t") for c in text):
            raise ValueError("structured field contains non-ASCII or control characters")
        self.s = text.strip(" ")
        self.i = 0

    def done(self) -> bool:
        return self.i >= len(self.s)

    def peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def skip_sp(self) -> None:
        while self.peek() == " ":
            self.i += 1

    def skip_ows(self) -> None:
        while self.peek() in (" ", "\t") and self.peek():
            self.i += 1

    def expect(self, char: str) -> None:
        if self.peek() != char:
            raise ValueError(f"expected {char!r} at offset {self.i}")
        self.i += 1

    # -- top-level -------------------------------------------------------- #

    def dictionary(self) -> Dict[str, Member]:
        out: Dict[str, Member] = {}
        while not self.done():
            key = self.key()
            if self.peek() == "=":
                self.i += 1
                out[key] = self.member()
            else:
                out[key] = Item(True, self.params())
            if not self._after_member():
                break
        return out

    def list(self) -> List[Member]:
        out: List[Member] = []
        while not self.done():
            out.append(self.member())
            if not self._after_member():
                break
        return out

    def _after_member(self) -> bool:
        self.skip_ows()
        if self.done():
            return False
        self.expect(",")
        self.skip_ows()
        if self.done():
            raise ValueError("trailing comma")
        return True

    # -- members ---------------------------------------------------------- #

    def member(self) -> Member:
        if self.peek() == "(":
            return self.inner_list()
        return Item(self.bare_item(), self.params())

    def inner_list(self) -> InnerList:
        self.expect("(")
        items: List[Item] = []
        while True:
            self.skip_sp()
            if self.peek() == ")":
                self.i += 1
                return InnerList(tuple(items), self.params())
            items.append(Item(self.bare_item(), self.params()))
            if self.peek() not in (" ", ")"):
                raise ValueError(f"bad inner list at offset {self.i}")

    def params(self) -> Params:
        out: Params = {}
        while self.peek() == ";":
            self.i += 1
            self.skip_sp()
            key = self.key()
            value: BareItem = True
            if self.peek() == "=":
                self.i += 1
                value = self.bare_item()
            out[key] = value
        return out

    def key(self) -> str:
        if self.peek() == "" or self.peek() not in _KEY_FIRST:
            raise ValueError(f"bad key at offset {self.i}")
        start = self.i
        while self.peek() and self.peek() in _KEY_CHARS:
            self.i += 1
        return self.s[start : self.i]

    # -- bare items ------------------------------------------------------- #

    def bare_item(self) -> BareItem:
        c = self.peek()
        if c == "-" or c.isdigit():
            return self.integer()
        if c == '"':
            return self.string()
        if c == ":":
            return self.byte_sequence()
        if c == "?":
            return self.boolean()
        if c and c in _TOKEN_FIRST:
            return self.token()
        raise ValueError(f"unexpected {c!r} at offset {self.i}")

    def integer(self) -> int:
        start = self.i
        if self.peek() == "-":
            self.i += 1
        digits = self.i
        while self.peek().isdigit():
            self.i += 1
        if self.i == digits:
            raise ValueError("integer has no digits")
        if self.peek() == ".":
            raise ValueError("decimals are not supported")
        if self.i - digits > 15:
            raise ValueError("integer has more than 15 digits")
        return int(self.s[start : self.i])

    def string(self) -> str:
        self.expect('"')
        out: List[str] = []
        while True:
            c = self.peek()
            if c == "":
                raise ValueError("unterminated string")
            self.i += 1
            if c == '"':
                return "".join(out)
            if c == "\\":
                nxt = self.peek()
                if nxt not in ('"', "\\"):
                    raise ValueError("bad escape in string")
                self.i += 1
                out.append(nxt)
            elif c == "\t":
                raise ValueError("tab in string")
            else:
                out.append(c)

    def token(self) -> Token:
        start = self.i
        self.i += 1
        while self.peek() and self.peek() in _TOKEN_CHARS:
            self.i += 1
        return Token(self.s[start : self.i])

    def byte_sequence(self) -> bytes:
        self.expect(":")
        end = self.s.find(":", self.i)
        if end < 0:
            raise ValueError("unterminated byte sequence")
        chunk = self.s[self.i : end]
        if any(c not in _BASE64_CHARS for c in chunk):
            raise ValueError("bad base64 in byte sequence")
        self.i = end + 1
        try:
            return base64.b64decode(chunk, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("bad base64 in byte sequence") from None

    def boolean(self) -> bool:
        self.expect("?")
        c = self.peek()
        if c not in ("0", "1"):
            raise ValueError("bad boolean")
        self.i += 1
        return c == "1"


def parse_dictionary(text: str) -> Dict[str, Member]:
    return _Parser(text).dictionary()


def parse_list(text: str) -> List[Member]:
    return _Parser(text).list()


# --------------------------------------------------------------------------- #
# Serializing
# --------------------------------------------------------------------------- #


def serialize_bare_item(value: BareItem) -> str:
    if isinstance(value, bool):
        return "?1" if value else "?0"
    if isinstance(value, int):
        if abs(value) > 999_999_999_999_999:
            raise ValueError("integer out of range")
        return str(value)
    if isinstance(value, Token):
        return value.value
    if isinstance(value, bytes):
        return ":" + base64.b64encode(value).decode("ascii") + ":"
    if isinstance(value, str):
        if any(ord(c) < 0x20 or ord(c) > 0x7E for c in value):
            raise ValueError("string contains non-printable characters")
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    raise TypeError(f"cannot serialize {type(value).__name__}")


def serialize_params(params: Params) -> str:
    out = []
    for key, value in params.items():
        out.append(";" + key if value is True else f";{key}={serialize_bare_item(value)}")
    return "".join(out)


def serialize_member(member: Member) -> str:
    if isinstance(member, InnerList):
        inner = " ".join(
            serialize_bare_item(item.value) + serialize_params(item.params) for item in member.items
        )
        return f"({inner})" + serialize_params(member.params)
    return serialize_bare_item(member.value) + serialize_params(member.params)
