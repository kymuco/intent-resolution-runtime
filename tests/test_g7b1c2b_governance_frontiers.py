from __future__ import annotations

from dataclasses import replace
from itertools import permutations

import pytest

from intent_resolution_runtime import (
    AdmittedWorkPlan,
    Authorization,
    CapabilityCatalogAttribution,
    CapabilityCatalogSnapshot,
    CapabilityDescriptor,
    CapabilityMatch,
    CapabilityMatchAttribution,
    CapabilityMatchEvaluation,
    CapabilityMatchEvaluationAttribution,
    CapabilityRequestedScope,
    CapabilityRequirement,
    CapabilityScopeMatch,
    CapabilityScopeRequirement,
    ContextEnvelope,
    GovernanceDecision,
    GovernanceDecisionAttribution,
    GovernanceDecisionComponent,
    GovernanceDecisionKind,
    GovernanceDirective,
    HistoryEvidenceBatch,
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    HistoryRecord,
    IntentExpression,
    IntentRequest,
    NoOperationalWork,
    OriginAttribution,
    OriginKind,
    ProposedWorkStep,
    RecordIdentity,
    ResolutionAttribution,
    ResolvedIntent,
    SourceAttribution,
    StableRef,
    ValidationError,
    WorkContinuationMode,
    WorkDispositionAdmissionAttribution,
    WorkPlan,
    WorkProposal,
    WorkProposalAttribution,
    WorkStep,
    assemble_history_evidence,
    reconstruct_governance_history,
)
from intent_resolution_runtime.capability_governance import orchestrate_capability_governance


def ref(label: str) -> StableRef:
    return StableRef("test", label)


REQUEST = IntentRequest(
    OriginAttribution(OriginKind.HUMAN, ref("human"), ref("request")),
    ref("principal"), IntentExpression("Inspect workspace."),
)
CONTEXT = ContextEnvelope(
    REQUEST.identity, SourceAttribution(ref("host"), ref("context")), (),
)
RESOLVED = ResolvedIntent(
    REQUEST.identity, CONTEXT.identity,
    ResolutionAttribution(ref("resolver"), ref("resolved")), "Inspect workspace.",
)
PLAN_REF = ref("plan")
STEP = WorkStep(
    RESOLVED.identity, PLAN_REF, ref("inspect"), "workspace.inspect",
    "workspace:inspect", (), (), (), WorkContinuationMode.NONE,
    "Return inspection result.", "Inspect workspace.",
)
PLAN = WorkPlan(RESOLVED.identity, PLAN_REF, (STEP,), "Inspection complete.", "Inspect.")
ADMITTED = AdmittedWorkPlan(
    RESOLVED.identity, WorkDispositionAdmissionAttribution(ref("resolver"), ref("admit")),
    PLAN,
)
NO_WORK = NoOperationalWork(
    RESOLVED.identity, WorkDispositionAdmissionAttribution(ref("resolver"), ref("no-work")),
    "No work needed.",
)
SCOPE = CapabilityRequestedScope(ref("scope"), "filesystem.path_scope", STEP.scope, "Exact scope.")
REQUIREMENT = CapabilityRequirement(PLAN, STEP.step_ref, SCOPE.scope_ref, (SCOPE,), (), (), "Inspect.")
DESCRIPTOR_SCOPE = CapabilityScopeRequirement(ref("descriptor-scope"), "filesystem.path_scope", "Remain bounded.")
DESCRIPTOR = CapabilityDescriptor(
    capability_ref=ref("capability"), operation=STEP.operation, input_contracts=(),
    output_contracts=(), scope_requirements=(DESCRIPTOR_SCOPE,), effects=(),
    execution_boundaries=(), completion_contract=STEP.completion_contract,
    description="Inspect workspace.",
)
SNAPSHOT = CapabilityCatalogSnapshot(
    catalog_ref=ref("catalog"), attribution=CapabilityCatalogAttribution(ref("host"), ref("snapshot")),
    scope_statement="Bounded catalog.", descriptors=(DESCRIPTOR,), description="Historical catalog.",
)
MATCH = CapabilityMatch(
    attribution=CapabilityMatchAttribution(ref("matcher"), ref("match")),
    requirement=REQUIREMENT, catalog_snapshot=SNAPSHOT,
    capability_ref=DESCRIPTOR.capability_ref, capability_contract_identity=DESCRIPTOR.identity,
    scope_matches=(CapabilityScopeMatch(SCOPE.scope_ref, DESCRIPTOR_SCOPE.requirement_ref),),
    input_matches=(), output_matches=(), effect_matches=(), description="Exact match.",
)
EVALUATION = CapabilityMatchEvaluation(
    CapabilityMatchEvaluationAttribution(ref("evaluator"), ref("evaluation")),
    REQUIREMENT, SNAPSHOT, (MATCH,), (), "Unique evaluation.",
)
PROPOSAL = WorkProposal(
    WorkProposalAttribution(ref("proposer"), ref("proposal")), PLAN,
    (ProposedWorkStep(STEP.step_ref, EVALUATION),), (), "Inspect.",
)


