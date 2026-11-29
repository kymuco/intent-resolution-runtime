"""Read-only composition of observed M2.4 capability lifecycle history."""

from __future__ import annotations

from dataclasses import dataclass, field

from .attempt import CapabilityAttempt
from .attempt_outcome_continuation import (
    AttemptOutcomeContinuationFrontier,
    orchestrate_attempt_outcome_continuation,
)
from .binding import BindingIssue
from .capability_match_evaluation import CapabilityMatchIssue
from .continuation import ContinuationInput, ContinuationSource, GovernanceContinuationMaterial
from .errors import ValidationError
from .history_evidence import HistoryEvidenceAssembly
from .history_governance_frontiers import (
    ObservedCapabilityGovernance,
    ObservedGovernanceHistory,
    reconstruct_governance_history,
)
from .history_lineage import HistoryLineageConflictError, HistoryLineageIncompleteError, _decode
from .history_work_frontiers import _selection
from .identity import RecordIdentity
from .outcome import CapabilityOutcome
from .successor_resolution import SuccessorResolutionLineage


@dataclass(frozen=True, slots=True)
class ObservedResolutionLifecycle:
    """One resolved output's observed lifecycle, not a dispatch certificate."""

    governance: ObservedCapabilityGovernance
    lifecycle: AttemptOutcomeContinuationFrontier


@dataclass(frozen=True, slots=True)
class ObservedLifecycleHistory:
    """Noncanonical capability lifecycle projection of selected observations."""

    governance_history: ObservedGovernanceHistory
    resolutions: tuple[ObservedResolutionLifecycle, ...]


@dataclass(slots=True)
class _LifecycleMaterial:
    governance: ObservedCapabilityGovernance
    attempts: list[CapabilityAttempt] = field(default_factory=list)
    outcomes: list[CapabilityOutcome] = field(default_factory=list)
    sources: list[ContinuationSource] = field(default_factory=list)
    inputs: list[ContinuationInput] = field(default_factory=list)
    lineages: list[SuccessorResolutionLineage] = field(default_factory=list)


