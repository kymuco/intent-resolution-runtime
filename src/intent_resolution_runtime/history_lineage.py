"""Resolution lineage reconstruction from explicitly selected observed history."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

from .context import ContextEnvelope
from .errors import IntentIRError, SerializationError, ValidationError
from .history import HistoryIntegrityError, HistoryRecord
from .history_evidence import HistoryEvidenceAssembly
from .identity import RecordIdentity
from .intent import IntentRequest, StableRef
from .resolution import ClarificationNeed, InformationNeed, ResolvedIntent, ResolutionOutput
from .successor_resolution import SuccessorResolutionLineage


class HistoryLineageIncompleteError(IntentIRError):
    """Required evidence for the selected resolution lineage is unavailable."""


class HistoryLineageConflictError(IntentIRError):
    """Selected lineage evidence cannot form a single consistent chain."""


class _Canonical(Protocol):
    @property
    def identity(self) -> RecordIdentity: ...

    def canonical_bytes(self) -> bytes: ...


_T = TypeVar("_T", bound=_Canonical)


def _decode(record: HistoryRecord, decoder: Callable[[bytes], _T]) -> _T:
    try:
        value = decoder(record.canonical_record_bytes)
    except (SerializationError, ValidationError) as exc:
        raise HistoryIntegrityError("invalid typed history record: " + str(record.identity)) from exc
    if value.identity != record.identity or value.canonical_bytes() != record.canonical_record_bytes:
        raise HistoryIntegrityError("typed history record does not round-trip exactly: " + str(record.identity))
    return value


@dataclass(frozen=True, slots=True)
class ResolutionLineageView:
    """Non-canonical view of a selected, observed resolution chain.

    The tail is the last observed output, not a declaration that no successor
    exists. This view provides neither admission nor execution authority.
    """

    request: IntentRequest
    initial_context: ContextEnvelope
    outputs: tuple[ResolutionOutput, ...]
    lineages: tuple[SuccessorResolutionLineage, ...]
    contexts: tuple[ContextEnvelope, ...]

    @property
    def initial_output(self) -> ResolutionOutput | None:
        return self.outputs[0] if self.outputs else None

    @property
    def last_observed_output(self) -> ResolutionOutput | None:
        return self.outputs[-1] if self.outputs else None


def reconstruct_resolution_lineage(
    evidence: HistoryEvidenceAssembly,
    *,
    request_identity: RecordIdentity,
    initial_context_identity: RecordIdentity,
    admitted_identities: tuple[RecordIdentity, ...],
) -> ResolutionLineageView:
    """Reconstruct one exact request's selected resolution outputs and edges.

    The caller supplies the identities of outputs and lineage records whose
    admission it has independently established. Mere presence in evidence
    does not confer admission. This function does not verify that selection's
    provenance or completeness. Each selected record and all endpoint/context
    records must be observed exactly. Embedded continuation material is checked
    by the existing canonical lineage decoder; independent continuation and
    lifecycle evidence validation belongs to later frontier composition.
    """
    if type(evidence) is not HistoryEvidenceAssembly:
        raise ValidationError("evidence must be a HistoryEvidenceAssembly")
    if type(request_identity) is not RecordIdentity or type(initial_context_identity) is not RecordIdentity:
        raise ValidationError("request and initial context identities must be RecordIdentity values")
    if type(admitted_identities) is not tuple or any(
        type(identity) is not RecordIdentity for identity in admitted_identities
    ):
        raise ValidationError("admitted identities must be a tuple of RecordIdentity values")
    if len(set(admitted_identities)) != len(admitted_identities):
        raise ValidationError("duplicate admitted identity")

    records = {record.identity: record for record in evidence.records}

    def observed(identity: RecordIdentity) -> HistoryRecord:
        record = records.get(identity)
        if record is None:
            raise HistoryLineageIncompleteError("missing observed record: " + str(identity))
        return record

    request_record = observed(request_identity)
    if request_record.record_type != IntentRequest.SCHEMA:
        raise HistoryIntegrityError("request anchor is not an IntentRequest")
    request = _decode(request_record, IntentRequest.from_json_bytes)

    contexts_by_id: dict[RecordIdentity, ContextEnvelope] = {}

    def context_for(identity: RecordIdentity) -> ContextEnvelope:
        if identity not in contexts_by_id:
            record = observed(identity)
            if record.record_type != ContextEnvelope.SCHEMA:
                raise HistoryIntegrityError("context anchor is not a ContextEnvelope")
            context = _decode(record, ContextEnvelope.from_json_bytes)
            if context.intent_request_identity != request.identity:
                raise HistoryLineageConflictError("foreign context in selected request lineage")
            contexts_by_id[identity] = context
        return contexts_by_id[identity]

    initial_context = context_for(initial_context_identity)
    outputs: dict[RecordIdentity, ResolutionOutput] = {}
    edges: list[SuccessorResolutionLineage] = []
    admission_events: dict[StableRef, RecordIdentity] = {}

    for identity in sorted(admitted_identities, key=str):
        record = observed(identity)
        output: ResolutionOutput
        if record.record_type == ResolvedIntent.SCHEMA:
            output = _decode(record, ResolvedIntent.from_json_bytes)
        elif record.record_type == ClarificationNeed.SCHEMA:
            output = _decode(record, ClarificationNeed.from_json_bytes)
        elif record.record_type == InformationNeed.SCHEMA:
            output = _decode(record, InformationNeed.from_json_bytes)
        elif record.record_type == SuccessorResolutionLineage.SCHEMA:
            edge = _decode(record, SuccessorResolutionLineage.from_json_bytes)
            if edge.predecessor.intent_request_identity != request.identity:
                raise HistoryLineageConflictError("foreign selected successor lineage")
            edges.append(edge)
            continue
        else:
            raise ValidationError("selected identity is not a resolution output or successor lineage")

        if output.intent_request_identity != request.identity:
            raise HistoryLineageConflictError("foreign selected resolution output")
        context_for(output.context_envelope_identity)
        event = output.admission_attribution.admission_event_ref
        if event in admission_events:
            raise HistoryLineageConflictError("competing resolution outputs reuse an admission occurrence")
        admission_events[event] = identity
        outputs[identity] = output

    outgoing: dict[RecordIdentity, SuccessorResolutionLineage] = {}
    incoming: dict[RecordIdentity, SuccessorResolutionLineage] = {}
    for edge in edges:
        predecessor, successor = edge.predecessor.identity, edge.successor.identity
        for endpoint in (edge.predecessor, edge.successor):
            exact = outputs.get(endpoint.identity)
            if exact is None:
                raise HistoryLineageIncompleteError("missing independently selected endpoint: " + str(endpoint.identity))
            if exact != endpoint:
                raise HistoryIntegrityError("lineage endpoint differs from exact selected output")
        if predecessor in outgoing:
            raise HistoryLineageConflictError("competing successor lineages for one predecessor")
        if successor in incoming:
            raise HistoryLineageConflictError("competing predecessors for one successor")
        outgoing[predecessor] = incoming[successor] = edge

    # A selected cycle cannot be interpreted as progress, even if disconnected.
    checked: set[RecordIdentity] = set()
    for identity in outputs:
        visiting: set[RecordIdentity] = set()
        current = identity
        while current not in checked:
            if current in visiting:
                raise HistoryLineageConflictError("cycle in selected resolution lineage")
            visiting.add(current)
            if current not in outgoing:
                break
            current = outgoing[current].successor.identity
        checked.update(visiting)

    roots = tuple(
        identity for identity, output in outputs.items()
        if identity not in incoming
        and output.context_envelope_identity == initial_context_identity
    )
    if len(roots) > 1:
        raise HistoryLineageConflictError("competing initial resolution outputs")
    if not roots:
        if outputs:
            raise HistoryLineageIncompleteError("selected outputs lack the exact initial resolution root")
        return ResolutionLineageView(request, initial_context, (), (), (initial_context,))

    ordered_outputs = [outputs[roots[0]]]
    ordered_edges: list[SuccessorResolutionLineage] = []
    current = roots[0]
    while current in outgoing:
        edge = outgoing[current]
        ordered_edges.append(edge)
        current = edge.successor.identity
        ordered_outputs.append(outputs[current])
    if len(ordered_outputs) != len(outputs):
        raise HistoryLineageIncompleteError("selected resolution outputs are disconnected from the initial root")

    return ResolutionLineageView(
        request,
        initial_context,
        tuple(ordered_outputs),
        tuple(ordered_edges),
        tuple(contexts_by_id[identity] for identity in sorted(contexts_by_id, key=str)),
    )


__all__ = (
    "HistoryLineageConflictError",
    "HistoryLineageIncompleteError",
    "ResolutionLineageView",
    "reconstruct_resolution_lineage",
)
