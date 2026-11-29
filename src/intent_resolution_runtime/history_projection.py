"""Unified, conditional semantic observation of capability history."""

from __future__ import annotations

from dataclasses import dataclass

from .context import ContextEnvelope
from .errors import ValidationError
from .history import HistoryIntegrityError
from .history_evidence import HistoryEvidenceAssembly, assemble_history_evidence
from .history_lineage import HistoryLineageConflictError, HistoryLineageIncompleteError, ResolutionLineageView, _decode
from .history_readiness import ObservedReadinessHistory, ObservedResolutionReadiness, reconstruct_readiness_history
from .history_work_frontiers import _selection
from .identity import RecordIdentity
from .intent import StableRef
from .successor_semantic_resolution import (
    SuccessorCandidateResolution,
    SuccessorResolutionFrontier,
    orchestrate_successor_resolution,
)


_ROLES = (
    "resolution_admitted_identities",
    "initial_candidate_identities",
    "selected_work_identities",
    "selected_governance_identities",
    "selected_lifecycle_identities",
    "continuation_source_identities",
    "selected_dataflow_identities",
    "successor_candidate_identities",
)


@dataclass(frozen=True, slots=True)
class HistorySelection:
    """Host-supplied scope and role selection, not an admission receipt.

    The same identity may legitimately occupy different roles (e.g. Outcome
    and continuation source). Expected source labels are caller declarations,
    not an authenticated inventory of repositories.
    """

    request_identity: RecordIdentity
    initial_context_identity: RecordIdentity
    resolution_admitted_identities: tuple[RecordIdentity, ...] = ()
    initial_candidate_identities: tuple[RecordIdentity, ...] = ()
    selected_work_identities: tuple[RecordIdentity, ...] = ()
    selected_governance_identities: tuple[RecordIdentity, ...] = ()
    selected_lifecycle_identities: tuple[RecordIdentity, ...] = ()
    continuation_source_identities: tuple[RecordIdentity, ...] = ()
    selected_dataflow_identities: tuple[RecordIdentity, ...] = ()
    successor_candidate_identities: tuple[RecordIdentity, ...] = ()
    expected_source_refs: tuple[StableRef, ...] = ()

    def __post_init__(self) -> None:
        if type(self.request_identity) is not RecordIdentity or type(self.initial_context_identity) is not RecordIdentity:
            raise ValidationError("exact request and context identities required")
        for role in _ROLES:
            object.__setattr__(self, role, _selection(getattr(self, role), role))
        refs = self.expected_source_refs
        if type(refs) is not tuple or any(type(ref) is not StableRef for ref in refs):
            raise ValidationError("expected source refs must be a tuple of StableRef")
        if len(set(refs)) != len(refs):
            raise ValidationError("duplicate expected source reference")
        object.__setattr__(self, "expected_source_refs", tuple(sorted(refs, key=lambda ref: (ref.namespace, ref.value))))

    @property
    def explicit_identities(self) -> tuple[RecordIdentity, ...]:
        """All explicit anchors and selections, not their transitive closure."""
        result = {self.request_identity, self.initial_context_identity}
        for role in _ROLES:
            result.update(getattr(self, role))
        return tuple(sorted(result, key=str))


@dataclass(frozen=True, slots=True)
class ObservedHistoryProjection:
    """Conditional view; no persistence, new admission, or execution authority."""

    selection: HistorySelection
    evidence: HistoryEvidenceAssembly
    readiness: ObservedReadinessHistory
    successor_frontiers: tuple[SuccessorResolutionFrontier, ...]

    @property
    def lineage(self) -> ResolutionLineageView:
        return self.readiness.dataflow_history.lifecycle_history.governance_history.work_history.lineage

    @property
    def resolutions(self) -> tuple[ObservedResolutionReadiness, ...]:
        return self.readiness.resolutions

    @property
    def missing_expected_sources(self) -> tuple[StableRef, ...]:
        """Missing declared labels only; present labels do not prove coverage."""
        observed = set(self.evidence.source_refs)
        return tuple(ref for ref in self.selection.expected_source_refs if ref not in observed)

    @property
    def limitations(self) -> tuple[str, ...]:
        """Always applicable boundaries of this pure capability projection."""
        return (
            "SOURCE_COVERAGE_UNVERIFIED",
            "CROSS_STORE_SNAPSHOT_UNVERIFIED",
            "HOST_ADMISSION_PROVENANCE_UNVERIFIED",
            "CURRENT_ACTIVE_TIP_UNVERIFIED",
            "CURRENT_AUTHORITY_UNVERIFIED",
            "USE_ADMISSION_AND_DISPATCH_UNVERIFIED",
            "WORKER_LIFECYCLE_NOT_PROJECTED",
            "PLAN_LOCAL_ISSUE_REENTRY_NOT_PROJECTED",
            "WORKPLAN_COMPLETION_NOT_ESTABLISHED",
            "RETRY_PERMISSION_NOT_ESTABLISHED",
        )


