from __future__ import annotations

from dataclasses import replace
from itertools import permutations

import pytest

from intent_resolution_runtime import (
    AdmittedWorkPlan,
    Authorization,
    GovernanceDecision,
    GovernanceDecisionAttribution,
    GovernanceDecisionComponent,
    GovernanceDecisionKind,
    GovernanceContinuationMaterial,
    GovernanceDirective,
    HistoryEvidenceBatch,
    HistoryRecord,
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    ProposedWorkStep,
    WorkDispositionAdmissionAttribution,
    WorkProposal,
    WorkProposalAttribution,
    assemble_history_evidence,
    reconstruct_lifecycle_history,
    CapabilityAttempt,
    CapabilityAttemptAttribution,
    CapabilityCatalogAttribution,
    CapabilityCatalogSnapshot,
    CapabilityDescriptor,
    CapabilityEffect,
    CapabilityEffectMatch,
    CapabilityEffectRequirement,
    CapabilityMatch,
    CapabilityMatchAttribution,
    CapabilityMatchEvaluation,
    CapabilityMatchEvaluationAttribution,
    CapabilityOutcome,
    CapabilityOutcomeAttribution,
    CapabilityRequestedEffect,
    CapabilityRequestedScope,
    CapabilityRequirement,
    CapabilityScopeMatch,
    CapabilityScopeRequirement,
    ContextEnvelope,
    ContinuationInput,
    ContinuationInputAttribution,
    ContinuationSourceKind,
    EvidenceRelation,
    IntentExpression,
    IntentRequest,
    OriginAttribution,
    OriginKind,
    OutcomeCompletionAssessment,
    OutcomeCompletionState,
    OutcomeEffectAssessment,
    OutcomeEffectCertainty,
    OutcomeEvidence,
    OutcomeEvidenceRole,
    OutcomeLifecycleAssessment,
    OutcomeLifecycleState,
    RecordIdentity,
    ResolutionAttribution,
    ResolvedIntent,
    SourceAttribution,
    StableRef,
    SuccessorResolutionKind,
    SuccessorResolutionLineage,
    ValidationError,
    WorkContinuationMode,
    WorkPlan,
    WorkStep,
)
from intent_resolution_runtime.attempt_outcome_continuation import (
    AttemptOutcomeContinuationFrontier,
    orchestrate_attempt_outcome_continuation,
)

SOURCE_IDENTITY = RecordIdentity("sha256", "8" * 64)
TEMPORAL_IDENTITY = RecordIdentity("sha256", "9" * 64)


def _ref(namespace: str, value: str) -> StableRef:
    return StableRef(namespace, value)


REQUEST = IntentRequest(
    OriginAttribution(OriginKind.HUMAN, _ref("human", "user"), _ref("host.event", "request")),
    _ref("principal", "user"), IntentExpression("Publish the bounded artifact."),
)
CONTEXT = ContextEnvelope(REQUEST.identity, SourceAttribution(
    _ref("host.source", "context"), _ref("host.event", "context")), ())
PREDECESSOR = ResolvedIntent(REQUEST.identity, CONTEXT.identity, ResolutionAttribution(
    _ref("irr.resolver", "semantic"), _ref("irr.event", "resolved")), "Publish bounded artifact.")


