from __future__ import annotations

from dataclasses import replace
from itertools import permutations

import pytest

from intent_resolution_runtime import (
    AdmittedBindingRule,
    BindingAttribution,
    BindingRuleAdmissionAttribution,
    HistoryEvidenceBatch,
    HistoryLineageConflictError,
    HistoryRecord,
    RecordIdentity,
    ValidationError,
    assemble_history_evidence,
    build_plan_local_binding,
    build_plan_local_binding_rule,
    derive_work_step_readiness,
    reconstruct_readiness_history,
)
from tests.test_g7b1c3a_lifecycle_frontiers import (
    REQUEST, CONTEXT, PREDECESSOR, _attempt, _continuation, _lineage,
)
from tests.test_g7b1c3b_history_dataflow import (
    WORK, EVAL, ATTEMPT, OUTCOME, CANDIDATE, OUTPUT, BINDING, DEPENDENCY, FULL, ref,
)


def rebuild(selected=(), *, lifecycle=(ATTEMPT, OUTCOME), work=(WORK,),
            resolutions=(PREDECESSOR,), sources=(), extra=()):
    governance = (EVAL.requirement, EVAL) if work else ()
    values = (REQUEST, CONTEXT, *resolutions, *work, *governance, *lifecycle,
              *sources, *selected, *extra)
    unique = {value.identity: value for value in values}
    assembly = assemble_history_evidence((HistoryEvidenceBatch(ref("store"), tuple(
        HistoryRecord.from_canonical_bytes(value.canonical_bytes()) for value in unique.values()
    )),))
    return reconstruct_readiness_history(
        assembly, request_identity=REQUEST.identity, initial_context_identity=CONTEXT.identity,
        resolution_admitted_identities=tuple(value.identity for value in resolutions),
        selected_work_identities=tuple(value.identity for value in work),
        selected_governance_identities=tuple(value.identity for value in governance),
        selected_lifecycle_identities=tuple(value.identity for value in lifecycle),
        continuation_source_identities=tuple(value.identity for value in sources),
        selected_dataflow_identities=tuple(value.identity for value in selected),
    )


def steps(result):
    return {step.step_ref: step for step in result.resolutions[0].steps}


def producer(result):
    return steps(result)[ATTEMPT.step_ref]


def consumer(result):
    return steps(result)[DEPENDENCY.consumer_step_ref]


def test_no_resolution_has_no_step_projections() -> None:
    assert rebuild(work=(), resolutions=(), lifecycle=()).resolutions == ()


def test_no_admitted_work_has_no_step_projections() -> None:
    assert rebuild(work=(), lifecycle=()).resolutions[0].steps == ()


def test_root_semantically_ready_without_authorization() -> None:
    result = rebuild(lifecycle=())
    assert producer(result).ready_for_attempt
    assert not consumer(result).ready_for_attempt
    assert result.resolutions[0].dataflow.lifecycle.governance.governance.authorizations == ()
    assert not hasattr(result, "execution_authorized")


def test_attempt_without_outcome_blocks_new_attempt() -> None:
    result = rebuild(lifecycle=(ATTEMPT,))
    assert "ATTEMPT_ALREADY_EXISTS" in producer(result).blockers
    assert not producer(result).ready_for_attempt
    assert any(x.startswith("DEPENDENCY_OUTCOME_MISSING:") for x in consumer(result).blockers)


@pytest.mark.parametrize("selected", [(), FULL[:2], FULL[:3]])
def test_unknown_producer_effect_requires_independent_data_release(selected) -> None:
    result = rebuild(selected, extra=FULL)
    assert not consumer(result).ready_for_attempt
    assert any(x.startswith("DEPENDENCY_UNRESOLVED:") for x in consumer(result).blockers)
    assert not producer(result).ready_for_attempt


def test_exact_data_release_enables_only_consumer() -> None:
    result = rebuild(FULL)
    assert consumer(result).ready_for_attempt
    assert len(consumer(result).bound_inputs) == 1
    assert consumer(result).bound_inputs[0].bound_value == BINDING.bound_value
    assert not producer(result).ready_for_attempt
    assert result.resolutions[0].dataflow.lifecycle.lifecycle.material_unknown_outcomes == (OUTCOME,)


def test_readiness_equals_existing_full_graph_projection() -> None:
    result = rebuild(FULL)
    view = result.resolutions[0].dataflow
    external = view.lifecycle.governance.work.binding
    assert result.resolutions[0].steps == tuple(
        derive_work_step_readiness(
            external, step.step_ref, attempts=(ATTEMPT,), outcomes=(OUTCOME,),
            local_bindings=(BINDING,), data_dependencies=(DEPENDENCY,),
        ) for step in WORK.work_plan.steps
    )


def test_competing_attempts_are_not_filtered() -> None:
    another = _attempt(PREDECESSOR, "competing", evaluation=EVAL)
    with pytest.raises(ValidationError, match="competing active Attempts"):
        rebuild(FULL, lifecycle=(ATTEMPT, another, OUTCOME))


def test_competing_unbound_admitted_outputs_are_not_filtered() -> None:
    candidate = replace(CANDIDATE, value="other", proposal_event_ref=ref("other-proposal"))
    output = replace(OUTPUT, candidate=candidate, admission_event_ref=ref("other-admission"))
    with pytest.raises(HistoryLineageConflictError, match="competing selected admitted outputs"):
        rebuild((*FULL, candidate, output))


def test_competing_bindings_are_not_filtered() -> None:
    other = build_plan_local_binding(
        WORK.work_plan, BINDING.consumer_step_ref, BINDING.input_name,
        OUTPUT, BINDING.admitted_rule,
        attribution=BindingAttribution(ref("binder"), ref("other-binding")),
    )
    with pytest.raises(ValidationError, match="competing local bindings"):
        rebuild((*FULL, other))


@pytest.mark.parametrize("same_event", [False, True])
def test_competing_or_reused_dependency_admissions_rejected(same_event) -> None:
    other = replace(DEPENDENCY, assessment_identity=RecordIdentity("sha256", "d" * 64),
                    admission_event_ref=DEPENDENCY.admission_event_ref if same_event else ref("other-dependency"))
    with pytest.raises(ValidationError, match="competing data dependency|reused data dependency event"):
        rebuild((*FULL, other))


def test_observed_successor_blocks_predecessor_without_rewriting_history() -> None:
    continuation = _continuation(OUTCOME, "successor")
    edge = _lineage(PREDECESSOR, continuation, "successor")
    result = rebuild(FULL, lifecycle=(ATTEMPT, OUTCOME, continuation),
                     resolutions=(PREDECESSOR, edge.successor, edge), sources=(OUTCOME,))
    assert len(result.resolutions) == 2
    assert result.resolutions[1].steps == ()
    assert all("OBSERVED_SUCCESSOR_EXISTS" in step.blockers for step in result.resolutions[0].steps)
    assert not consumer(result).ready_for_attempt
    assert result.resolutions[0].dataflow.lifecycle.lifecycle.successor_lineage == edge


def test_order_independence() -> None:
    expected = rebuild(FULL)
    for order in permutations(FULL):
        assert rebuild(order, lifecycle=(OUTCOME, ATTEMPT)) == expected
