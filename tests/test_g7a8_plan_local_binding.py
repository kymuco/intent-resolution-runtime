"""Plan-local admission is separate from external binding and completion."""
from __future__ import annotations

from dataclasses import replace

import pytest

from intent_resolution_runtime import (
    AdmittedBindingRule,
    AdmittedPlanOutput,
    BindingAttribution,
    BindingInputRole,
    BindingRuleAdmissionAttribution,
    CandidatePlanOutput,
    CapabilityOutputContract,
    EvidenceRelation,
    OutcomeCompletionAssessment,
    OutcomeCompletionState,
    OutcomeEffectAssessment,
    OutcomeEffectCertainty,
    OutcomeEvidenceRole,
    OutcomeLifecycleState,
    PlanLocalBinding,
    RecordIdentity,
    SerializationError,
    StableRef,
    SymbolicReference,
    ValidationError,
    WorkBindingFrontier,
    WorkContinuationMode,
    WorkOutput,
    WorkStep,
    WorkSymbolicInput,
    admit_plan_output,
    bind_admitted_plan_output,
    build_capability_match_evaluation,
    build_plan_local_binding,
    build_plan_local_binding_rule,
)
from tests.test_capability_outcome_ir import _effectful_attempt, _success_outcome


def ref(name: str) -> StableRef:
    return StableRef("test.plan_local", name)


def fixture(*, foreign_scope: bool = False, two_outputs: bool = False):
    previous = _effectful_attempt()
    requirement = previous.capability_evaluation.requirement
    base = requirement.work_plan
    original = previous.work_step
    symbol = SymbolicReference(
        base.resolved_intent_identity, ref("output"), "text.raw",
        original.scope, "Exact producer output.",
    )
    extra = replace(symbol, slot_ref=ref("other"), semantic_type="text.other")
    producer = replace(
        original,
        outputs=(WorkOutput("echo", symbol),) + (
            (WorkOutput("other", extra),) if two_outputs else ()
        ),
    )
    consumer = WorkStep(
        resolved_intent_identity=base.resolved_intent_identity,
        work_plan_ref=base.plan_ref,
        step_ref=ref("consumer"),
        operation="text.normalize",
        scope="foreign:scope" if foreign_scope else producer.scope,
        inputs=(WorkSymbolicInput("label", symbol),),
        outputs=(), depends_on=(producer.step_ref,),
        continuation=WorkContinuationMode.NONE,
        completion_contract="Normalize the exact input.",
        description="Consume exact plan-local data.",
    )
    plan = replace(base, steps=(consumer, producer))
    req = replace(requirement, work_plan=plan)
    catalog = previous.capability_evaluation.catalog_snapshot
    desc = catalog.descriptors[0]
    outputs = tuple(
        CapabilityOutputContract(
            ref("contract-" + output.name),
            output.reference.semantic_type,
            (desc.scope_requirements[0].requirement_ref,),
            "Exact synthetic output contract.",
        )
        for output in producer.outputs
    )
    catalog = replace(catalog, descriptors=(replace(desc, output_contracts=outputs),))
    evaluation = build_capability_match_evaluation(
        req, catalog, evaluation_event_ref=ref("match-evaluation"),
    )
    assert len(evaluation.compatible_matches) == 1
    attempt = replace(previous, capability_evaluation=evaluation)
    initial = _success_outcome()
    evidence = replace(
        initial.evidence[0],
        roles=(OutcomeEvidenceRole.LIFECYCLE, OutcomeEvidenceRole.UNCERTAINTY),
        scope=producer.scope,
        statement="Synthetic observed output: abc.",
    )
    outcome = replace(
        initial, attempt=attempt, evidence=(evidence,),
        lifecycle=replace(initial.lifecycle, evidence_refs=(evidence.evidence_ref,)),
        completion=OutcomeCompletionAssessment(
            OutcomeCompletionState.UNKNOWN,
            (evidence.evidence_ref,), "Completion unverified.",
        ),
        effect_assessments=tuple(
            OutcomeEffectAssessment(
                item.effect_ref, OutcomeEffectCertainty.UNKNOWN,
                (evidence.evidence_ref,), "Effect unverified.",
            ) for item in req.requested_effects
        ),
    )
    candidate = CandidatePlanOutput(
        outcome, "echo", evidence.evidence_ref, "abc",
        ref("proposer"), ref("proposal"),
    )
    return plan, consumer, candidate


