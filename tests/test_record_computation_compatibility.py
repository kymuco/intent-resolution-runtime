"""Pure record memo compatibility; current source/authority is never cached."""

from __future__ import annotations

import pickle
from collections import UserDict
from copy import copy, deepcopy
from dataclasses import FrozenInstanceError, dataclass, fields, replace
from typing import Any

import pytest

from intent_resolution_runtime import ContinuationInput, ContinuationInputAttribution
from intent_resolution_runtime import ContinuationSourceKind, StableRef
from intent_resolution_runtime import _record_computation as memo
from intent_resolution_runtime.canonical import canonical_json_bytes
from intent_resolution_runtime.errors import SerializationError
from intent_resolution_runtime.identity import RecordIdentity, identity_for_bytes
from tests.test_capability_attempt_ir import _fixture
from tests.test_capability_outcome_ir import _success_outcome


def records() -> dict[str, Any]:
    attempt, proposal, _, authorization, _ = _fixture()
    outcome = _success_outcome()
    continuation = ContinuationInput(
        ContinuationInputAttribution(
            StableRef("test", "submitter"), StableRef("test", "reentry")
        ),
        ContinuationSourceKind.CAPABILITY_OUTCOME,
        outcome,
    )
    evaluation = attempt.capability_evaluation
    return {
        "attempt": attempt,
        "proposal": proposal,
        "authorization": authorization,
        "decision": authorization.decision,
        "evaluation": evaluation,
        "requirement": evaluation.requirement,
        "match": attempt.capability_match,
        "outcome": outcome,
        "continuation": continuation,
    }


@pytest.mark.parametrize(
    "name",
    [
        "attempt",
        "proposal",
        "authorization",
        "decision",
        "evaluation",
        "requirement",
        "match",
        "outcome",
        "continuation",
    ],
)
def test_native_record_bytes_identity_and_roundtrip(name: str) -> None:
    record = records()[name]
    expected = canonical_json_bytes(record.to_primitive())
    identity = identity_for_bytes(expected)
    assert record.canonical_bytes() == expected
    assert record.identity == identity
    assert record.canonical_bytes() == expected
    assert record.identity == identity
    assert getattr(record, "_canonical_memo", None) is not None
    assert "_canonical_memo" not in {f.name for f in fields(record)}
    assert "_canonical_memo" not in record.to_primitive()
    decoded = type(record).from_json_bytes(expected)
    assert decoded == record
    assert decoded.identity == identity
    assert decoded.canonical_bytes() == expected


def test_nested_field_change_invalidates_actual_attempt_and_authorization() -> None:
    attempt, _, _, authorization, _ = _fixture()
    old_attempt = attempt.identity
    old_authorization = authorization.identity
    object.__setattr__(
        authorization.decision, "description", "Changed historical decision."
    )
    assert attempt.presented_authorizations == (authorization,)
    assert authorization.identity != old_authorization
    assert attempt.identity != old_attempt
    for record in (attempt, authorization):
        assert record.identity == identity_for_bytes(
            canonical_json_bytes(record.to_primitive())
        )


def test_native_replace_and_copy_preserve_only_semantic_fields() -> None:
    outcome = _success_outcome()
    original = outcome.canonical_bytes()
    identity = outcome.identity
    changed = replace(outcome, description="A different Outcome description.")
    assert changed.identity != identity
    assert changed.canonical_bytes() == canonical_json_bytes(changed.to_primitive())
    for duplicate in (copy(outcome), deepcopy(outcome), pickle.loads(pickle.dumps(outcome))):
        assert duplicate == outcome
        assert duplicate.canonical_bytes() == original
        assert duplicate.identity == identity
    with pytest.raises(FrozenInstanceError):
        outcome.description = "not allowed"  # type: ignore[misc]


def test_native_primitive_alias_and_returned_identity_cannot_poison_memo() -> None:
    outcome = _success_outcome()
    raw = outcome.canonical_bytes()
    identity = outcome.identity
    expected = identity.digest
    primitive = outcome.to_primitive()
    primitive["description"] = "not the record"
    object.__setattr__(identity, "digest", "0" * 64)
    assert outcome.canonical_bytes() == raw
    assert outcome.identity == RecordIdentity("sha256", expected)
    assert outcome.identity is not identity


@dataclass(frozen=True, slots=True)
class _Probe(memo._CanonicalRecordComputation):
    value: Any

    def canonical_bytes(self) -> bytes:
        return self._memoized_computation(self.value)[0]

    @property
    def identity(self) -> RecordIdentity:
        return self._memoized_identity(self.value)


def test_fresh_equal_primitive_reuses_bytes_and_digest(monkeypatch) -> None:
    probe = _Probe({"z": ["one", {"k": "two"}], "a": "three"})
    raw = probe.canonical_bytes()
    expected = identity_for_bytes(raw)

    def forbidden(*args):
        raise AssertionError("equal exact snapshot must not encode or hash again")

    monkeypatch.setattr(memo, "canonical_json_bytes", forbidden)
    monkeypatch.setattr(memo, "sha256_hex", forbidden)
    object.__setattr__(probe, "value", {"z": ["one", {"k": "two"}], "a": "three"})
    assert probe.canonical_bytes() == raw
    assert probe.identity == expected


def test_mutable_nested_alias_not_a_cache_key() -> None:
    value = {"x": [{"nested": ["a"]}]}
    probe = _Probe(value)
    before = probe.identity
    value["x"][0]["nested"][0] = "b"
    assert probe.identity != before
    assert probe.canonical_bytes() == canonical_json_bytes(value)


def test_structural_tags_prevent_array_object_confusion() -> None:
    probe = _Probe({"x": {"key": "value"}})
    before = probe.canonical_bytes()
    object.__setattr__(probe, "value", {"x": [["key", "value"]]})
    assert probe.canonical_bytes() != before
    assert probe.canonical_bytes() == canonical_json_bytes(probe.value)


class _StringSubclass(str):
    def __iter__(self):
        return iter("different")


def test_custom_types_do_not_enter_memo() -> None:
    probe = _Probe({"x": "same"})
    before = probe.canonical_bytes()
    object.__setattr__(probe, "value", UserDict({"x": _StringSubclass("same")}))
    assert probe.canonical_bytes() == canonical_json_bytes(probe.value)
    assert probe.canonical_bytes() != before
    assert probe._canonical_memo is None


@pytest.mark.parametrize("bad", [True, None, 17, "\ud800"])
def test_invalid_replacement_not_hidden_by_warm_memo(bad: Any) -> None:
    probe = _Probe({"x": "safe"})
    probe.canonical_bytes()
    object.__setattr__(probe, "value", {"x": bad})
    with pytest.raises(SerializationError):
        probe.identity
    assert probe._canonical_memo is None


@pytest.mark.parametrize("limit", ["nodes", "bytes"])
def test_oversize_fallback_does_not_retain_snapshot(monkeypatch, limit: str) -> None:
    probe = _Probe({"x": ["abcdefgh", "ijklmnop"]})
    monkeypatch.setattr(memo, "_MAX_NODES" if limit == "nodes" else "_MAX_BYTES", 2)
    expected = canonical_json_bytes(probe.value)
    assert probe.canonical_bytes() == expected
    assert probe.identity == identity_for_bytes(expected)
    assert probe._canonical_memo is None


def test_nonopted_attribution_keeps_original_path() -> None:
    attribution = _success_outcome().attribution
    assert attribution.identity == identity_for_bytes(
        canonical_json_bytes(attribution.to_primitive())
    )
    assert getattr(attribution, "_canonical_memo", None) is None
