"""Readiness is derived from active history, not provider success or authorization."""
from __future__ import annotations

from dataclasses import replace

import pytest

from intent_resolution_runtime import (
    AdmittedDataDependency,
    BindingAttribution,
    CapabilityEffectRequirement,
    OutcomeCompletionAssessment,
    OutcomeCompletionState,
    OutcomeEffectAssessment,
    OutcomeEffectCertainty,
    OutcomeEvidenceRole,
    RecordIdentity,
    SerializationError,
    ValidationError,
    WorkBindingFrontier,
    build_capability_match_evaluation,
    build_plan_local_binding,
    derive_work_step_readiness,
    orchestrate_work_binding,
)
from tests.test_g7a8_plan_local_binding import admit, fixture, ref, rule_for
from tests.test_m2_2_work_binding_orchestrator import (
    _plan_with_external_symbols,
    _resolved,
    _symbol,
)


def setup(*, possible=True, resolved=False, third=False):
    plan, consumer, candidate = fixture()
    if third:
        last = replace(
            consumer, step_ref=ref("last"), inputs=(),
            depends_on=(consumer.step_ref,), description="Third step.",
        )
        plan = replace(plan, steps=(*plan.steps, last))
    original = candidate.outcome
    evaluation = original.attempt.capability_evaluation
    catalog = evaluation.catalog_snapshot
    if possible:
        descriptor = catalog.descriptors[0]
        catalog = replace(catalog, descriptors=(replace(
            descriptor, effects=tuple(
                replace(effect, requirement=CapabilityEffectRequirement.POSSIBLE)
                for effect in descriptor.effects
            ),
        ),))
    if possible or third:
        evaluation = build_capability_match_evaluation(
            replace(evaluation.requirement, work_plan=plan), catalog,
            evaluation_event_ref=ref("readiness-evaluation"),
        )
        original = replace(
            original, attempt=replace(original.attempt, capability_evaluation=evaluation),
        )
    if resolved:
        evidence = replace(
            original.evidence[0],
            roles=(OutcomeEvidenceRole.LIFECYCLE, OutcomeEvidenceRole.COMPLETION,
                   OutcomeEvidenceRole.EFFECT),
        )
        original = replace(
            original, evidence=(evidence,),
            completion=OutcomeCompletionAssessment(
                OutcomeCompletionState.SATISFIED, (evidence.evidence_ref,),
                "Independent completion established.",
            ),
            effect_assessments=tuple(OutcomeEffectAssessment(
                effect.requested_effect_ref, OutcomeEffectCertainty.CONFIRMED_OCCURRED,
                (evidence.evidence_ref,), "Effect confirmed.",
            ) for effect in original.effect_assessments),
        )
    candidate = replace(candidate, outcome=original)
    admitted = admit(candidate)
    rule = rule_for(plan, consumer, admitted)
    binding = build_plan_local_binding(
        plan, consumer.step_ref, "label", admitted, rule,
        attribution=BindingAttribution(ref("binder"), ref("binding")),
    )
    external = WorkBindingFrontier(
        plan.resolved_intent_identity, plan, False, external_binding_complete=True,
    )
    release = AdmittedDataDependency(
        plan.identity, original.identity, consumer.step_ref, (binding.identity,),
        RecordIdentity("sha256", "b" * 64), ref("dependency-resolver"),
        ref("dependency-admission"),
    )
    return external, consumer, original, binding, release


def derive(external, consumer, outcome, binding, release=()):
    return derive_work_step_readiness(
        external, consumer.step_ref, attempts=(outcome.attempt,), outcomes=(outcome,),
        local_bindings=(binding,), data_dependencies=release,
    )


def test_initial_root_ready_but_not_authorized():
    external, _, outcome, _, _ = setup()
    result = derive_work_step_readiness(external, outcome.attempt.step_ref)
    assert result.ready_for_attempt
    assert result.bound_inputs == ()
    assert not hasattr(result, "identity")
    assert not hasattr(result, "canonical_bytes")


def test_existing_attempt_blocks_new_attempt_even_with_no_outcome():
    external, _, outcome, _, _ = setup()
    result = derive_work_step_readiness(
        external, outcome.attempt.step_ref, attempts=(outcome.attempt,),
    )
    assert not result.ready_for_attempt
    assert "ATTEMPT_ALREADY_EXISTS" in result.blockers


def test_missing_dependency_and_local_input_block():
    external, consumer, _, _, _ = setup()
    result = derive_work_step_readiness(external, consumer.step_ref)
    assert not result.ready_for_attempt
    assert any(reason.startswith("DEPENDENCY_OUTCOME_MISSING:") for reason in result.blockers)
    assert any(reason.startswith("SYMBOLIC_INPUT_MISSING:") for reason in result.blockers)


def test_output_binding_does_not_resolve_unknown_dependency():
    external, consumer, outcome, binding, _ = setup()
    result = derive(external, consumer, outcome, binding)
    assert not result.ready_for_attempt
    assert any(reason.startswith("DEPENDENCY_UNRESOLVED:") for reason in result.blockers)
    assert result.bound_inputs[0].bound_value == binding.bound_value


