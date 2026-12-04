"""Byte-for-byte differential oracle from pinned pre-optimization encoder."""

from __future__ import annotations

import hashlib
import random
from collections import UserDict
from collections.abc import Mapping
from typing import Any

import pytest

from intent_resolution_runtime.canonical import canonical_json_bytes, parse_json_object
from intent_resolution_runtime.errors import SerializationError


def _legacy_require_unicode_scalars(value: str, *, field: str) -> None:
    for character in value:
        codepoint = ord(character)
        if 0xD800 <= codepoint <= 0xDFFF:
            raise SerializationError(f"{field} contains a Unicode surrogate code point")


def _legacy_encode_string(value: str) -> str:
    _legacy_require_unicode_scalars(value, field="canonical string")
    encoded: list[str] = ['"']
    for character in value:
        codepoint = ord(character)
        if character == '"':
            encoded.append('\\"')
        elif character == "\\":
            encoded.append("\\\\")
        elif codepoint < 0x20:
            encoded.append(f"\\u{codepoint:04x}")
        else:
            encoded.append(character)
    encoded.append('"')
    return "".join(encoded)


def _legacy_encode_value(value: object) -> str:
    if isinstance(value, str):
        return _legacy_encode_string(value)
    if isinstance(value, Mapping):
        keys = list(value.keys())
        if not all(isinstance(key, str) for key in keys):
            raise SerializationError("canonical object keys must be strings")
        for key in keys:
            _legacy_require_unicode_scalars(key, field="canonical object key")
        return (
            "{"
            + ",".join(
                f"{_legacy_encode_string(key)}:{_legacy_encode_value(value[key])}"
                for key in sorted(keys)
            )
            + "}"
        )
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(_legacy_encode_value(item) for item in value) + "]"
    raise SerializationError(
        "M1.2 canonical domain supports only objects, arrays, and Unicode scalar strings"
    )


def legacy_canonical_json_bytes(value: Mapping[str, Any]) -> bytes:
    """Serialize the M1 object/array/string canonical domain to deterministic UTF-8 bytes."""
    if not isinstance(value, Mapping):
        raise SerializationError("top-level canonical value must be an object")
    return _legacy_encode_value(value).encode("utf-8")


def assert_same(value: Any) -> None:
    expected = legacy_canonical_json_bytes(value)
    actual = canonical_json_bytes(value)
    assert actual == expected
    assert hashlib.sha256(actual).digest() == hashlib.sha256(expected).digest()


def test_every_unicode_scalar_in_chunks() -> None:
    for start in range(0, 0x110000, 4096):
        chars = "".join(
            chr(code)
            for code in range(start, min(start + 4096, 0x110000))
            if not 0xD800 <= code <= 0xDFFF
        )
        assert_same({chars: [chars]})


def test_every_surrogate_in_keys_and_values() -> None:
    for code in range(0xD800, 0xE000):
        bad = "prefix" + chr(code) + "suffix"
        for value in ({bad: ""}, {"key": bad}, {"nested": [{bad: ""}]}):
            with pytest.raises(SerializationError) as old:
                legacy_canonical_json_bytes(value)
            with pytest.raises(SerializationError) as new:
                canonical_json_bytes(value)
            assert str(new.value) == str(old.value)


def test_control_escapes_and_ordering() -> None:
    assert canonical_json_bytes({"z": "\n\t\r\b\f", "a": '"\\/'}) == (
        b'{"a":"\\"\\\\/","z":"\\u000a\\u0009\\u000d\\u0008\\u000c"}'
    )
    assert_same(
        {"e\u0301": "e\u0301", "\u00e9": "\u00e9", "\U00010000": "\u2028", "\uffff": "\u2029"}
    )


def test_random_nested_differential() -> None:
    rng = random.Random(731904)
    alphabet = "abc012_:\"\\/" + "".join(map(chr, range(32))) + "Кыргызча日本語é🙂\u2028"

    def string() -> str:
        return "".join(rng.choices(alphabet, k=rng.randrange(33)))

    def node(depth: int) -> Any:
        if depth == 0:
            return string()
        kind = rng.randrange(4)
        if kind == 0:
            return string()
        if kind == 1:
            return [node(depth - 1) for _ in range(rng.randrange(4))]
        if kind == 2:
            return tuple(node(depth - 1) for _ in range(rng.randrange(4)))
        return {string(): node(depth - 1) for _ in range(rng.randrange(4))}

    for _ in range(6000):
        value = {string(): node(4), "anchor": node(3)}
        assert_same(value)
        assert_same(UserDict(value))


@pytest.mark.parametrize(
    "value", [None, True, 1, 1.0, b"x", [], {"x": None}, {"x": [False]}, {1: "x"}, {"x": {"a": 7}}]
)
def test_unsupported_domain_unchanged(value: Any) -> None:
    with pytest.raises(SerializationError) as old:
        legacy_canonical_json_bytes(value)
    with pytest.raises(SerializationError) as new:
        canonical_json_bytes(value)
    assert str(new.value) == str(old.value)


class IteratedString(str):
    def __iter__(self):
        return iter('custom\n"\\')


def test_string_subclass_and_mapping_fallback() -> None:
    assert_same(UserDict({IteratedString("key"): IteratedString("value"), "normal": "ok"}))


@pytest.mark.parametrize(
    "data", [b'{"x":"a","x":"b"}', b'{"x":NaN}', b'{"x":Infinity}', b"\xff", b"[]"]
)
def test_parser_still_rejects_invalid_input(data: bytes) -> None:
    with pytest.raises(SerializationError):
        parse_json_object(data)
