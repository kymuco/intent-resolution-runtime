from __future__ import annotations

from dataclasses import replace
from itertools import permutations

import pytest

from intent_resolution_runtime import (
    AdmittedBindingRule,
    AdmittedDataDependency,
    AdmittedPlanOutput,
    AdmittedWorkPlan,
    BindingAttribution,
    BindingRuleAdmissionAttribution,
    CandidatePlanOutput,
    CapabilityEffectRequirement,
    CapabilityOutputContract,
    HistoryEvidenceBatch,
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    HistoryRecord,
    OutcomeLifecycleState,
    RecordIdentity,
    StableRef,
    SymbolicReference,
    ValidationError,
    WorkContinuationMode,
    WorkDispositionAdmissionAttribution,
    WorkOutput,
    WorkStep,
    WorkSymbolicInput,
    assemble_history_evidence,
    build_capability_match_evaluation,
    build_plan_local_binding,
    build_plan_local_binding_rule,
    reconstruct_dataflow_history,
)
from tests.test_g7b1c3a_lifecycle_frontiers import (
    REQUEST, CONTEXT, PREDECESSOR, _evaluation, _attempt, _outcome,
)


def ref(label: str) -> StableRef:
    return StableRef("test.dataflow", label)


def fixture(*, possible: bool = True):
    original = _evaluation(PREDECESSOR)
    original_plan = original.requirement.work_plan
    producer = original_plan.steps[0]
    symbol = SymbolicReference(PREDECESSOR.identity, ref("slot"), "text.raw",
                               producer.scope, "Exact produced data.")
    producer = replace(producer, outputs=(WorkOutput("echo", symbol),))
    consumer = WorkStep(
        PREDECESSOR.identity, original_plan.plan_ref, ref("consumer"), "text.normalize",
        producer.scope, (WorkSymbolicInput("text", symbol),), (), (producer.step_ref,),
        WorkContinuationMode.NONE, "Normalize data.", "Consume exact data.",
    )
    plan = replace(original_plan, steps=(producer, consumer))
    descriptor = original.catalog_snapshot.descriptors[0]
    descriptor = replace(
        descriptor,
        output_contracts=(CapabilityOutputContract(
            ref("output"), symbol.semantic_type,
            (descriptor.scope_requirements[0].requirement_ref,), "Exact data contract.",
        ),),
        effects=tuple(replace(effect, requirement=CapabilityEffectRequirement.POSSIBLE)
                      for effect in descriptor.effects) if possible else descriptor.effects,
    )
    catalog = replace(original.catalog_snapshot, descriptors=(descriptor,))
    evaluation = build_capability_match_evaluation(
        replace(original.requirement, work_plan=plan), catalog,
        evaluation_event_ref=ref("evaluation"),
    )
    attempt = _attempt(PREDECESSOR, "dataflow", evaluation=evaluation)
    interrupted = _outcome(attempt, "dataflow", unknown=True)
    evidence = replace(interrupted.evidence[0], scope=producer.scope, statement="Observed abc.")
    outcome = replace(interrupted, evidence=(evidence,),
                      lifecycle=replace(interrupted.lifecycle, state=OutcomeLifecycleState.NORMAL_PROTOCOL_COMPLETED,
                                        description="Normal protocol completed; effect unknown."))
    candidate = CandidatePlanOutput(outcome, "echo", evidence.evidence_ref, "abc",
                                    ref("proposer"), ref("proposal"))
    admitted = AdmittedPlanOutput(candidate, ref("resolver"), ref("output-admission"),
                                  RecordIdentity("sha256", "a" * 64))
    rule = AdmittedBindingRule(
        BindingRuleAdmissionAttribution(ref("rule-resolver"), ref("rule-admission")),
        build_plan_local_binding_rule(plan, consumer.step_ref, "text", admitted),
    )
    binding = build_plan_local_binding(
        plan, consumer.step_ref, "text", admitted, rule,
        attribution=BindingAttribution(ref("binder"), ref("binding")),
    )
    dependency = AdmittedDataDependency(
        plan.identity, outcome.identity, consumer.step_ref, (binding.identity,),
        RecordIdentity("sha256", "b" * 64), ref("dependency-resolver"), ref("dependency-admission"),
    )
    work = AdmittedWorkPlan(
        PREDECESSOR.identity, WorkDispositionAdmissionAttribution(ref("work"), ref("work-admission")), plan,
    )
    return work, evaluation, attempt, outcome, candidate, admitted, binding, dependency


WORK, EVAL, ATTEMPT, OUTCOME, CANDIDATE, OUTPUT, BINDING, DEPENDENCY = fixture()
FULL = (CANDIDATE, OUTPUT, BINDING, DEPENDENCY)


def rebuild(selected=(), *, fixture_values=None, lifecycle=None, work=None, extra=(), observed=None):
    w, ev, attempt, outcome, *_ = fixture_values or (WORK, EVAL, ATTEMPT, OUTCOME, *FULL)
    if lifecycle is None:
        lifecycle = (attempt, outcome)
    if work is None:
        work = (w,)
    governance = (ev.requirement, ev) if work else ()
    values = (REQUEST, CONTEXT, PREDECESSOR, *work, *governance, *lifecycle, *selected, *extra)
    if observed is not None:
        values = observed
    unique = {value.identity: value for value in values}
    assembly = assemble_history_evidence((HistoryEvidenceBatch(ref("store"), tuple(
        HistoryRecord.from_canonical_bytes(value.canonical_bytes()) for value in unique.values()
    )),))
    return reconstruct_dataflow_history(
        assembly, request_identity=REQUEST.identity, initial_context_identity=CONTEXT.identity,
        resolution_admitted_identities=(PREDECESSOR.identity,),
        selected_work_identities=tuple(value.identity for value in work),
        selected_governance_identities=tuple(value.identity for value in governance),
        selected_lifecycle_identities=tuple(value.identity for value in lifecycle),
        selected_dataflow_identities=tuple(value.identity for value in selected),
    )