def admit(candidate):
    return admit_plan_output(
        candidate, resolver_ref=ref("resolver"), admission_event_ref=ref("admission"),
        admitter=lambda item, resolver, event: AdmittedPlanOutput(
            item, resolver, event, RecordIdentity("sha256", "a" * 64),
        ),
    )


def rule_for(plan, consumer, admission):
    rule = build_plan_local_binding_rule(plan, consumer.step_ref, "label", admission)
    return AdmittedBindingRule(
        BindingRuleAdmissionAttribution(ref("rule-resolver"), ref("rule-admission")),
        rule,
    )


def bind(plan, consumer, admission, rule):
    return bind_admitted_plan_output(
        plan, consumer.step_ref, "label", admission, rule,
        attribution=BindingAttribution(ref("binder"), ref("binding")),
    )


def test_exact_admission_round_trip_and_binding():
    plan, consumer, candidate = fixture()
    assert CandidatePlanOutput.from_json_bytes(candidate.canonical_bytes()) == candidate
    admitted = admit(candidate)
    assert admitted is not None
    assert AdmittedPlanOutput.from_json_bytes(admitted.canonical_bytes()) == admitted
    rule = rule_for(plan, consumer, admitted)
    value = bind(plan, consumer, admitted, rule)
    assert value == bind(plan, consumer, admitted, rule)
    assert value.value == "abc"
    assert value.rule.symbolic_reference == consumer.inputs[0].reference
    assert value.binding_inputs[0].role is BindingInputRole.PLAN_LOCAL_OUTPUT
    assert value.binding_inputs[0].source_identity == admitted.identity
    assert candidate.outcome.identity in value.binding_inputs[0].evidence_refs
    assert admitted.assessment_identity in value.binding_inputs[0].evidence_refs
    assert candidate.outcome.completion.state is OutcomeCompletionState.UNKNOWN
    assert candidate.outcome.has_material_unknown


def test_denied_admission_does_not_create_value():
    _, _, candidate = fixture()
    assert admit_plan_output(
        candidate, resolver_ref=ref("resolver"), admission_event_ref=ref("admission"),
        admitter=lambda *_: None,
    ) is None


def test_admitter_cannot_replace_proposed_value():
    _, _, candidate = fixture()
    with pytest.raises(ValidationError, match="changed exact candidate"):
        admit_plan_output(
            candidate, resolver_ref=ref("resolver"), admission_event_ref=ref("admission"),
            admitter=lambda item, resolver, event: AdmittedPlanOutput(
                replace(item, value="invented"), resolver, event,
                RecordIdentity("sha256", "a" * 64),
            ),
        )


def test_candidate_is_not_admitted_material():
    plan, consumer, candidate = fixture()
    with pytest.raises(ValidationError, match="admitted output"):
        build_plan_local_binding_rule(plan, consumer.step_ref, "label", candidate)


@pytest.mark.parametrize("field", ["output", "evidence", "scope", "relation", "interrupted"])
def test_candidate_rejects_foreign_or_interrupted_evidence(field):
    _, _, candidate = fixture()
    if field == "output":
        kwargs = {"output_name": "foreign"}
    elif field == "evidence":
        kwargs = {"evidence_ref": ref("foreign")}
    elif field == "scope":
        kwargs = {"outcome": replace(
            candidate.outcome, evidence=(replace(candidate.evidence, scope="foreign"),),
        )}
    elif field == "relation":
        kwargs = {"outcome": replace(
            candidate.outcome, evidence=(replace(candidate.evidence, relation=EvidenceRelation.WEAKENS),),
        )}
    else:
        kwargs = {"outcome": replace(
            candidate.outcome,
            lifecycle=replace(candidate.outcome.lifecycle, state=OutcomeLifecycleState.INTERRUPTED),
        )}
    with pytest.raises(ValidationError):
        replace(candidate, **kwargs)


