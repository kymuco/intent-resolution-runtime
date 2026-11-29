"""Compose complete selected plan graphs with existing initial-attempt readiness."""

from __future__ import annotations

from dataclasses import dataclass, replace

from .history_dataflow import (
    ObservedDataflowHistory,
    ObservedResolutionDataflow,
    reconstruct_dataflow_history,
)
from .history_evidence import HistoryEvidenceAssembly
from .history_lineage import HistoryLineageConflictError
from .identity import RecordIdentity
from .intent import StableRef
from .workstep_readiness import WorkStepReadiness, derive_work_step_readiness


@dataclass(frozen=True, slots=True)
class ObservedResolutionReadiness:
    """Conditional semantic readiness of one observed plan, never authority."""

    dataflow: ObservedResolutionDataflow
    steps: tuple[WorkStepReadiness, ...]


@dataclass(frozen=True, slots=True)
class ObservedReadinessHistory:
    """Read-only projection over all supplied resolution and work slices."""

    dataflow_history: ObservedDataflowHistory
    resolutions: tuple[ObservedResolutionReadiness, ...]


def reconstruct_readiness_history(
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
) -> ObservedReadinessHistory:
    """Apply existing readiness to every step of each entire selected graph.

    The Host must establish completeness and admission of the selected slice;
    this function cannot prove either. It never chooses between competing
    records. V1 conservatively rejects competing admitted outputs even when
    they have not been bound, and passes all selected attempts, outcomes,
    bindings and dependencies to the existing readiness validator.

    Historical input drift is also reported for an attempted target itself
    (the underlying validator checks ancestors). Such drift blocks all steps
    of this plan. An observed successor blocks new initial attempts on its
    predecessor. Absence of a successor is not proof of a current active tip.
    Readiness remains conditional on the supplied graph, not current authority,
    dispatch commitment, use admission, or retry eligibility.
    """
    history = reconstruct_dataflow_history(
        evidence,
        request_identity=request_identity,
        initial_context_identity=initial_context_identity,
        resolution_admitted_identities=resolution_admitted_identities,
        initial_candidate_identities=initial_candidate_identities,
        selected_work_identities=selected_work_identities,
        selected_governance_identities=selected_governance_identities,
        selected_lifecycle_identities=selected_lifecycle_identities,
        continuation_source_identities=continuation_source_identities,
        selected_dataflow_identities=selected_dataflow_identities,
    )
    resolutions: list[ObservedResolutionReadiness] = []
    for entry in history.resolutions:
        lifecycle = entry.lifecycle.lifecycle
        external = entry.lifecycle.governance.work.binding
        if external is None or external.work_plan is None:
            resolutions.append(ObservedResolutionReadiness(entry, ()))
            continue

        slots: dict[StableRef, RecordIdentity] = {}
        for output in entry.admitted_outputs:
            slot = output.candidate.symbolic_reference.slot_ref
            previous = slots.get(slot)
            if previous is not None and previous != output.identity:
                raise HistoryLineageConflictError(
                    "competing selected admitted outputs for one plan slot"
                )
            slots[slot] = output.identity

        # All records are supplied for every target: never filter out an
        # inconvenient competing Attempt, binding, or release.
        derived = tuple(
            derive_work_step_readiness(
                external, step.step_ref,
                attempts=lifecycle.attempts,
                outcomes=lifecycle.outcomes,
                local_bindings=entry.local_bindings,
                data_dependencies=entry.data_dependencies,
            )
            for step in external.work_plan.steps
        )
        by_step = {step.step_ref: step for step in derived}
        global_blockers: set[str] = set()
        for attempt in lifecycle.attempts:
            if attempt.bound_inputs != by_step[attempt.step_ref].bound_inputs:
                ref = attempt.step_ref
                global_blockers.add(f"HISTORICAL_INPUT_DRIFT:{ref.namespace}:{ref.value}")
        if lifecycle.successor_lineage is not None:
            global_blockers.add("OBSERVED_SUCCESSOR_EXISTS")

        steps = tuple(
            replace(step, blockers=tuple(sorted(set(step.blockers) | global_blockers)))
            for step in derived
        )
        resolutions.append(ObservedResolutionReadiness(entry, steps))

    return ObservedReadinessHistory(history, tuple(resolutions))


__all__ = (
    "ObservedReadinessHistory",
    "ObservedResolutionReadiness",
    "reconstruct_readiness_history",
)
