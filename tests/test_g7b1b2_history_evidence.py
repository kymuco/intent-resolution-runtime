from __future__ import annotations

from dataclasses import FrozenInstanceError
from itertools import permutations

import pytest

from intent_resolution_runtime import (
    HistoryEvidenceAssembly,
    HistoryEvidenceBatch,
    HistoryEvidenceEntry,
    HistoryIntegrityError,
    HistoryQuery,
    HistoryRecord,
    InMemoryAdmittedHistoryRepository,
    StableRef,
    ValidationError,
    assemble_history_evidence,
    read_history_records,
)
from intent_resolution_runtime.canonical import canonical_json_bytes


def record(label: str, schema: str = "irr.test.v1") -> HistoryRecord:
    return HistoryRecord.from_canonical_bytes(
        canonical_json_bytes({"schema": schema, "value": label})
    )


A = record("a")
B = record("b")
C = record("c", "irr.other.v1")
LEFT = StableRef("history.source", "left")
RIGHT = StableRef("history.source", "right")
EMPTY = StableRef("history.source", "empty")


def test_empty_assembly_has_no_observations() -> None:
    result = assemble_history_evidence(())
    assert isinstance(result, HistoryEvidenceAssembly)
    assert result.batches == result.entries == result.records == result.source_refs == ()


def test_empty_observation_is_distinct_from_absent_source() -> None:
    result = assemble_history_evidence((HistoryEvidenceBatch(EMPTY, ()),))
    assert result.records == ()
    assert result.source_refs == (EMPTY,)
    assert result != assemble_history_evidence(())


def test_exact_duplicates_across_sources_preserve_all_provenance() -> None:
    copy = HistoryRecord.from_canonical_bytes(A.canonical_record_bytes)
    result = assemble_history_evidence((
        HistoryEvidenceBatch(LEFT, (A, B)),
        HistoryEvidenceBatch(RIGHT, (copy, C)),
    ))
    entries = {entry.record.identity: entry for entry in result.entries}
    assert entries[A.identity] == HistoryEvidenceEntry(A, (LEFT, RIGHT))
    assert entries[B.identity].source_refs == (LEFT,)
    assert entries[C.identity].source_refs == (RIGHT,)
    assert len(result.records) == 3
    assert entries[A.identity].record.canonical_record_bytes == A.canonical_record_bytes


def test_permutations_of_sources_and_records_are_deterministic() -> None:
    reference = assemble_history_evidence((
        HistoryEvidenceBatch(LEFT, (A, B)),
        HistoryEvidenceBatch(RIGHT, (B, C)),
        HistoryEvidenceBatch(EMPTY, ()),
    ))
    for left in permutations((A, B)):
        for right in permutations((B, C)):
            batches = (
                HistoryEvidenceBatch(LEFT, left),
                HistoryEvidenceBatch(RIGHT, right),
                HistoryEvidenceBatch(EMPTY, ()),
            )
            for order in permutations(batches):
                assert assemble_history_evidence(order) == reference
    assert reference.records == tuple(sorted((A, B, C), key=lambda r: str(r.identity)))


def test_distinct_records_of_same_schema_are_not_resolved_or_replaced() -> None:
    result = assemble_history_evidence((
        HistoryEvidenceBatch(LEFT, (A,)),
        HistoryEvidenceBatch(RIGHT, (B,)),
    ))
    assert A.record_type == B.record_type
    assert set(result.records) == {A, B}


def test_namespaces_disambiguate_source_labels() -> None:
    other = StableRef("other.source", LEFT.value)
    result = assemble_history_evidence((
        HistoryEvidenceBatch(LEFT, (A,)),
        HistoryEvidenceBatch(other, (A,)),
    ))
    assert result.entries[0].source_refs == (LEFT, other)


def test_duplicate_within_source_rejected() -> None:
    with pytest.raises(HistoryIntegrityError, match="duplicate identity"):
        HistoryEvidenceBatch(LEFT, (A, A))


@pytest.mark.parametrize("records", [(), (A,), (B,)])
def test_duplicate_source_view_rejected(records: tuple[HistoryRecord, ...]) -> None:
    with pytest.raises(HistoryIntegrityError, match="duplicate history source"):
        assemble_history_evidence((
            HistoryEvidenceBatch(LEFT, (A,)),
            HistoryEvidenceBatch(LEFT, records),
        ))


@pytest.mark.parametrize("bad", [
    ("not-a-ref", (A,)),
    (LEFT, [A]),
    (LEFT, (object(),)),
])
def test_invalid_batch_values_rejected(bad: tuple[object, object]) -> None:
    with pytest.raises(ValidationError):
        HistoryEvidenceBatch(*bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [[], (object(),)])
def test_invalid_assembly_values_rejected(bad: object) -> None:
    with pytest.raises(ValidationError):
        assemble_history_evidence(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("sources", [(), (LEFT, LEFT), ("invalid",), [LEFT]])
def test_invalid_entry_provenance_rejected(sources: object) -> None:
    with pytest.raises(ValidationError):
        HistoryEvidenceEntry(A, sources)  # type: ignore[arg-type]


def test_entry_sources_normalized() -> None:
    assert HistoryEvidenceEntry(A, (RIGHT, LEFT)).source_refs == (LEFT, RIGHT)


def test_revalidate_record_at_assembly_boundary() -> None:
    tampered = record("before")
    batch = HistoryEvidenceBatch(LEFT, (tampered,))
    object.__setattr__(tampered, "canonical_record_bytes", B.canonical_record_bytes)
    with pytest.raises(HistoryIntegrityError, match="identity must equal"):
        assemble_history_evidence((batch,))


def test_b1_reader_composition_preserves_records_without_writes() -> None:
    left = InMemoryAdmittedHistoryRepository()
    right = InMemoryAdmittedHistoryRepository()
    for entry in (A, B):
        left.persist(entry)
    for entry in (A, C):
        right.persist(entry)
    query = HistoryQuery(1)
    l_before = read_history_records(left, query, max_pages=3, max_records=3)
    r_before = read_history_records(right, query, max_pages=3, max_records=3)
    assembly = assemble_history_evidence((
        HistoryEvidenceBatch(LEFT, l_before),
        HistoryEvidenceBatch(RIGHT, r_before),
    ))
    assert set(assembly.records) == {A, B, C}
    assert read_history_records(left, query, max_pages=3, max_records=3) == l_before
    assert read_history_records(right, query, max_pages=3, max_records=3) == r_before


def test_assembly_is_immutable_and_has_no_authority_surface() -> None:
    result = assemble_history_evidence((HistoryEvidenceBatch(LEFT, (A,)),))
    for target, attribute, value in (
        (result, "batches", ()),
        (result.batches[0], "records", ()),
        (result.entries[0], "source_refs", ()),
    ):
        with pytest.raises(FrozenInstanceError):
            setattr(target, attribute, value)
        for name in ("persist", "execute", "authorization", "active_lineage", "complete"):
            assert not hasattr(target, name)