def test_other_output_is_not_consumer_slot():
    plan, consumer, candidate = fixture(two_outputs=True)
    admitted = admit(replace(candidate, output_name="other"))
    with pytest.raises(ValidationError, match="symbolic slot differs"):
        build_plan_local_binding_rule(plan, consumer.step_ref, "label", admitted)


def test_foreign_plan_refused():
    plan, consumer, candidate = fixture()
    admitted = admit(candidate)
    with pytest.raises(ValidationError, match="foreign producer WorkPlan"):
        build_plan_local_binding_rule(
            replace(plan, description="Changed exact plan."),
            consumer.step_ref, "label", admitted,
        )


def test_cross_scope_refused():
    plan, consumer, candidate = fixture(foreign_scope=True)
    with pytest.raises(ValidationError, match="cross-scope"):
        build_plan_local_binding_rule(plan, consumer.step_ref, "label", admit(candidate))


def test_unadmitted_or_changed_rule_refused():
    plan, consumer, candidate = fixture()
    admitted = admit(candidate)
    rule = rule_for(plan, consumer, admitted)
    with pytest.raises(ValidationError, match="admitted BindingRule"):
        bind(plan, consumer, admitted, rule.rule)
    changed = replace(rule, rule=replace(rule.rule, description="Changed rule."))
    with pytest.raises(ValidationError, match="exact local output rule"):
        bind(plan, consumer, admitted, changed)


def test_external_frontier_invariant_not_weakened():
    plan, consumer, candidate = fixture()
    admitted = admit(candidate)
    value = bind(plan, consumer, admitted, rule_for(plan, consumer, admitted))
    with pytest.raises(ValidationError, match="exact external WorkPlan symbol"):
        WorkBindingFrontier(
            plan.resolved_intent_identity, plan, False,
            bound_values=(value,), external_binding_complete=True,
        )


def test_serialized_extra_fields_refused():
    _, _, candidate = fixture()
    obj = admit(candidate).to_primitive()
    obj["ready"] = True
    with pytest.raises(SerializationError):
        AdmittedPlanOutput.from_primitive(obj)


def test_same_proposal_and_admission_occurrence_refused_before_callback():
    _, _, candidate = fixture()

    def never(*_):
        pytest.fail("must refuse before external admission call")

    with pytest.raises(ValidationError, match="distinct occurrence"):
        admit_plan_output(
            candidate, resolver_ref=ref("resolver"),
            admission_event_ref=candidate.proposal_event_ref, admitter=never,
        )


def test_plan_local_binding_bundle_preserves_both_admissions():
    plan, consumer, candidate = fixture()
    admitted = admit(candidate)
    rule = rule_for(plan, consumer, admitted)
    bundle = build_plan_local_binding(
        plan, consumer.step_ref, "label", admitted, rule,
        attribution=BindingAttribution(ref("binder"), ref("binding")),
    )
    assert PlanLocalBinding.from_json_bytes(bundle.canonical_bytes()) == bundle
    assert bundle.bound_value == bind(plan, consumer, admitted, rule)
    assert bundle.admitted_rule == rule
    with pytest.raises(ValidationError, match="exact symbolic consumer input"):
        replace(bundle, input_name="foreign")
    with pytest.raises(ValidationError, match="exact local output rule"):
        replace(bundle, admitted_output=admit(replace(candidate, value="changed")))


def test_distinct_assessment_required():
    _, _, candidate = fixture()
    with pytest.raises(ValidationError, match="distinct external assessment"):
        AdmittedPlanOutput(
            candidate, ref("resolver"), ref("admission"),
            candidate.evidence.source_identity,
        )


@pytest.mark.parametrize("record", [CandidatePlanOutput, AdmittedPlanOutput, PlanLocalBinding])
def test_new_canonical_types_are_closed(record):
    with pytest.raises(TypeError, match="closed IR type"):
        type("Forged" + record.__name__, (record,), {})
