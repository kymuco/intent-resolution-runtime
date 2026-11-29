"""Reconstruct observed plan-local dataflow without selecting active attempts."""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import ValidationError
from .history_evidence import HistoryEvidenceAssembly
from .history_lifecycle_frontiers import (
    ObservedLifecycleHistory,
    ObservedResolutionLifecycle,
    reconstruct_lifecycle_history,
)
from .history_lineage import HistoryLineageConflictError, HistoryLineageIncompleteError, _decode
from .history_work_frontiers import _selection
from .identity import RecordIdentity
from .outcome import CapabilityOutcome
from .plan_local_binding import AdmittedPlanOutput, CandidatePlanOutput, PlanLocalBinding
from .workstep_readiness import AdmittedDataDependency, derive_work_step_readiness


@dataclass(frozen=True, slots=True)
class ObservedResolutionDataflow:
    """Historical dataflow for one resolution; no active selection or readiness."""

    lifecycle: ObservedResolutionLifecycle
    candidates: tuple[CandidatePlanOutput, ...]
    admitted_outputs: tuple[AdmittedPlanOutput, ...]
    local_bindings: tuple[PlanLocalBinding, ...]
    data_dependencies: tuple[AdmittedDataDependency, ...]


@dataclass(frozen=True, slots=True)
class ObservedDataflowHistory:
    """Noncanonical composition of selected observations and exact dependencies."""

    lifecycle_history: ObservedLifecycleHistory
    resolutions: tuple[ObservedResolutionDataflow, ...]


@dataclass(slots=True)
class _DataflowMaterial:
    lifecycle: ObservedResolutionLifecycle
    candidates: list[CandidatePlanOutput] = field(default_factory=list)
    outputs: list[AdmittedPlanOutput] = field(default_factory=list)
    bindings: list[PlanLocalBinding] = field(default_factory=list)
    dependencies: list[AdmittedDataDependency] = field(default_factory=list)


