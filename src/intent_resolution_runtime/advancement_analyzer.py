"""G7B.2B.2: conditional work, lifecycle and successor diagnostics."""

from __future__ import annotations

from dataclasses import dataclass

from .advancement_contract import (
    AdvancementKind as K,
    AdvancementOpportunity,
    AdvancementPrerequisite as P,
)
from .context import ContextEnvelope
from .errors import ValidationError
from .history import HistoryIntegrityError
from .history_evidence import HistoryEvidenceAssembly
from .history_lineage import HistoryLineageIncompleteError, _decode
from .history_projection import (
    HistorySelection,
    ObservedHistoryProjection,
    reconstruct_history_projection,
)
from .identity import RecordIdentity
from .initial_resolution import InitialResolutionFrontierKind as I
from .resolution import ResolvedIntent
from .successor_semantic_resolution import (
    SuccessorResolutionFrontierKind as S,
    orchestrate_successor_resolution,
)
from .work_disposition import WorkDispositionFrontierKind as W


@dataclass(frozen=True, slots=True)
class SuccessorBranchSelection:
    """Explicit analysis scope, not a selection for execution or disclosure."""

    predecessor_identity: RecordIdentity
    context_identity: RecordIdentity
    continuation_identities: tuple[RecordIdentity, ...]

    def __post_init__(self) -> None:
        if (type(self.predecessor_identity) is not RecordIdentity
                or type(self.context_identity) is not RecordIdentity):
            raise ValidationError("exact successor branch identity anchors required")
        values = self.continuation_identities
        if (type(values) is not tuple or not values
                or any(type(value) is not RecordIdentity for value in values)):
            raise ValidationError("nonempty exact continuation identities required")
        if len(set(values)) != len(values):
            raise ValidationError("duplicate continuation identity")
        object.__setattr__(self, "continuation_identities", tuple(sorted(values, key=str)))


@dataclass(frozen=True, slots=True)
class AdvancementAnalysis:
    """Conditional diagnostic view; neither a schedule nor a grant."""

    projection: ObservedHistoryProjection
    opportunities: tuple[AdvancementOpportunity, ...]

    @property
    def limitations(self) -> tuple[str, ...]:
        return self.projection.limitations + (
            "SUCCESSOR_SELECTION_NOT_AUTHENTICATED",
            "PROVIDER_COMMITMENT_STATE_UNVERIFIED",
            "NO_TRANSITION_SELECTED_OR_AUTHORIZED",
        )