def _evaluation(
    predecessor: ResolvedIntent, label: str = "main"
) -> CapabilityMatchEvaluation:
    plan_ref = _ref("irr.work_plan", f"publish-{label}")
    step_ref = _ref("irr.work_step", "publish")
    completion = "Confirm the bounded artifact publication for the requested target."
    step = WorkStep(
        predecessor.identity,
        plan_ref,
        step_ref,
        "artifact.publish",
        "workspace:artifact/report.txt",
        (),
        (),
        (),
        WorkContinuationMode.NONE,
        completion,
        "Publish one bounded artifact.",
    )
    plan = WorkPlan(
        predecessor.identity,
        plan_ref,
        (step,),
        "Complete the bounded artifact publication plan.",
        "Publication plan.",
    )
    requested_scope = CapabilityRequestedScope(
        _ref("irr.capability_requested_scope", f"artifact-{label}"),
        "artifact.path_scope",
        "workspace:artifact/report.txt",
        "Exact artifact target.",
    )
    requested_effect = CapabilityRequestedEffect(
        _ref("irr.capability_requested_effect", f"publish-{label}"),
        "external.publish",
        (requested_scope.scope_ref,),
        "Publish the bounded artifact to the admitted target.",
    )
    requirement = CapabilityRequirement(
        plan,
        step_ref,
        requested_scope.scope_ref,
        (requested_scope,),
        (requested_effect,),
        (),
        "Exact effectful publication capability requirement.",
    )
    descriptor_scope = CapabilityScopeRequirement(
        _ref("irr.capability_scope_requirement", f"artifact-publish-{label}"),
        "artifact.path_scope",
        "Invocation must remain inside the exact artifact target.",
    )
    descriptor_effect = CapabilityEffect(
        _ref("irr.capability_effect", f"external-publish-{label}"),
        "external.publish",
        CapabilityEffectRequirement.UNAVOIDABLE,
        (descriptor_scope.requirement_ref,),
        "Publishing necessarily creates the requested external effect.",
    )
    descriptor = CapabilityDescriptor(
        _ref("irr.capability", f"artifact.publish.{label}"),
        "artifact.publish",
        (),
        (),
        (descriptor_scope,),
        (descriptor_effect,),
        (),
        completion,
        "Bounded artifact publication capability.",
    )
    snapshot = CapabilityCatalogSnapshot(
        _ref("irr.capability_catalog", f"m2.4-{label}"),
        CapabilityCatalogAttribution(
            _ref("irr.host", "test-host"),
            _ref("irr.event", f"catalog-{label}"),
        ),
        "Exact bounded M2.4 planning surface.",
        (descriptor,),
        "M2.4 Catalog snapshot.",
    )
    match = CapabilityMatch(
        CapabilityMatchAttribution(
            _ref("irr.matcher", "exact-v1"),
            _ref("irr.event", f"match-{label}"),
        ),
        requirement,
        snapshot,
        descriptor.capability_ref,
        descriptor.identity,
        (
            CapabilityScopeMatch(
                requested_scope.scope_ref,
                descriptor_scope.requirement_ref,
            ),
        ),
        (),
        (),
        (
            CapabilityEffectMatch(
                requested_effect.effect_ref,
                descriptor_effect.effect_ref,
            ),
        ),
        "Exact effectful publication capability match.",
    )
    return CapabilityMatchEvaluation(
        CapabilityMatchEvaluationAttribution(
            _ref("irr.evaluator", "capability-evaluation-v1"),
            _ref("irr.event", f"evaluation-{label}"),
        ),
        requirement,
        snapshot,
        (match,),
        (),
        "Exhaustive exact Catalog evaluation for M2.4.",
    )


def _attempt(
    predecessor: ResolvedIntent,
    label: str,
    *,
    evaluation: CapabilityMatchEvaluation | None = None,
) -> CapabilityAttempt:
    evaluation = _evaluation(predecessor) if evaluation is None else evaluation
    return CapabilityAttempt(
        CapabilityAttemptAttribution(
            _ref("irr.executor", "artifact-local"),
            _ref("irr.event", f"attempt-{label}"),
        ),
        evaluation,
        evaluation.requirement.step_ref,
        (),
        (),
        f"Exact attributable publication attempt {label}.",
    )


def _evidence(
    label: str,
    roles: tuple[OutcomeEvidenceRole, ...],
    statement: str,
) -> OutcomeEvidence:
    return OutcomeEvidence(
        _ref("irr.outcome_evidence", label),
        SourceAttribution(
            _ref("executor.source", "artifact-local"),
            _ref("executor.event", f"evidence-{label}"),
        ),
        SOURCE_IDENTITY,
        EvidenceRelation.SUPPORTS,
        roles,
        (TEMPORAL_IDENTITY,),
        "artifact.publish attempt",
        statement,
    )