def reconstruct_dataflow_history(
    evidence: HistoryEvidenceAssembly,
    *,
    request_identity: RecordIdentity,
    initial_context_identity: RecordIdentity,
    resolution_admitted_identities: tuple[RecordIdentity, ...],
    initial_candidate_identities: tuple[RecordIdentity, ...] = (),
    selected_work_identities: tuple[RecordIdentity, ...] = (),
    selected_governance_identities: tuple[RecordIdentity, ...] = (),
    selected_lifecycle_identities: tuple[RecordIdentity, ...] = (),
    continuation_source_identities: tuple[RecordIdentity, ...] = (),
    selected_dataflow_identities: tuple[RecordIdentity, ...] = (),
) -> ObservedDataflowHistory:
    """Reconstruct selected dataflow while preserving historical alternatives.

    Host establishes admission of each selected canonical admission or bundle.
    An output admission requires a separately selected candidate; a binding
    requires its separately selected output admission. The canonical binding
    bundle validates its embedded admitted rule and bound value by replay,
    without promoting either into external binding history.

    Each data-only release is checked using the existing readiness validator
    on its exact producer and referenced bindings. Its readiness result is
    deliberately discarded: this is an isolated edge check, not the selected
    active graph. Competing historical records remain observations. Current
    authority, assessment authenticity, completeness and retries are not
    established. No provider, repository or admission operation occurs.
    """
    history = reconstruct_lifecycle_history(
        evidence,
        request_identity=request_identity,
        initial_context_identity=initial_context_identity,
        resolution_admitted_identities=resolution_admitted_identities,
        initial_candidate_identities=initial_candidate_identities,
        selected_work_identities=selected_work_identities,
        selected_governance_identities=selected_governance_identities,
        selected_lifecycle_identities=selected_lifecycle_identities,
        continuation_source_identities=continuation_source_identities,
    )
    materials = {
        item.lifecycle.predecessor.identity: _DataflowMaterial(item)
        for item in history.resolutions
    }
    by_plan: dict[RecordIdentity, _DataflowMaterial] = {}
    for item in materials.values():
        external = item.lifecycle.governance.work.binding
        if external is not None and external.work_plan is not None:
            by_plan[external.work_plan.identity] = item

    def material_for_outcome(outcome: CapabilityOutcome) -> _DataflowMaterial:
        plan = outcome.attempt.capability_evaluation.requirement.work_plan
        target = by_plan.get(plan.identity)
        if target is None or target.lifecycle.governance.work.binding.work_plan != plan:
            raise HistoryLineageConflictError("dataflow lacks exact admitted WorkPlan")
        if outcome not in target.lifecycle.lifecycle.outcomes:
            raise HistoryLineageIncompleteError("dataflow lacks separately selected Outcome")
        return target

    observed = {record.identity: record for record in evidence.records}
    for identity in _selection(selected_dataflow_identities, "dataflow identities"):
        record = observed.get(identity)
        if record is None:
            raise HistoryLineageIncompleteError("missing observed dataflow record: " + str(identity))
        if record.record_type == CandidatePlanOutput.SCHEMA:
            candidate = _decode(record, CandidatePlanOutput.from_json_bytes)
            material_for_outcome(candidate.outcome).candidates.append(candidate)
        elif record.record_type == AdmittedPlanOutput.SCHEMA:
            output = _decode(record, AdmittedPlanOutput.from_json_bytes)
            material_for_outcome(output.candidate.outcome).outputs.append(output)
        elif record.record_type == PlanLocalBinding.SCHEMA:
            binding = _decode(record, PlanLocalBinding.from_json_bytes)
            material_for_outcome(binding.admitted_output.candidate.outcome).bindings.append(binding)
        elif record.record_type == AdmittedDataDependency.SCHEMA:
            dependency = _decode(record, AdmittedDataDependency.from_json_bytes)
            target = by_plan.get(dependency.work_plan_identity)
            if target is None:
                raise HistoryLineageConflictError("data dependency lacks exact admitted WorkPlan")
            target.dependencies.append(dependency)
        else:
            raise ValidationError("unsupported selected dataflow record schema: " + record.record_type)

    result: list[ObservedResolutionDataflow] = []
    for target in materials.values():
        for output in target.outputs:
            if output.candidate not in target.candidates:
                raise HistoryLineageIncompleteError("output admission lacks separately selected candidate")
        for binding in target.bindings:
            if binding.admitted_output not in target.outputs:
                raise HistoryLineageIncompleteError("local binding lacks separately selected output admission")

        bindings = {binding.identity: binding for binding in target.bindings}
        outcomes = {outcome.identity: outcome for outcome in target.lifecycle.lifecycle.outcomes}
        for dependency in target.dependencies:
            outcome = outcomes.get(dependency.producer_outcome_identity)
            if outcome is None:
                raise HistoryLineageIncompleteError("dependency lacks separately selected producer Outcome")
            if any(identity not in bindings for identity in dependency.binding_identities):
                raise HistoryLineageIncompleteError("dependency lacks separately selected local binding")
            selected_bindings = tuple(bindings[identity] for identity in dependency.binding_identities)
            external = target.lifecycle.governance.work.binding
            # Check the isolated edge, not the complete active step graph.
            derive_work_step_readiness(
                external, dependency.consumer_step_ref,
                attempts=(outcome.attempt,), outcomes=(outcome,),
                local_bindings=selected_bindings, data_dependencies=(dependency,),
            )
        result.append(ObservedResolutionDataflow(
            target.lifecycle, tuple(target.candidates), tuple(target.outputs),
            tuple(target.bindings), tuple(target.dependencies),
        ))
    return ObservedDataflowHistory(history, tuple(result))


__all__ = (
    "ObservedDataflowHistory",
    "ObservedResolutionDataflow",
    "reconstruct_dataflow_history",
)