def test_data_only_admission_replays_without_changing_outcome():
    external, consumer, outcome, binding, release = setup()
    replayed = AdmittedDataDependency.from_json_bytes(release.canonical_bytes())
    assert replayed == release
    before = outcome.canonical_bytes()
    result = derive(external, consumer, outcome, binding, (replayed,))
    assert result.ready_for_attempt
    assert result.bound_inputs[0].input_name == "label"
    assert result.bound_inputs[0].bound_value == binding.bound_value
    assert outcome.canonical_bytes() == before
    assert outcome.has_material_unknown


def test_confirmed_normal_completion_allows_ordinary_dependency():
    external, consumer, outcome, binding, _ = setup(possible=False, resolved=True)
    assert derive(external, consumer, outcome, binding).ready_for_attempt


def test_unavoidable_effect_not_eligible_for_data_only_release():
    external, consumer, outcome, binding, release = setup(possible=False)
    with pytest.raises(ValidationError, match="not eligible"):
        derive(external, consumer, outcome, binding, (release,))


def test_binding_without_active_outcome_is_orphaned():
    external, consumer, outcome, binding, _ = setup()
    with pytest.raises(ValidationError, match="orphaned or foreign local binding"):
        derive_work_step_readiness(
            external, consumer.step_ref, attempts=(outcome.attempt,), local_bindings=(binding,),
        )


@pytest.mark.parametrize("field", ["attempt", "outcome", "binding", "release"])
def test_competing_active_records_fail_closed(field):
    external, consumer, outcome, binding, release = setup()
    kwargs = dict(attempts=(outcome.attempt,), outcomes=(outcome,),
                  local_bindings=(binding,), data_dependencies=(release,))
    if field == "attempt":
        kwargs["attempts"] = (outcome.attempt, outcome.attempt)
    elif field == "outcome":
        kwargs["outcomes"] = (outcome, outcome)
    elif field == "binding":
        kwargs["local_bindings"] = (binding, binding)
    else:
        kwargs["data_dependencies"] = (
            release, replace(release, admission_event_ref=ref("second-release")),
        )
    with pytest.raises(ValidationError, match="competing"):
        derive_work_step_readiness(external, consumer.step_ref, **kwargs)


@pytest.mark.parametrize("field", ["plan", "outcome", "consumer", "binding", "assessment", "event"])
def test_foreign_or_reused_dependency_material_refused(field):
    external, consumer, outcome, binding, release = setup()
    if field == "plan":
        release = replace(release, work_plan_identity=RecordIdentity("sha256", "c" * 64))
    elif field == "outcome":
        release = replace(release, producer_outcome_identity=RecordIdentity("sha256", "c" * 64))
    elif field == "consumer":
        release = replace(release, consumer_step_ref=ref("foreign"))
    elif field == "binding":
        release = replace(release, binding_identities=(RecordIdentity("sha256", "c" * 64),))
    elif field == "assessment":
        release = replace(release, assessment_identity=binding.admitted_output.assessment_identity)
    else:
        release = replace(
            release, admission_event_ref=binding.admitted_output.admission_event_ref,
        )
    with pytest.raises(ValidationError):
        derive(external, consumer, outcome, binding, (release,))


def test_release_without_binding_fails_closed():
    external, consumer, outcome, _, release = setup()
    with pytest.raises(ValidationError, match="missing admitted binding"):
        derive_work_step_readiness(
            external, consumer.step_ref, attempts=(outcome.attempt,),
            outcomes=(outcome,), data_dependencies=(release,),
        )


def test_transitive_dependency_not_ignored():
    external, _, outcome, binding, release = setup(third=True)
    result = derive_work_step_readiness(
        external, ref("last"), attempts=(outcome.attempt,), outcomes=(outcome,),
        local_bindings=(binding,), data_dependencies=(release,),
    )
    assert not result.ready_for_attempt
    assert any(reason.startswith("DEPENDENCY_OUTCOME_MISSING:") for reason in result.blockers)
    # Without release the ancestor's unknown state is also visible.
    blocked = derive_work_step_readiness(
        external, ref("last"), attempts=(outcome.attempt,), outcomes=(outcome,),
        local_bindings=(binding,),
    )
    assert any(reason.startswith("DEPENDENCY_UNRESOLVED:") for reason in blocked.blockers)


def test_external_binding_incompleteness_is_not_waived():
    resolved = _resolved()
    plan = _plan_with_external_symbols(resolved, (_symbol(resolved, "external"),))
    external = orchestrate_work_binding(resolved, work_plans=(plan,))
    readiness = derive_work_step_readiness(external, plan.steps[0].step_ref)
    assert not readiness.ready_for_attempt
    assert "EXTERNAL_BINDING_INCOMPLETE" in readiness.blockers


def test_data_dependency_serialization_refuses_extra_fields():
    _, _, _, _, release = setup()
    material = release.to_primitive()
    material["ready"] = True
    with pytest.raises(SerializationError):
        AdmittedDataDependency.from_primitive(material)


def test_dependency_admission_is_closed_ir_type():
    with pytest.raises(TypeError, match="closed IR type"):
        type("ForgedDependency", (AdmittedDataDependency,), {})