def reconstruct_history_projection(
    evidence: HistoryEvidenceAssembly,
    selection: HistorySelection,
) -> ObservedHistoryProjection:
    """Compose B2 through C3C and replay exact selected M4.0 branches.

    Existing admitted successors require the exact selected candidate wrappers
    matching their context and continuation inputs. Pending branches are
    derived only from explicitly selected successor candidates, grouped by
    exact predecessor, context and input set. No pending context or subset of
    available continuation inputs is invented. Distinct pending branches are
    preserved, never ranked or selected. A candidate inconsistent with an
    admitted successor is rejected by this narrow selected-slice contract.

    The Host must independently validate admissions, assessments, source
    completeness and stable snapshots. The projection provides observations
    and conditional semantic readiness only.
    """
    if type(evidence) is not HistoryEvidenceAssembly or type(selection) is not HistorySelection:
        raise ValidationError("exact history assembly and selection required")
    rebuilt = assemble_history_evidence(evidence.batches)
    if rebuilt != evidence:
        raise HistoryIntegrityError("history assembly differs from supplied source batches")
    readiness = reconstruct_readiness_history(
        rebuilt,
        request_identity=selection.request_identity,
        initial_context_identity=selection.initial_context_identity,
        resolution_admitted_identities=selection.resolution_admitted_identities,
        initial_candidate_identities=selection.initial_candidate_identities,
        selected_work_identities=selection.selected_work_identities,
        selected_governance_identities=selection.selected_governance_identities,
        selected_lifecycle_identities=selection.selected_lifecycle_identities,
        continuation_source_identities=selection.continuation_source_identities,
        selected_dataflow_identities=selection.selected_dataflow_identities,
    )
    lifecycles = {
        item.dataflow.lifecycle.lifecycle.predecessor.identity: item.dataflow.lifecycle.lifecycle
        for item in readiness.resolutions
    }
    observed = {record.identity: record for record in rebuilt.records}

    def context_for(identity: RecordIdentity) -> ContextEnvelope:
        record = observed.get(identity)
        if record is None:
            raise HistoryLineageIncompleteError("missing successor context: " + str(identity))
        if record.record_type != ContextEnvelope.SCHEMA:
            raise HistoryIntegrityError("successor context has wrong schema")
        return _decode(record, ContextEnvelope.from_json_bytes)

    grouped: dict[RecordIdentity, dict[tuple[RecordIdentity, tuple[RecordIdentity, ...]], list[SuccessorCandidateResolution]]] = {}
    for identity in selection.successor_candidate_identities:
        record = observed.get(identity)
        if record is None:
            raise HistoryLineageIncompleteError("missing selected successor candidate: " + str(identity))
        if record.record_type != SuccessorCandidateResolution.SCHEMA:
            raise ValidationError("successor candidate selection requires SuccessorCandidateResolution")
        candidate = _decode(record, SuccessorCandidateResolution.from_json_bytes)
        lifecycle = lifecycles.get(candidate.predecessor.identity)
        if lifecycle is None or lifecycle.predecessor != candidate.predecessor:
            raise HistoryLineageConflictError("successor candidate outside selected predecessor lineage")
        if any(item not in lifecycle.continuation_inputs for item in candidate.continuation_inputs):
            raise HistoryLineageIncompleteError("successor candidate lacks independently selected continuation input")
        key = (
            candidate.candidate.context_envelope_identity,
            tuple(item.identity for item in candidate.continuation_inputs),
        )
        grouped.setdefault(candidate.predecessor.identity, {}).setdefault(key, []).append(candidate)

    frontiers: list[SuccessorResolutionFrontier] = []
    for lifecycle in lifecycles.values():
        branches = grouped.get(lifecycle.predecessor.identity, {})
        edge = lifecycle.successor_lineage
        if edge is not None:
            key = (
                edge.successor.context_envelope_identity,
                tuple(item.identity for item in edge.continuation_inputs),
            )
            if any(branch != key for branch in branches):
                raise HistoryLineageConflictError("selected successor candidate differs from admitted successor branch")
            frontiers.append(orchestrate_successor_resolution(
                lifecycle.predecessor, context_for(key[0]), edge.continuation_inputs,
                candidate_inputs=tuple(branches.get(key, ())), admitted_lineages=(edge,),
            ))
        else:
            for key in sorted(branches, key=lambda item: (str(item[0]), tuple(map(str, item[1])))):
                candidates = tuple(branches[key])
                frontiers.append(orchestrate_successor_resolution(
                    lifecycle.predecessor, context_for(key[0]), candidates[0].continuation_inputs,
                    candidate_inputs=candidates,
                ))
    return ObservedHistoryProjection(selection, rebuilt, readiness, tuple(frontiers))


__all__ = (
    "HistorySelection",
    "ObservedHistoryProjection",
    "reconstruct_history_projection",
)