def _outcome(
    attempt: CapabilityAttempt,
    label: str,
    *,
    unknown: bool = False,
) -> CapabilityOutcome:
    effect_ref = attempt.capability_evaluation.requirement.requested_effects[
        0
    ].effect_ref
    if unknown:
        evidence = _evidence(
            f"disconnect-{label}",
            (
                OutcomeEvidenceRole.LIFECYCLE,
                OutcomeEvidenceRole.UNCERTAINTY,
                OutcomeEvidenceRole.TRANSPORT,
            ),
            "Connection ended without enough evidence to establish completion or effect certainty.",
        )
        return CapabilityOutcome(
            CapabilityOutcomeAttribution(
                _ref("irr.outcome_evaluator", "bounded-v1"),
                _ref("irr.event", f"outcome-{label}"),
            ),
            attempt,
            (evidence,),
            OutcomeLifecycleAssessment(
                OutcomeLifecycleState.INTERRUPTED,
                (evidence.evidence_ref,),
                "The normal protocol was interrupted.",
            ),
            OutcomeCompletionAssessment(
                OutcomeCompletionState.UNKNOWN,
                (evidence.evidence_ref,),
                "Completion remains materially unknown.",
            ),
            (
                OutcomeEffectAssessment(
                    effect_ref,
                    OutcomeEffectCertainty.UNKNOWN,
                    (evidence.evidence_ref,),
                    "The requested effect remains materially unknown.",
                ),
            ),
            f"Interrupted materially unknown Outcome {label}.",
        )

    lifecycle = _evidence(
        f"lifecycle-{label}",
        (OutcomeEvidenceRole.LIFECYCLE,),
        "The normal protocol completed.",
    )
    receipt = _evidence(
        f"receipt-{label}",
        (OutcomeEvidenceRole.COMPLETION, OutcomeEvidenceRole.EFFECT),
        "The authoritative receipt confirms completion and the requested effect.",
    )
    return CapabilityOutcome(
        CapabilityOutcomeAttribution(
            _ref("irr.outcome_evaluator", "bounded-v1"),
            _ref("irr.event", f"outcome-{label}"),
        ),
        attempt,
        (lifecycle, receipt),
        OutcomeLifecycleAssessment(
            OutcomeLifecycleState.NORMAL_PROTOCOL_COMPLETED,
            (lifecycle.evidence_ref,),
            "The normal result protocol completed.",
        ),
        OutcomeCompletionAssessment(
            OutcomeCompletionState.SATISFIED,
            (receipt.evidence_ref,),
            "The WorkStep completion contract is satisfied for this Attempt.",
        ),
        (
            OutcomeEffectAssessment(
                effect_ref,
                OutcomeEffectCertainty.CONFIRMED_OCCURRED,
                (receipt.evidence_ref,),
                "The requested publication effect is confirmed.",
            ),
        ),
        f"Confirmed bounded publication Outcome {label}.",
    )


def _continuation(outcome: CapabilityOutcome, label: str) -> ContinuationInput:
    return ContinuationInput(
        ContinuationInputAttribution(
            _ref("irr.host", "m2.4-test"),
            _ref("irr.reentry_event", f"reentry-{label}"),
        ),
        ContinuationSourceKind.CAPABILITY_OUTCOME,
        outcome,
    )


def _successor(predecessor: ResolvedIntent, label: str) -> ResolvedIntent:
    return ResolvedIntent(
        predecessor.intent_request_identity,
        predecessor.context_envelope_identity,
        ResolutionAttribution(
            _ref("irr.resolver", "m2.4-successor"),
            _ref("irr.resolution_event", f"successor-{label}"),
        ),
        f"Successor semantics after exact continuation material {label}.",
    )


def _lineage(
    predecessor: ResolvedIntent,
    continuation: ContinuationInput,
    label: str,
) -> SuccessorResolutionLineage:
    successor = _successor(predecessor, label)
    return SuccessorResolutionLineage(
        predecessor,
        (continuation,),
        SuccessorResolutionKind.RESOLVED_INTENT,
        successor,
    )


EVALUATION = _evaluation(PREDECESSOR)
REQUIREMENT = EVALUATION.requirement
PLAN = REQUIREMENT.work_plan
ADMITTED = AdmittedWorkPlan(
    PREDECESSOR.identity,
    WorkDispositionAdmissionAttribution(_ref("irr.resolver", "work"), _ref("irr.event", "work-admission")),
    PLAN,
)
PROPOSAL = WorkProposal(
    WorkProposalAttribution(_ref("irr.proposer", "planner"), _ref("irr.event", "proposal")),
    PLAN, (ProposedWorkStep(REQUIREMENT.step_ref, EVALUATION),), (), "Bounded proposal.",
)
ALLOW_COMPONENT = GovernanceDecisionComponent(
    _ref("irr.component", "allow"), GovernanceDecisionKind.AUTHORIZE,
    (REQUIREMENT.step_ref,), (), "Allow bounded proposal.",
)
DECISION = GovernanceDecision(
    GovernanceDecisionAttribution(_ref("irr.governance", "host"), _ref("irr.event", "decision"),
                                 _ref("irr.authority", "context"), RecordIdentity("sha256", "5" * 64)),
    PROPOSAL, (ALLOW_COMPONENT,), "Historical governance decision.",
)
GRANT = Authorization(DECISION, ALLOW_COMPONENT.component_ref)
GOVERNANCE = (REQUIREMENT, EVALUATION, PROPOSAL, DECISION, GRANT)
ATTEMPT = replace(_attempt(PREDECESSOR, "main", evaluation=EVALUATION), presented_authorizations=(GRANT,))
OUTCOME = _outcome(ATTEMPT, "main")
UNKNOWN = _outcome(ATTEMPT, "unknown", unknown=True)
INPUT = _continuation(OUTCOME, "main")
EDGE = _lineage(PREDECESSOR, INPUT, "main")


