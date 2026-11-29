"""Mechanical assembly of observed IRR history; no semantic admission."""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import ValidationError
from .history import HistoryIntegrityError, HistoryRecord
from .identity import RecordIdentity
from .intent import StableRef


def _ref_key(ref: StableRef) -> tuple[str, str]:
    return ref.namespace, ref.value


def _validate_record(record: HistoryRecord) -> None:
    if type(record) is not HistoryRecord:
        raise ValidationError("history evidence requires exact HistoryRecord values")
    # Recheck the M3.1 byte/schema/identity contract at the assembly boundary.
    HistoryRecord(
        identity=record.identity,
        record_type=record.record_type,
        canonical_record_bytes=record.canonical_record_bytes,
    )


@dataclass(frozen=True, slots=True)
class HistoryEvidenceBatch:
    """Records observed in one explicitly labeled source view.

    A source reference is an opaque Host label, not an authenticated authority.
    An empty batch is an empty observation, not proof of source completeness.
    """

    source_ref: StableRef
    records: tuple[HistoryRecord, ...]

    def __post_init__(self) -> None:
        if type(self.source_ref) is not StableRef:
            raise ValidationError("history evidence source must be a StableRef")
        if type(self.records) is not tuple:
            raise ValidationError("history evidence records must be a tuple")
        seen: set[RecordIdentity] = set()
        for record in self.records:
            _validate_record(record)
            if record.identity in seen:
                raise HistoryIntegrityError("duplicate identity within history source view")
            seen.add(record.identity)
        object.__setattr__(
            self, "records", tuple(sorted(self.records, key=lambda record: str(record.identity)))
        )


@dataclass(frozen=True, slots=True)
class HistoryEvidenceEntry:
    """One exact record with all observed source labels."""

    record: HistoryRecord
    source_refs: tuple[StableRef, ...]

    def __post_init__(self) -> None:
        _validate_record(self.record)
        if (
            type(self.source_refs) is not tuple
            or not self.source_refs
            or any(type(ref) is not StableRef for ref in self.source_refs)
        ):
            raise ValidationError("history evidence entry requires source references")
        if len(set(self.source_refs)) != len(self.source_refs):
            raise ValidationError("duplicate history evidence source reference")
        object.__setattr__(
            self, "source_refs", tuple(sorted(self.source_refs, key=_ref_key))
        )


@dataclass(frozen=True, slots=True)
class HistoryEvidenceAssembly:
    """Deterministic non-canonical view of supplied observations.

    Records of distinct identity are retained, even if their semantic claims
    compete. No active lineage, admission, source completeness, chronology,
    authorization, completion or effect certainty is established here.
    """

    batches: tuple[HistoryEvidenceBatch, ...]
    entries: tuple[HistoryEvidenceEntry, ...] = field(init=False)

    def __post_init__(self) -> None:
        if type(self.batches) is not tuple or any(
            type(batch) is not HistoryEvidenceBatch for batch in self.batches
        ):
            raise ValidationError("history evidence assembly requires a tuple of batches")

        by_source: dict[StableRef, HistoryEvidenceBatch] = {}
        by_identity: dict[RecordIdentity, HistoryRecord] = {}
        provenance: dict[RecordIdentity, list[StableRef]] = {}

        for supplied in self.batches:
            batch = HistoryEvidenceBatch(supplied.source_ref, supplied.records)
            if batch.source_ref in by_source:
                raise HistoryIntegrityError("duplicate history source view")
            by_source[batch.source_ref] = batch

            for record in batch.records:
                existing = by_identity.get(record.identity)
                if existing is not None and existing != record:
                    raise HistoryIntegrityError("conflicting content for history record identity")
                by_identity[record.identity] = record
                provenance.setdefault(record.identity, []).append(batch.source_ref)

        batches = tuple(by_source[ref] for ref in sorted(by_source, key=_ref_key))
        entries = tuple(
            HistoryEvidenceEntry(by_identity[identity], tuple(provenance[identity]))
            for identity in sorted(by_identity, key=str)
        )
        object.__setattr__(self, "batches", batches)
        object.__setattr__(self, "entries", entries)

    @property
    def source_refs(self) -> tuple[StableRef, ...]:
        """All supplied source labels, including empty observations."""
        return tuple(batch.source_ref for batch in self.batches)

    @property
    def records(self) -> tuple[HistoryRecord, ...]:
        """Unique exact records in mechanical identity order."""
        return tuple(entry.record for entry in self.entries)


def assemble_history_evidence(
    batches: tuple[HistoryEvidenceBatch, ...],
) -> HistoryEvidenceAssembly:
    """Assemble supplied finite observations without accessing repositories."""
    return HistoryEvidenceAssembly(batches)


__all__ = (
    "HistoryEvidenceAssembly",
    "HistoryEvidenceBatch",
    "HistoryEvidenceEntry",
    "assemble_history_evidence",
)