def analyze_advancement(
    evidence: HistoryEvidenceAssembly, selection: HistorySelection,
    *, successor_branch: SuccessorBranchSelection | None = None,
) -> AdvancementAnalysis:
    """Replay native history and describe conditional advancement opportunities.

    The entire explicit selected slice is the conservative evidence basis of
    each diagnostic, plus its separately observed context anchor. Subjects
    identify the selected material relevant to the individual opportunity.
    Absence within the slice is not global absence. No transition is selected,
    no new context is invented and no callbacks or repositories are accepted.
    Earlier observed resolutions remain in the projection but are never
    offered new work by this analyzer. Explicit branch selection permits analysis
    of a candidate-free successor frontier, never an actual provider call.
    """
    if successor_branch is not None and type(successor_branch) is not SuccessorBranchSelection:
        raise ValidationError("exact SuccessorBranchSelection required")
    projection = reconstruct_history_projection(evidence, selection)
    work_history = projection.readiness.dataflow_history.lifecycle_history.governance_history.work_history
    initial = work_history.initial_resolution
    tail = projection.lineage.last_observed_output
    result: list[AdvancementOpportunity] = []
    common = set()
    if projection.missing_expected_sources:
        common.add("EXPECTED_SOURCE_NOT_OBSERVED")

    def emit(kind, *, predecessor=None, context=None, plan=None, step=None,
             subjects=(), blockers=(), material=()):
        if context is None and kind is not K.SUCCESSOR_BRANCH_PREPARATION:
            context = selection.initial_context_identity
        basis = set(selection.explicit_identities)
        if context is not None:
            basis.add(context)
        result.append(AdvancementOpportunity(
            kind=kind,
            intent_request_identity=selection.request_identity,
            evidence_identities=tuple(sorted(basis, key=str)),
            predecessor_identity=predecessor,
            context_identity=context,
            work_plan_identity=plan,
            step_ref=step,
            subject_identities=tuple(sorted(set(subjects), key=str)),
            semantic_blockers=tuple(sorted(common | set(blockers))),
            required_material=tuple(sorted(set(material), key=str)),
        ))

    initial_kinds = {
        I.RESOLUTION_INPUT_REQUIRED: K.INITIAL_PROPOSAL,
        I.ADMISSION_REQUIRED: K.INITIAL_ADMISSION,
        I.ADJUDICATION_REQUIRED: K.INITIAL_ADJUDICATION,
    }
    if initial.kind in initial_kinds:
        emit(initial_kinds[initial.kind], subjects=tuple(c.identity for c in initial.candidate_inputs))

    if successor_branch is not None and (
        type(tail) is not ResolvedIntent or successor_branch.predecessor_identity != tail.identity
    ):
        raise ValidationError("successor branch must target the last observed ResolvedIntent")
    if type(tail) is not ResolvedIntent:
        return AdvancementAnalysis(projection, tuple(result))

    entry = next(item for item in projection.resolutions
                 if item.dataflow.lifecycle.lifecycle.predecessor.identity == tail.identity)
    lifecycle = entry.dataflow.lifecycle.lifecycle
    # Missing Outcome is not proof of dispatch, failure or retry eligibility.
    for attempt in lifecycle.outcome_pending_attempts:
        emit(K.OUTCOME_RECONCILIATION, predecessor=tail.identity,
             context=tail.context_envelope_identity, subjects=(attempt.identity,),
             material=(P.OUTCOME_EVIDENCE,))

    unknown = {outcome.identity for outcome in lifecycle.material_unknown_outcomes}
    interrupted = {outcome.identity for outcome in lifecycle.interrupted_outcomes}
    for identity in sorted(unknown | interrupted, key=str):
        blockers = ()
        if identity in unknown:
            blockers += ("MATERIAL_OUTCOME_UNKNOWN",)
        if identity in interrupted:
            blockers += ("OUTCOME_INTERRUPTED",)
        emit(K.MATERIAL_UNCERTAINTY_REVIEW, predecessor=tail.identity,
             context=tail.context_envelope_identity, subjects=(identity,),
             blockers=blockers, material=(P.OUTCOME_EVIDENCE,))

    branch_blockers = set()
    if lifecycle.reentry_ambiguity_source_identities:
        branch_blockers.add("CONTINUATION_REENTRY_AMBIGUOUS")
    if lifecycle.reentry_pending_sources:
        branch_blockers.add("CONTINUATION_REENTRY_PENDING")
    for source in lifecycle.reentry_pending_sources:
        emit(K.CONTINUATION_REENTRY, predecessor=tail.identity,
             context=tail.context_envelope_identity, subjects=(source.identity,),
             blockers=("CONTINUATION_REENTRY_AMBIGUOUS",)
             if lifecycle.reentry_ambiguity_source_identities else ())

    available = {item.identity: item for item in lifecycle.unconsumed_continuation_inputs}
    pending = tuple(f for f in projection.successor_frontiers
                    if f.predecessor.identity == tail.identity
                    and f.kind is not S.RESOLUTION_OUTPUT_AVAILABLE)

    def branch_key(frontier):
        return (frontier.context_envelope_identity,
                tuple(sorted((item.identity for item in frontier.continuation_inputs), key=str)))

    if successor_branch is not None:
        if not set(successor_branch.continuation_identities) <= set(available):
            raise ValidationError("successor branch requires exact unconsumed selected inputs")
        context_record = next((r for r in projection.evidence.records
                               if r.identity == successor_branch.context_identity), None)
        if context_record is None:
            raise HistoryLineageIncompleteError("missing explicit successor context")
        if context_record.record_type != ContextEnvelope.SCHEMA:
            raise HistoryIntegrityError("explicit successor context has wrong schema")
        context = _decode(context_record, ContextEnvelope.from_json_bytes)
        inputs = tuple(available[i] for i in successor_branch.continuation_identities)
        key = (context.identity, successor_branch.continuation_identities)
        if pending and not any(branch_key(f) == key for f in pending):
            raise ValidationError("new branch would bypass an observed successor candidate")
        if not pending:
            pending = (orchestrate_successor_resolution(tail, context, inputs),)

    if len(pending) > 1:
        branch_blockers.add("COMPETING_SUCCESSOR_BRANCHES")
    if pending:
        kinds = {
            S.RESOLUTION_INPUT_REQUIRED: K.SUCCESSOR_PROPOSAL,
            S.ADMISSION_REQUIRED: K.SUCCESSOR_ADMISSION,
            S.ADJUDICATION_REQUIRED: K.SUCCESSOR_ADJUDICATION,
        }
        for frontier in pending:
            emit(kinds[frontier.kind], predecessor=tail.identity,
                 context=frontier.context_envelope_identity,
                 subjects=tuple(item.identity for item in frontier.continuation_inputs)
                 + tuple(item.identity for item in frontier.candidate_inputs),
                 blockers=tuple(branch_blockers))
    elif available:
        # Subjects are the available set to review, not an inferred branch.
        emit(K.SUCCESSOR_BRANCH_PREPARATION, predecessor=tail.identity,
             subjects=tuple(available), blockers=tuple(branch_blockers),
             material=(P.CONTEXT_SELECTION, P.CONTINUATION_SELECTION))

    if available or lifecycle.reentry_pending_sources or lifecycle.reentry_ambiguity_source_identities or pending:
        common.add("CONTINUATION_REVIEW_REQUIRED")

    work = entry.dataflow.lifecycle.governance.work
    disposition = work.disposition

    def for_tail(kind, **kwargs):
        emit(kind, predecessor=tail.identity, context=tail.context_envelope_identity, **kwargs)

    work_kinds = {
        W.PROPOSAL_INPUT_REQUIRED: K.WORK_PROPOSAL,
        W.ADMISSION_REQUIRED: K.WORK_ADMISSION,
        W.ADJUDICATION_REQUIRED: K.WORK_ADJUDICATION,
    }
    if disposition.kind in work_kinds:
        for_tail(work_kinds[disposition.kind],
                 subjects=tuple(c.identity for c in disposition.candidate_inputs))
        return AdvancementAnalysis(projection, tuple(result))

    binding = work.binding
    governance = entry.dataflow.lifecycle.governance.governance
    if binding is None or governance is None:
        return AdvancementAnalysis(projection, tuple(result))
    plan = governance.work_plan.identity
    admitted = disposition.disposition_output
    assert admitted is not None
    admitted_id = admitted.identity

    if binding.missing_rule_references:
        for_tail(K.BINDING_MATERIAL, plan=plan, subjects=(admitted_id,),
                 material=(P.BINDING_RULE,))
    if binding.pending_rules:
        for_tail(K.BINDING_EVALUATION, plan=plan,
                 subjects=tuple(rule.identity for rule in binding.pending_rules),
                 material=(P.BINDING_INPUT,))
    if binding.binding_issues:
        for_tail(K.BINDING_MATERIAL, plan=plan,
                 subjects=tuple(issue.identity for issue in binding.binding_issues),
                 blockers=("BINDING_ISSUE_REVIEW_REQUIRED",), material=(P.BINDING_INPUT,))

    requirements = {r.step_ref: r for r in governance.pending_capability_requirements}
    evaluations = {e.requirement.step_ref: e for e in governance.capability_evaluations}
    pending_reviews = {s.step_ref: p for p in governance.governance_pending_proposals
                       for s in p.proposed_steps}
    attempts = {a.step_ref: a for a in lifecycle.attempts}
    readiness = {s.step_ref: s for s in entry.steps}
    for step in governance.work_plan.steps:
        ref = step.step_ref
        blockers = set(readiness[ref].blockers)
        # Never propose upstream construction on an already observed Attempt.
        if ref not in attempts:
            upstream = () if binding.external_binding_complete else ("EXTERNAL_BINDING_INCOMPLETE",)
            if ref in governance.capability_disposition_required_step_refs:
                for_tail(K.CAPABILITY_REQUIREMENT, plan=plan, step=ref, subjects=(admitted_id,),
                         blockers=upstream, material=(P.CAPABILITY_REQUIREMENT,))
            elif ref in requirements:
                for_tail(K.CAPABILITY_EVALUATION, plan=plan, step=ref,
                         subjects=(requirements[ref].identity,), blockers=upstream,
                         material=(P.CAPABILITY_CATALOG,))
            elif ref in governance.proposal_disposition_required_step_refs:
                for_tail(K.GOVERNANCE_PROPOSAL, plan=plan, step=ref,
                         subjects=(evaluations[ref].identity,), blockers=upstream)
            elif ref in pending_reviews:
                for_tail(K.GOVERNANCE_REVIEW, plan=plan, step=ref,
                         subjects=(pending_reviews[ref].identity,), blockers=upstream)
            for grant in governance.authorization_materialization_frontier:
                if ref in grant.authorized_step_refs:
                    # The derived grant is not independently observed material.
                    for_tail(K.AUTHORIZATION_MATERIALIZATION, plan=plan, step=ref,
                             subjects=(grant.decision.identity,), blockers=upstream)

        grants = tuple(a.identity for a in governance.authorizations if ref in a.authorized_step_refs)
        subjects = (admitted_id,) + grants
        material = ()
        if not grants:
            blockers.add("AUTHORIZATION_NOT_OBSERVED")
            material = (P.AUTHORIZATION,)
        if ref in governance.denied_step_refs:
            blockers.add("GOVERNANCE_DENIED")
        if ref in governance.constrained_step_refs:
            blockers.add("GOVERNANCE_CONSTRAINED")
        if ref in governance.review_required_step_refs:
            blockers.add("GOVERNANCE_REVIEW_REQUIRED")
        if ref in governance.governance_unmentioned_step_refs:
            blockers.add("GOVERNANCE_STEP_UNMENTIONED")
        if ref in evaluations and not any(m.requirement.step_ref == ref for m in governance.capability_matches):
            blockers.add("CAPABILITY_MATCH_NOT_ESTABLISHED")
        if ref in attempts:
            subjects += (attempts[ref].identity,)
        for_tail(K.INITIAL_ATTEMPT, plan=plan, step=ref, subjects=subjects,
                 blockers=tuple(blockers), material=material)

    # Deterministic presentation, not scheduling or priority.
    result.sort(key=lambda o: (
        o.kind.value, "" if o.predecessor_identity is None else str(o.predecessor_identity),
        "" if o.step_ref is None else o.step_ref.namespace,
        "" if o.step_ref is None else o.step_ref.value,
        tuple(map(str, o.subject_identities)),
    ))
    return AdvancementAnalysis(projection, tuple(result))


__all__ = ("SuccessorBranchSelection", "AdvancementAnalysis", "analyze_advancement")
