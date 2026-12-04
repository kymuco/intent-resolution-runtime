"""Private, bounded memo of pure canonical record computations.

A hit requires a fresh exact primitive snapshot, not object identity, a
frozen flag, or a previously observed filesystem/authority state.
"""

from __future__ import annotations

from typing import Any, cast

from .canonical import canonical_json_bytes, sha256_hex
from .identity import RecordIdentity

_MAX_NODES = 16_384
_MAX_BYTES = 256 * 1024
_OBJECT = 0
_ARRAY = 1


class _NotMemoizable(Exception):
    pass


def _snapshot(value: object) -> object:
    remaining = _MAX_NODES

    def freeze(node: Any) -> object:
        nonlocal remaining
        remaining -= 1
        if remaining < 0:
            raise _NotMemoizable
        kind = type(node)
        if kind is str:
            return node
        if kind is dict:
            remaining -= len(node)
            if remaining < 0:
                raise _NotMemoizable
            items = []
            for key, item in node.items():
                if type(key) is not str:
                    raise _NotMemoizable
                items.append((key, freeze(item)))
            return (_OBJECT, tuple(items))
        if kind is list or kind is tuple:
            return (_ARRAY, tuple(freeze(item) for item in node))
        raise _NotMemoizable

    if type(value) is not dict:
        raise _NotMemoizable
    return freeze(value)


def _thaw(key: Any) -> Any:
    if type(key) is str:
        return key
    kind, items = key
    if kind == _OBJECT:
        return {name: _thaw(item) for name, item in items}
    return [_thaw(item) for item in items]


class _CanonicalRecordComputation:
    """One private memo per opted-in record; never an authority cache."""

    __slots__ = ("_canonical_memo",)
    _canonical_memo: tuple[object, bytes, str] | None

    def _memoized_computation(self, primitive: dict[str, object]) -> tuple[bytes, str]:
        try:
            key = _snapshot(primitive)
        except (_NotMemoizable, RecursionError):
            # Preserve the previous encoder's accepted types and errors.
            # No unsupported input can enter the exact primitive memo.
            object.__setattr__(self, "_canonical_memo", None)
            raw = canonical_json_bytes(primitive)
            return raw, sha256_hex(raw)
        memo = getattr(self, "_canonical_memo", None)
        if memo is not None and key == memo[0]:
            return memo[1], memo[2]
        object.__setattr__(self, "_canonical_memo", None)
        # Encode the private snapshot, never a mutable alias of the key.
        try:
            raw = canonical_json_bytes(cast(dict[str, object], _thaw(key)))
        except RecursionError:
            raw = canonical_json_bytes(primitive)
            return raw, sha256_hex(raw)
        digest = sha256_hex(raw)
        object.__setattr__(
            self,
            "_canonical_memo",
            (key, raw, digest) if len(raw) <= _MAX_BYTES else None,
        )
        return raw, digest

    def _memoized_identity(self, primitive: dict[str, object]) -> RecordIdentity:
        # Do not expose a cached RecordIdentity instance to callers.
        return RecordIdentity("sha256", self._memoized_computation(primitive)[1])