def test_unselected_dataflow_not_promoted() -> None:
    view = rebuild(extra=FULL).resolutions[0]
    assert view.candidates == view.admitted_outputs == view.local_bindings == view.data_dependencies == ()


def test_candidate_is_not_admission() -> None:
    view = rebuild((CANDIDATE,)).resolutions[0]
    assert view.candidates == (CANDIDATE,)
    assert view.admitted_outputs == view.local_bindings == ()


def test_admitted_output_without_consumer_binding_preserved() -> None:
    view = rebuild(FULL[:2]).resolutions[0]
    assert view.admitted_outputs == (OUTPUT,)
    assert view.local_bindings == view.data_dependencies == ()


def test_binding_does_not_imply_data_dependency_admission() -> None:
    view = rebuild(FULL[:3]).resolutions[0]
    assert view.local_bindings == (BINDING,)
    assert view.data_dependencies == ()
    assert view.lifecycle.governance.work.binding.bound_values == ()


def test_independent_data_release_does_not_rewrite_unknown_outcome() -> None:
    view = rebuild(FULL).resolutions[0]
    assert view.data_dependencies == (DEPENDENCY,)
    assert view.lifecycle.lifecycle.material_unknown_outcomes == (OUTCOME,)
    assert view.lifecycle.lifecycle.outcomes == (OUTCOME,)
    assert not hasattr(view, "ready_for_attempt")


@pytest.mark.parametrize("selected,match", [
    ((OUTPUT,), "selected candidate"),
    ((CANDIDATE, BINDING), "selected output admission"),
    ((CANDIDATE, OUTPUT, DEPENDENCY), "selected local binding"),
])
def test_missing_prerequisite_not_inferred(selected, match) -> None:
    with pytest.raises(HistoryLineageIncompleteError, match=match):
        rebuild(selected, extra=FULL)


def test_output_requires_selected_outcome_even_if_observed() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="selected Outcome"):
        rebuild((CANDIDATE,), lifecycle=(ATTEMPT,), extra=(OUTCOME,))


def test_missing_selected_record_rejected() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="missing observed dataflow"):
        rebuild((CANDIDATE,), observed=(REQUEST, CONTEXT, PREDECESSOR, WORK,
                                        EVAL.requirement, EVAL, ATTEMPT, OUTCOME))


def test_no_plan_rejected() -> None:
    with pytest.raises(HistoryLineageConflictError, match="exact admitted WorkPlan"):
        rebuild((CANDIDATE,), work=(), lifecycle=())


def test_foreign_dependency_plan_rejected() -> None:
    bad = replace(DEPENDENCY, work_plan_identity=RecordIdentity("sha256", "c" * 64))
    with pytest.raises(HistoryLineageConflictError, match="exact admitted WorkPlan"):
        rebuild((*FULL[:3], bad))


def test_foreign_dependency_outcome_rejected() -> None:
    bad = replace(DEPENDENCY, producer_outcome_identity=RecordIdentity("sha256", "c" * 64))
    with pytest.raises(HistoryLineageIncompleteError, match="producer Outcome"):
        rebuild((*FULL[:3], bad))


def test_wrong_consumer_rejected_by_existing_validator() -> None:
    bad = replace(DEPENDENCY, consumer_step_ref=ATTEMPT.step_ref)
    with pytest.raises(ValidationError, match="consumed producer slots"):
        rebuild((*FULL[:3], bad))


def test_unavoidable_effect_cannot_be_released_by_data() -> None:
    values = fixture(possible=False)
    with pytest.raises(ValidationError, match="not eligible for release"):
        rebuild(values[4:], fixture_values=values)


def test_assessment_must_be_independent() -> None:
    bad = replace(DEPENDENCY, assessment_identity=OUTPUT.assessment_identity)
    with pytest.raises(ValidationError, match="separate material"):
        rebuild((*FULL[:3], bad))


def test_reused_admission_occurrence_rejected() -> None:
    bad = replace(DEPENDENCY, admission_event_ref=OUTPUT.admission_event_ref)
    with pytest.raises(ValidationError, match="reused data dependency event"):
        rebuild((*FULL[:3], bad))


def test_competing_historical_outputs_are_not_selected_for_readiness() -> None:
    other_candidate = replace(CANDIDATE, value="xyz", proposal_event_ref=ref("proposal-other"))
    other_output = replace(OUTPUT, candidate=other_candidate, admission_event_ref=ref("admission-other"))
    view = rebuild((*FULL, other_candidate, other_output)).resolutions[0]
    assert set(view.admitted_outputs) == {OUTPUT, other_output}
    assert view.data_dependencies == (DEPENDENCY,)


def test_duplicate_selection_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate dataflow"):
        rebuild((CANDIDATE, CANDIDATE))


def test_bare_bound_value_not_a_local_binding_bundle() -> None:
    with pytest.raises(ValidationError, match="unsupported selected dataflow"):
        rebuild((BINDING.bound_value,))


def test_order_independent() -> None:
    expected = rebuild(FULL)
    for order in permutations(FULL):
        assert rebuild(order) == expected