def rebuild(lifecycle=(), *, sources=(), resolutions=(PREDECESSOR,), work=(ADMITTED,),
            governance=GOVERNANCE, extra=(), observed=None):
    values = (REQUEST, CONTEXT, *resolutions, *work, *governance, *lifecycle, *sources, *extra)
    if observed is not None:
        values = observed
    unique = {value.identity: value for value in values}
    evidence = assemble_history_evidence((HistoryEvidenceBatch(_ref("test", "store"), tuple(
        HistoryRecord.from_canonical_bytes(value.canonical_bytes()) for value in unique.values()
    )),))
    return reconstruct_lifecycle_history(
        evidence, request_identity=REQUEST.identity, initial_context_identity=CONTEXT.identity,
        resolution_admitted_identities=tuple(value.identity for value in resolutions),
        selected_work_identities=tuple(value.identity for value in work),
        selected_governance_identities=tuple(value.identity for value in governance),
        selected_lifecycle_identities=tuple(value.identity for value in lifecycle),
        continuation_source_identities=tuple(value.identity for value in sources),
    )


def test_empty_lifecycle_and_unselected_observations() -> None:
    view = rebuild(extra=(ATTEMPT, OUTCOME, INPUT)).resolutions[0].lifecycle
    assert view == orchestrate_attempt_outcome_continuation(PREDECESSOR)


def test_no_resolution_has_no_lifecycle() -> None:
    assert rebuild(resolutions=(), work=(), governance=()).resolutions == ()


def test_attempt_pending_is_not_dispatch_or_retry_authority() -> None:
    view = rebuild((ATTEMPT,)).resolutions[0].lifecycle
    assert view.outcome_pending_attempts == (ATTEMPT,)
    assert not hasattr(view, "dispatch_authorized")


def test_outcome_without_source_remains_unselected() -> None:
    view = rebuild((ATTEMPT, OUTCOME), extra=(INPUT,)).resolutions[0].lifecycle
    assert view.outcomes_not_selected_for_continuation == (OUTCOME,)
    assert view.continuation_inputs == ()


def test_selected_source_pending_reentry() -> None:
    view = rebuild((ATTEMPT, OUTCOME), sources=(OUTCOME,)).resolutions[0].lifecycle
    assert view.reentry_pending_sources == (OUTCOME,)


def test_input_available_and_equivalent_to_existing_frontier() -> None:
    view = rebuild((ATTEMPT, OUTCOME, INPUT), sources=(OUTCOME,)).resolutions[0].lifecycle
    assert view.unconsumed_continuation_inputs == (INPUT,)
    assert view == orchestrate_attempt_outcome_continuation(
        PREDECESSOR, attempts=(ATTEMPT,), outcomes=(OUTCOME,),
        continuation_sources=(OUTCOME,), continuation_inputs=(INPUT,),
    )


def test_unknown_outcome_remains_unknown() -> None:
    view = rebuild((ATTEMPT, UNKNOWN)).resolutions[0].lifecycle
    assert view.material_unknown_outcomes == (UNKNOWN,)
    assert view.interrupted_outcomes == (UNKNOWN,)
    assert view.outcome_pending_attempts == ()


def test_successor_consumes_only_exact_selected_input() -> None:
    result = rebuild((ATTEMPT, OUTCOME, INPUT), sources=(OUTCOME,),
                     resolutions=(PREDECESSOR, EDGE.successor, EDGE))
    first, second = result.resolutions
    assert first.lifecycle.successor_lineage == EDGE
    assert first.lifecycle.unconsumed_continuation_inputs == ()
    assert second.lifecycle.predecessor == EDGE.successor
    assert second.lifecycle.attempts == ()


def test_successor_embedded_input_does_not_establish_selection() -> None:
    with pytest.raises(ValidationError, match="outside the exact supplied"):
        rebuild((ATTEMPT, OUTCOME), sources=(OUTCOME,),
                resolutions=(PREDECESSOR, EDGE.successor, EDGE), extra=(INPUT,))