def decision(kind: GovernanceDecisionKind, label: str) -> GovernanceDecision:
    directives = ()
    if kind in (GovernanceDecisionKind.CONSTRAIN, GovernanceDecisionKind.REQUIRE_REVIEW):
        directives = (GovernanceDirective(ref("directive-" + label), "semantic_constraint",
                                          "workspace:inspect", "Remain bounded."),)
    component = GovernanceDecisionComponent(
        ref("component-" + label), kind, (STEP.step_ref,), directives, "Decision.",
    )
    return GovernanceDecision(
        GovernanceDecisionAttribution(ref("governance"), ref("decision-" + label),
                                      ref("authority-context"), RecordIdentity("sha256", "5" * 64)),
        PROPOSAL, (component,), "Historical decision.",
    )


ALLOW = decision(GovernanceDecisionKind.AUTHORIZE, "allow")
GRANT = Authorization(ALLOW, ALLOW.components[0].component_ref)
PREFIX = (REQUIREMENT, EVALUATION, PROPOSAL)
FULL = (*PREFIX, ALLOW, GRANT)


def rebuild(selected=(), *, work=(ADMITTED,), resolved=(RESOLVED,), extra=(), observed=None):
    values = (REQUEST, CONTEXT, *resolved, *work, *selected, *extra)
    if observed is not None:
        values = observed
    unique = {value.identity: value for value in values}
    evidence = assemble_history_evidence((HistoryEvidenceBatch(ref("store"), tuple(
        HistoryRecord.from_canonical_bytes(value.canonical_bytes()) for value in unique.values()
    )),))
    return reconstruct_governance_history(
        evidence,
        request_identity=REQUEST.identity,
        initial_context_identity=CONTEXT.identity,
        resolution_admitted_identities=tuple(value.identity for value in resolved),
        selected_work_identities=tuple(value.identity for value in work),
        selected_governance_identities=tuple(value.identity for value in selected),
    )


def test_no_resolved_output_has_no_governance() -> None:
    result = rebuild(resolved=(), work=(), extra=FULL)
    assert result.resolutions == ()


@pytest.mark.parametrize("work", [(), (NO_WORK,)])
def test_no_admitted_plan_has_no_governance_frontier(work) -> None:
    assert rebuild(work=work, extra=FULL).resolutions[0].governance is None


def test_unselected_records_do_not_establish_capability_or_authority() -> None:
    frontier = rebuild(extra=FULL).resolutions[0].governance
    assert frontier == orchestrate_capability_governance(PLAN)
    assert frontier.authorizations == ()
    assert frontier.capability_disposition_required_step_refs == (STEP.step_ref,)


def test_requirement_pending() -> None:
    frontier = rebuild((REQUIREMENT,)).resolutions[0].governance
    assert frontier.pending_capability_requirements == (REQUIREMENT,)
    assert frontier.capability_matches == ()


def test_unique_evaluation_is_not_authority() -> None:
    frontier = rebuild(PREFIX[:2]).resolutions[0].governance
    assert frontier.capability_matches == (MATCH,)
    assert frontier.proposal_disposition_required_step_refs == (STEP.step_ref,)
    assert frontier.authorizations == ()


