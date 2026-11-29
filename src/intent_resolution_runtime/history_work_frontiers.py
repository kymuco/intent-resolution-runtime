"""Compose existing resolution and work frontiers from selected history."""

from __future__ import annotations

from dataclasses import dataclass, field

from .binding import BindingEvaluation, BindingIssue, BindingRule, BoundValue
from .errors import ValidationError
from .history import HistoryRecord
from .history_evidence import HistoryEvidenceAssembly
from .history_lineage import (
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    ResolutionLineageView,
    _decode,
    reconstruct_resolution_lineage,
)
from .identity import RecordIdentity
from .initial_resolution import InitialResolutionFrontier, orchestrate_initial_resolution
from .resolution import CandidateResolution, ResolvedIntent
from .work_binding import WorkBindingFrontier, orchestrate_work_binding
from .work_disposition import (
    AdmittedWorkPlan,
    CandidateWorkDisposition,
    NoOperationalWork,
    WorkDispositionFrontier,
    WorkDispositionOutput,
    orchestrate_work_disposition,
)


@dataclass(frozen=True, slots=True)
class ObservedResolutionWorkFrontiers:
    """Observed M2.2 material for one exact resolved output, not an active tip."""

    resolved_intent: ResolvedIntent
    disposition: WorkDispositionFrontier
    binding: WorkBindingFrontier | None


@dataclass(frozen=True, slots=True)
class ObservedWorkHistory:
    """Non-canonical projection of selected history; no authority or completeness."""

    lineage: ResolutionLineageView
    initial_resolution: InitialResolutionFrontier
    work: tuple[ObservedResolutionWorkFrontiers, ...]


@dataclass(slots=True)
class _WorkMaterial:
    candidates: list[CandidateWorkDisposition] = field(default_factory=list)
    outputs: list[WorkDispositionOutput] = field(default_factory=list)
    rules: list[BindingRule] = field(default_factory=list)
    evaluations: list[BindingEvaluation] = field(default_factory=list)


def _selection(identities: tuple[RecordIdentity, ...], label: str) -> tuple[RecordIdentity, ...]:
    if type(identities) is not tuple or any(
        type(identity) is not RecordIdentity for identity in identities
    ):
        raise ValidationError(label + " must be a tuple of RecordIdentity values")
    if len(set(identities)) != len(identities):
        raise ValidationError("duplicate " + label)
    return tuple(sorted(identities, key=str))


def reconstruct_work_history(
    evidence: HistoryEvidenceAssembly,
    *,
    request_identity: RecordIdentity,
    initial_context_identity: RecordIdentity,
    resolution_admitted_identities: tuple[RecordIdentity, ...],
    initial_candidate_identities: tuple[RecordIdentity, ...] = (),
    selected_work_identities: tuple[RecordIdentity, ...] = (),
) -> ObservedWorkHistory:
    """Reconstruct the C1 chain and replay its initial and M2.2 frontiers.

    The caller independently establishes admission of selected outputs, rules
    and evaluations and supplies the candidate material for the intended scope.
    No record is promoted merely because it exists in the observation. Missing
    selected records fail; omitted records do not prove global absence.
    Existing orchestrators validate all supplied graph slices without admitters.
    Successor lifecycle and continuation evidence remain independently unverified.
    """
    lineage = reconstruct_resolution_lineage(
        evidence,
        request_identity=request_identity,
        initial_context_identity=initial_context_identity,
        admitted_identities=resolution_admitted_identities,
    )
    records = {record.identity: record for record in evidence.records}

    def observed(identity: RecordIdentity) -> HistoryRecord:
        record = records.get(identity)
        if record is None:
            raise HistoryLineageIncompleteError("missing observed record: " + str(identity))
        return record

    candidates: list[CandidateResolution] = []
    for identity in _selection(initial_candidate_identities, "initial candidate identities"):
        record = observed(identity)
        if record.record_type != CandidateResolution.SCHEMA:
            raise ValidationError("initial candidate selection requires CandidateResolution")
        candidates.append(_decode(record, CandidateResolution.from_json_bytes))

    initial_output = lineage.initial_output
    initial = orchestrate_initial_resolution(
        lineage.request,
        lineage.initial_context,
        candidate_inputs=tuple(candidates),
        admitted_outputs=() if initial_output is None else (initial_output,),
    )

    resolved_outputs = tuple(
        output for output in lineage.outputs if type(output) is ResolvedIntent
    )
    work_by_intent = {output.identity: _WorkMaterial() for output in resolved_outputs}

    def material(identity: RecordIdentity) -> _WorkMaterial:
        target = work_by_intent.get(identity)
        if target is None:
            raise HistoryLineageConflictError(
                "selected work material is outside the observed ResolvedIntent lineage"
            )
        return target

    for identity in _selection(selected_work_identities, "work identities"):
        record = observed(identity)
        if record.record_type == CandidateWorkDisposition.SCHEMA:
            candidate = _decode(record, CandidateWorkDisposition.from_json_bytes)
            material(candidate.resolved_intent_identity).candidates.append(candidate)
        elif record.record_type == AdmittedWorkPlan.SCHEMA:
            admitted_plan = _decode(record, AdmittedWorkPlan.from_json_bytes)
            material(admitted_plan.resolved_intent_identity).outputs.append(admitted_plan)
        elif record.record_type == NoOperationalWork.SCHEMA:
            no_work = _decode(record, NoOperationalWork.from_json_bytes)
            material(no_work.resolved_intent_identity).outputs.append(no_work)
        elif record.record_type == BindingRule.SCHEMA:
            rule = _decode(record, BindingRule.from_json_bytes)
            material(rule.resolved_intent_identity).rules.append(rule)
        elif record.record_type == BoundValue.SCHEMA:
            bound = _decode(record, BoundValue.from_json_bytes)
            material(bound.rule.resolved_intent_identity).evaluations.append(bound)
        elif record.record_type == BindingIssue.SCHEMA:
            issue = _decode(record, BindingIssue.from_json_bytes)
            material(issue.rule.resolved_intent_identity).evaluations.append(issue)
        else:
            raise ValidationError("unsupported selected work record schema: " + record.record_type)

    work: list[ObservedResolutionWorkFrontiers] = []
    for output in resolved_outputs:
        selected = work_by_intent[output.identity]
        disposition = orchestrate_work_disposition(
            output,
            candidate_inputs=tuple(selected.candidates),
            admitted_outputs=tuple(selected.outputs),
        )
        admitted = disposition.disposition_output
        binding = None
        if type(admitted) is AdmittedWorkPlan:
            binding = orchestrate_work_binding(
                output,
                work_plans=(admitted.work_plan,),
                binding_rules=tuple(selected.rules),
                binding_evaluations=tuple(selected.evaluations),
            )
        elif selected.rules or selected.evaluations:
            raise HistoryLineageConflictError("selected binding material lacks an admitted WorkPlan")
        work.append(ObservedResolutionWorkFrontiers(output, disposition, binding))

    return ObservedWorkHistory(lineage, initial, tuple(work))


__all__ = (
    "ObservedResolutionWorkFrontiers",
    "ObservedWorkHistory",
    "reconstruct_work_history",
)