def test_outcome_embedded_attempt_is_not_admission() -> None:
    with pytest.raises(ValidationError, match="orphaned"):
        rebuild((OUTCOME,), extra=(ATTEMPT,))


def test_input_embedded_source_is_not_selection() -> None:
    with pytest.raises(ValidationError, match="orphaned"):
        rebuild((ATTEMPT, OUTCOME, INPUT))


def test_source_role_does_not_admit_outcome() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="selected Outcome"):
        rebuild((ATTEMPT,), sources=(OUTCOME,))


def test_attempt_requires_separately_selected_evaluation() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="selected capability evaluation"):
        rebuild((ATTEMPT,), governance=(REQUIREMENT,), extra=GOVERNANCE)


def test_attempt_requires_separately_selected_presented_authorization() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="selected presented authorization"):
        rebuild((ATTEMPT,), governance=GOVERNANCE[:-1], extra=(GRANT,))


def test_attempt_without_presented_authorization_is_observed_not_permitted() -> None:
    attempt = replace(ATTEMPT, presented_authorizations=())
    view = rebuild((attempt,), governance=GOVERNANCE[:2]).resolutions[0].lifecycle
    assert view.attempts == (attempt,)


def test_attempt_requires_admitted_plan() -> None:
    with pytest.raises(HistoryLineageConflictError, match="exact admitted WorkPlan"):
        rebuild((ATTEMPT,), work=(), governance=())


def test_competing_outcomes_rejected() -> None:
    with pytest.raises(ValidationError, match="competing active CapabilityOutcome"):
        rebuild((ATTEMPT, OUTCOME, UNKNOWN))


def test_missing_selected_record_fails() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="missing observed lifecycle"):
        rebuild((ATTEMPT,), observed=(REQUEST, CONTEXT, PREDECESSOR, ADMITTED, *GOVERNANCE))


def test_duplicate_lifecycle_selection_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate lifecycle"):
        rebuild((ATTEMPT, ATTEMPT))


def test_duplicate_source_selection_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate continuation source"):
        rebuild((ATTEMPT, OUTCOME), sources=(OUTCOME, OUTCOME))


@pytest.mark.parametrize("role", ["lifecycle", "source"])
def test_unrelated_record_schema_rejected(role) -> None:
    with pytest.raises(ValidationError, match="unsupported selected"):
        rebuild((PLAN,) if role == "lifecycle" else (), sources=(PLAN,) if role == "source" else ())


def test_order_independence() -> None:
    expected = rebuild((ATTEMPT, OUTCOME, INPUT), sources=(OUTCOME,))
    for order in permutations((ATTEMPT, OUTCOME, INPUT)):
        assert rebuild(order, sources=(OUTCOME,)) == expected


def test_multiple_attempts_preserved_not_selected_for_retry() -> None:
    another = replace(_attempt(PREDECESSOR, "second", evaluation=EVALUATION), presented_authorizations=(GRANT,))
    view = rebuild((ATTEMPT, another, OUTCOME)).resolutions[0].lifecycle
    assert set(view.attempts) == {ATTEMPT, another}
    assert view.outcome_pending_attempts == (another,)


def test_reentry_ambiguity_preserved() -> None:
    another = _continuation(OUTCOME, "second")
    view = rebuild((ATTEMPT, OUTCOME, INPUT, another), sources=(OUTCOME,)).resolutions[0].lifecycle
    assert view.reentry_ambiguity_source_identities == (OUTCOME.identity,)
    assert set(view.unconsumed_continuation_inputs) == {INPUT, another}


def test_governance_constraint_source_requires_exact_selected_decision() -> None:
    component = GovernanceDecisionComponent(
        _ref("irr.component", "constraint"), GovernanceDecisionKind.CONSTRAIN,
        (REQUIREMENT.step_ref,), (GovernanceDirective(_ref("irr.directive", "bound"),
            "semantic_constraint", "exact work", "Remain bounded."),), "Constrain.",
    )
    decision = replace(DECISION, components=(component,))
    source = GovernanceContinuationMaterial(decision, component.component_ref)
    view = rebuild(sources=(source,), governance=(*GOVERNANCE[:3], decision)).resolutions[0].lifecycle
    assert view.reentry_pending_sources == (source,)
    with pytest.raises(HistoryLineageIncompleteError, match="selected GovernanceDecision"):
        rebuild(sources=(source,), governance=GOVERNANCE[:3], extra=(decision,))