def reconstruct_lifecycle_history(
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
) -> ObservedLifecycleHistory:
    """Compose C2B and M2.4 without admission, execution or recovery policy.

    The caller independently establishes admission and scope of all selections.
    Attempts, outcomes and re-entry inputs require separate exact observation.
    Presented authorizations and evaluations must appear in the selected M2.3
    slice. Continuation sources have a separate selection role; nested records
    do not implicitly select their prerequisites. Worker lifecycle and plan-local
    binding issue sources are not supported in this capability-only substage.

    No current authority, use admission, dispatch commitment, bound-input
    readiness, global completeness or retry permission is established here.
    """
    history = reconstruct_governance_history(
        evidence,
        request_identity=request_identity,
        initial_context_identity=initial_context_identity,
        resolution_admitted_identities=resolution_admitted_identities,
        initial_candidate_identities=initial_candidate_identities,
        selected_work_identities=selected_work_identities,
        selected_governance_identities=selected_governance_identities,
    )
    materials = {
        item.work.resolved_intent.identity: _LifecycleMaterial(item)
        for item in history.resolutions
    }
    observed = {record.identity: record for record in evidence.records}

    def material(identity: RecordIdentity) -> _LifecycleMaterial:
        target = materials.get(identity)
        if target is None:
            raise HistoryLineageConflictError("selected lifecycle material is outside resolution lineage")
        return target

    def lookup(identity: RecordIdentity):
        record = observed.get(identity)
        if record is None:
            raise HistoryLineageIncompleteError("missing observed lifecycle record: " + str(identity))
        return record

    for identity in _selection(selected_lifecycle_identities, "lifecycle identities"):
        record = lookup(identity)
        if record.record_type == CapabilityAttempt.SCHEMA:
            attempt = _decode(record, CapabilityAttempt.from_json_bytes)
            evaluation = attempt.capability_evaluation
            plan = evaluation.requirement.work_plan
            target = material(plan.resolved_intent_identity)
            frontier = target.governance.governance
            if frontier is None or frontier.work_plan != plan:
                raise HistoryLineageConflictError("attempt lacks exact admitted WorkPlan")
            if evaluation not in frontier.capability_evaluations:
                raise HistoryLineageIncompleteError("attempt lacks separately selected capability evaluation")
            if any(grant not in frontier.authorizations for grant in attempt.presented_authorizations):
                raise HistoryLineageIncompleteError("attempt lacks separately selected presented authorization")
            target.attempts.append(attempt)
        elif record.record_type == CapabilityOutcome.SCHEMA:
            outcome = _decode(record, CapabilityOutcome.from_json_bytes)
            plan = outcome.attempt.capability_evaluation.requirement.work_plan
            material(plan.resolved_intent_identity).outcomes.append(outcome)
        elif record.record_type == ContinuationInput.SCHEMA:
            item = _decode(record, ContinuationInput.from_json_bytes)
            material(item.resolved_intent_identity).inputs.append(item)
        else:
            raise ValidationError("unsupported selected lifecycle record schema: " + record.record_type)

    for identity in _selection(continuation_source_identities, "continuation source identities"):
        record = lookup(identity)
        source: ContinuationSource
        if record.record_type == CapabilityOutcome.SCHEMA:
            source = _decode(record, CapabilityOutcome.from_json_bytes)
            plan = source.attempt.capability_evaluation.requirement.work_plan
            target = material(plan.resolved_intent_identity)
            if source not in target.outcomes:
                raise HistoryLineageIncompleteError("continuation source lacks separately selected Outcome")
        elif record.record_type == BindingIssue.SCHEMA:
            source = _decode(record, BindingIssue.from_json_bytes)
            target = material(source.rule.resolved_intent_identity)
            binding = target.governance.work.binding
            if binding is None or source not in binding.binding_issues:
                raise HistoryLineageIncompleteError("continuation source lacks selected external BindingIssue")
        elif record.record_type == CapabilityMatchIssue.SCHEMA:
            source = _decode(record, CapabilityMatchIssue.from_json_bytes)
            target = material(source.evaluation.requirement.work_plan.resolved_intent_identity)
            frontier = target.governance.governance
            if frontier is None or source not in frontier.capability_issues:
                raise HistoryLineageIncompleteError("continuation source lacks exact capability issue")
        elif record.record_type == GovernanceContinuationMaterial.SCHEMA:
            source = _decode(record, GovernanceContinuationMaterial.from_json_bytes)
            target = material(source.decision.proposal.work_plan.resolved_intent_identity)
            frontier = target.governance.governance
            if frontier is None or source.decision not in frontier.governance_decisions:
                raise HistoryLineageIncompleteError("continuation source lacks selected GovernanceDecision")
        else:
            raise ValidationError("unsupported selected continuation source schema: " + record.record_type)
        target.sources.append(source)

    for edge in history.work_history.lineage.lineages:
        material(edge.predecessor.identity).lineages.append(edge)

    result: list[ObservedResolutionLifecycle] = []
    for item in history.resolutions:
        predecessor = item.work.resolved_intent
        selected = materials[predecessor.identity]
        frontier = orchestrate_attempt_outcome_continuation(
            predecessor,
            attempts=tuple(selected.attempts),
            outcomes=tuple(selected.outcomes),
            continuation_sources=tuple(selected.sources),
            continuation_inputs=tuple(selected.inputs),
            successor_lineages=tuple(selected.lineages),
        )
        result.append(ObservedResolutionLifecycle(item, frontier))
    return ObservedLifecycleHistory(history, tuple(result))


__all__ = (
    "ObservedLifecycleHistory",
    "ObservedResolutionLifecycle",
    "reconstruct_lifecycle_history",
)
