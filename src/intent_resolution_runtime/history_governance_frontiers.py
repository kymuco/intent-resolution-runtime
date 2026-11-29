"""Compose observed work history with the existing M2.3 frontier."""

from __future__ import annotations

from dataclasses import dataclass, field

from .capability_governance import (
    CapabilityGovernanceFrontier,
    orchestrate_capability_governance,
)
from .capability_match import CapabilityRequirement
from .capability_match_evaluation import CapabilityMatchEvaluation
from .errors import ValidationError
from .governance import Authorization, GovernanceDecision
from .history_evidence import HistoryEvidenceAssembly
from .history_lineage import (
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    _decode,
)
from .history_work_frontiers import (
    ObservedResolutionWorkFrontiers,
    ObservedWorkHistory,
    _selection,
    reconstruct_work_history,
)
from .identity import RecordIdentity
from .work import WorkPlan
from .work_disposition import AdmittedWorkPlan
from .work_proposal import WorkProposal


@dataclass(frozen=True, slots=True)
class ObservedCapabilityGovernance:
    """One observed resolution's work and historical M2.3 projection."""

    work: ObservedResolutionWorkFrontiers
    governance: CapabilityGovernanceFrontier | None


@dataclass(frozen=True, slots=True)
class ObservedGovernanceHistory:
    """Selected historical graph, not current permission or dispatch authority."""

    work_history: ObservedWorkHistory
    resolutions: tuple[ObservedCapabilityGovernance, ...]


@dataclass(slots=True)
class _GovernanceMaterial:
    plan: WorkPlan
    requirements: list[CapabilityRequirement] = field(default_factory=list)
    evaluations: list[CapabilityMatchEvaluation] = field(default_factory=list)
    proposals: list[WorkProposal] = field(default_factory=list)
    decisions: list[GovernanceDecision] = field(default_factory=list)
    authorizations: list[Authorization] = field(default_factory=list)


def reconstruct_governance_history(
    evidence: HistoryEvidenceAssembly,
    *,
    request_identity: RecordIdentity,
    initial_context_identity: RecordIdentity,
    resolution_admitted_identities: tuple[RecordIdentity, ...],
    initial_candidate_identities: tuple[RecordIdentity, ...] = (),
    selected_work_identities: tuple[RecordIdentity, ...] = (),
    selected_governance_identities: tuple[RecordIdentity, ...] = (),
) -> ObservedGovernanceHistory:
    """Compose C2A with M2.3, using independently established Host selections.

    All selected M2.3 records must have been observed and must preserve an
    exactly admitted WorkPlan. M2.3 validates the separately supplied graph
    vertices; nested copies of prerequisites do not admit those prerequisites.
    Catalog snapshots embedded in evaluations are historical contracts, not
    live capability availability. An authorization materialization frontier
    is not a historical Authorization until that exact record is selected.

    This does not authenticate selections, establish source completeness,
    check current authority or execute a transition.
    """
    work = reconstruct_work_history(
        evidence,
        request_identity=request_identity,
        initial_context_identity=initial_context_identity,
        resolution_admitted_identities=resolution_admitted_identities,
        initial_candidate_identities=initial_candidate_identities,
        selected_work_identities=selected_work_identities,
    )

    materials: dict[RecordIdentity, _GovernanceMaterial] = {}
    for entry in work.work:
        admitted = entry.disposition.disposition_output
        if type(admitted) is AdmittedWorkPlan:
            plan = admitted.work_plan
            materials[plan.identity] = _GovernanceMaterial(plan)

    def material(plan: WorkPlan) -> _GovernanceMaterial:
        target = materials.get(plan.identity)
        if target is None or target.plan != plan:
            raise HistoryLineageConflictError(
                "selected governance material lacks the exact admitted WorkPlan"
            )
        return target

    observed = {record.identity: record for record in evidence.records}
    for identity in _selection(
        selected_governance_identities, "governance identities"
    ):
        record = observed.get(identity)
        if record is None:
            raise HistoryLineageIncompleteError(
                "missing observed governance record: " + str(identity)
            )

        if record.record_type == CapabilityRequirement.SCHEMA:
            requirement = _decode(record, CapabilityRequirement.from_json_bytes)
            material(requirement.work_plan).requirements.append(requirement)
        elif record.record_type == CapabilityMatchEvaluation.SCHEMA:
            evaluation = _decode(record, CapabilityMatchEvaluation.from_json_bytes)
            material(evaluation.requirement.work_plan).evaluations.append(evaluation)
        elif record.record_type == WorkProposal.SCHEMA:
            proposal = _decode(record, WorkProposal.from_json_bytes)
            material(proposal.work_plan).proposals.append(proposal)
        elif record.record_type == GovernanceDecision.SCHEMA:
            decision = _decode(record, GovernanceDecision.from_json_bytes)
            material(decision.proposal.work_plan).decisions.append(decision)
        elif record.record_type == Authorization.SCHEMA:
            authorization = _decode(record, Authorization.from_json_bytes)
            material(authorization.decision.proposal.work_plan).authorizations.append(
                authorization
            )
        else:
            raise ValidationError(
                "unsupported selected governance record schema: " + record.record_type
            )

    result: list[ObservedCapabilityGovernance] = []
    for entry in work.work:
        admitted = entry.disposition.disposition_output
        frontier = None
        if type(admitted) is AdmittedWorkPlan:
            selected = materials[admitted.work_plan.identity]
            frontier = orchestrate_capability_governance(
                selected.plan,
                capability_requirements=tuple(selected.requirements),
                capability_evaluations=tuple(selected.evaluations),
                work_proposals=tuple(selected.proposals),
                governance_decisions=tuple(selected.decisions),
                authorizations=tuple(selected.authorizations),
            )
        result.append(ObservedCapabilityGovernance(entry, frontier))
    return ObservedGovernanceHistory(work, tuple(result))


__all__ = (
    "ObservedCapabilityGovernance",
    "ObservedGovernanceHistory",
    "reconstruct_governance_history",
)