def test_no_match_is_preserved() -> None:
    empty = replace(SNAPSHOT, descriptors=())
    evaluation = replace(EVALUATION, catalog_snapshot=empty, compatible_matches=())
    frontier = rebuild((REQUIREMENT, evaluation)).resolutions[0].governance
    assert frontier.capability_matches == ()
    assert len(frontier.capability_issues) == 1


def test_proposal_pending() -> None:
    frontier = rebuild(PREFIX).resolutions[0].governance
    assert frontier.governance_pending_proposals == (PROPOSAL,)
    assert frontier.authorizations == ()


def test_authorize_decision_is_not_materialized_authorization() -> None:
    frontier = rebuild((*PREFIX, ALLOW), extra=(GRANT,)).resolutions[0].governance
    assert frontier.authorization_materialization_frontier == (GRANT,)
    assert frontier.authorizations == ()
    assert frontier.materialized_authorized_step_refs == ()


def test_exact_historical_authorization_is_preserved() -> None:
    result = rebuild(FULL)
    frontier = result.resolutions[0].governance
    assert frontier.authorizations == (GRANT,)
    assert frontier.materialized_authorized_step_refs == (STEP.step_ref,)
    assert frontier.authorization_materialization_frontier == ()
    assert result.resolutions[0].work == result.work_history.work[0]
    assert not hasattr(result, "execution_authorized")


@pytest.mark.parametrize("kind,attribute", [
    (GovernanceDecisionKind.DENY, "denied_step_refs"),
    (GovernanceDecisionKind.CONSTRAIN, "constrained_step_refs"),
    (GovernanceDecisionKind.REQUIRE_REVIEW, "review_required_step_refs"),
])
def test_non_authorize_decisions_preserved(kind, attribute) -> None:
    frontier = rebuild((*PREFIX, decision(kind, kind.value))).resolutions[0].governance
    assert getattr(frontier, attribute) == (STEP.step_ref,)
    assert frontier.authorizations == frontier.authorization_materialization_frontier == ()


@pytest.mark.parametrize("selected", [
    (EVALUATION,),
    (REQUIREMENT, PROPOSAL),
    (REQUIREMENT, EVALUATION, ALLOW),
    (*PREFIX, GRANT),
])
def test_nested_prerequisites_are_not_promoted(selected) -> None:
    with pytest.raises(ValidationError, match="orphaned"):
        rebuild(selected, extra=tuple(value for value in FULL if value not in selected))


@pytest.mark.parametrize("work", [(), (NO_WORK,)])
def test_selected_governance_without_admitted_plan_rejected(work) -> None:
    with pytest.raises(HistoryLineageConflictError, match="exact admitted WorkPlan"):
        rebuild((REQUIREMENT,), work=work)


def test_different_plan_same_resolution_is_rejected() -> None:
    alternative = replace(PLAN, description="Different exact plan.")
    requirement = replace(REQUIREMENT, work_plan=alternative)
    with pytest.raises(HistoryLineageConflictError, match="exact admitted WorkPlan"):
        rebuild((requirement,))


def test_missing_selected_record_rejected() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="missing observed governance"):
        rebuild((REQUIREMENT,), observed=(REQUEST, CONTEXT, RESOLVED, ADMITTED))


def test_competing_requirements_rejected() -> None:
    other = replace(REQUIREMENT, description="Competing requirement.")
    with pytest.raises(ValidationError, match="competing"):
        rebuild((REQUIREMENT, other))


def test_competing_decisions_rejected() -> None:
    with pytest.raises(ValidationError, match="competing"):
        rebuild((*PREFIX, ALLOW, decision(GovernanceDecisionKind.DENY, "deny")))


def test_duplicate_selection_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate governance"):
        rebuild((REQUIREMENT, REQUIREMENT))


def test_unrelated_schema_not_accepted() -> None:
    with pytest.raises(ValidationError, match="unsupported selected governance"):
        rebuild((SNAPSHOT,))


def test_order_independent_and_existing_frontier_equal() -> None:
    expected = rebuild(FULL)
    assert expected.resolutions[0].governance == orchestrate_capability_governance(
        PLAN, capability_requirements=(REQUIREMENT,), capability_evaluations=(EVALUATION,),
        work_proposals=(PROPOSAL,), governance_decisions=(ALLOW,), authorizations=(GRANT,),
    )
    for order in permutations(FULL):
        assert rebuild(order) == expected
