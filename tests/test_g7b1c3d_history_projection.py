from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from itertools import permutations

import pytest

from intent_resolution_runtime import (
    AdmittedWorkPlan,
    AttemptBoundInput,
    CandidateAttribution,
    CandidateResolution,
    ContextEnvelope,
    HistoryEvidenceBatch,
    HistoryIntegrityError,
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    HistoryRecord,
    HistorySelection,
    RecordIdentity,
    SourceAttribution,
    SuccessorCandidateResolution,
    SuccessorResolutionFrontierKind,
    ValidationError,
    WorkDispositionAdmissionAttribution,
    assemble_history_evidence,
    reconstruct_history_projection,
)
from tests.test_g7b1c3a_lifecycle_frontiers import (
    REQUEST, CONTEXT, PREDECESSOR, _continuation, _lineage,
)
from tests.test_g7b1c3b_history_dataflow import (
    WORK, EVAL, ATTEMPT, OUTCOME, FULL, DEPENDENCY, ref,
)
from tests.test_capability_attempt_ir import _fixture as symbolic_attempt_fixture


def ids(values):
    return tuple(value.identity for value in values)


def assemble(*values, empty_source=False):
    unique = {value.identity: value for value in values}
    batches = (HistoryEvidenceBatch(ref("store"), tuple(
        HistoryRecord.from_canonical_bytes(value.canonical_bytes()) for value in unique.values()
    )),)
    if empty_source:
        batches += (HistoryEvidenceBatch(ref("empty"), ()),)
    return assemble_history_evidence(batches)


def selection(**kwargs):
    defaults = dict(
        request_identity=REQUEST.identity,
        initial_context_identity=CONTEXT.identity,
        resolution_admitted_identities=(PREDECESSOR.identity,),
        selected_work_identities=(WORK.identity,),
        selected_governance_identities=ids((EVAL.requirement, EVAL)),
        selected_lifecycle_identities=ids((ATTEMPT, OUTCOME)),
        selected_dataflow_identities=ids(FULL),
    )
    defaults.update(kwargs)
    return HistorySelection(**defaults)


BASE = (REQUEST, CONTEXT, PREDECESSOR, WORK, EVAL.requirement, EVAL, ATTEMPT, OUTCOME, *FULL)


def test_unified_projection_preserves_evidence_and_readiness() -> None:
    evidence = assemble(*BASE)
    selected = selection()
    view = reconstruct_history_projection(evidence, selected)
    assert view.evidence == evidence and view.selection == selected
    assert view.lineage.request == REQUEST
    assert view.lineage.last_observed_output == PREDECESSOR
    assert view.resolutions == view.readiness.resolutions
    steps = {step.step_ref: step for step in view.resolutions[0].steps}
    assert steps[DEPENDENCY.consumer_step_ref].ready_for_attempt
    assert not steps[ATTEMPT.step_ref].ready_for_attempt
    assert view.resolutions[0].dataflow.lifecycle.lifecycle.material_unknown_outcomes == (OUTCOME,)
    assert view.successor_frontiers == ()
    assert set(selected.explicit_identities) == {record.identity for record in evidence.records}


def test_expected_source_labels_do_not_establish_coverage() -> None:
    selected = selection(expected_source_refs=(ref("missing"), ref("empty"), ref("store")))
    view = reconstruct_history_projection(assemble(*BASE, empty_source=True), selected)
    assert view.missing_expected_sources == (ref("missing"),)
    assert ref("empty") in view.evidence.source_refs
    assert "SOURCE_COVERAGE_UNVERIFIED" in view.limitations
    complete_labels = replace(selected, expected_source_refs=(ref("empty"), ref("store")))
    another = reconstruct_history_projection(view.evidence, complete_labels)
    assert another.missing_expected_sources == ()
    assert another.limitations == view.limitations
    assert "CURRENT_AUTHORITY_UNVERIFIED" in another.limitations


def test_no_expected_sources_is_not_global_coverage() -> None:
    view = reconstruct_history_projection(assemble(*BASE), selection())
    assert view.missing_expected_sources == ()
    assert "CROSS_STORE_SNAPSHOT_UNVERIFIED" in view.limitations
    assert "WORKPLAN_COMPLETION_NOT_ESTABLISHED" in view.limitations


def test_selection_normalizes_roles_but_keeps_cross_role_identity() -> None:
    selected = selection(continuation_source_identities=(OUTCOME.identity,))
    assert OUTCOME.identity in selected.selected_lifecycle_identities
    assert OUTCOME.identity in selected.continuation_source_identities
    assert selected.explicit_identities.count(OUTCOME.identity) == 1
    assert selected == replace(selected, selected_dataflow_identities=tuple(reversed(ids(FULL))))


@pytest.mark.parametrize("kwargs", [
    {"request_identity": "invalid"},
    {"selected_dataflow_identities": [OUTCOME.identity]},
    {"successor_candidate_identities": (OUTCOME.identity, OUTCOME.identity)},
    {"expected_source_refs": (ref("store"), ref("store"))},
    {"expected_source_refs": ("invalid",)},
])
def test_invalid_selection_rejected(kwargs) -> None:
    with pytest.raises(ValidationError):
        selection(**kwargs)


def test_frozen_contracts_and_no_authority_claim() -> None:
    view = reconstruct_history_projection(assemble(*BASE), selection())
    with pytest.raises(FrozenInstanceError):
        view.selection = selection()
    with pytest.raises(FrozenInstanceError):
        view.selection.request_identity = OUTCOME.identity
    assert not hasattr(view, "execution_authorized")
    assert not hasattr(view, "active_tip")


def test_mechanical_order_independence() -> None:
    evidence = assemble(*BASE)
    selected = selection()
    expected = reconstruct_history_projection(evidence, selected)
    for order in permutations(FULL):
        assert reconstruct_history_projection(
            assemble(*BASE[:-4], *order),
            replace(selected, selected_dataflow_identities=ids(order)),
        ) == expected


def test_inconsistent_assembly_rejected() -> None:
    evidence = assemble(*BASE)
    object.__setattr__(evidence, "entries", ())
    with pytest.raises(HistoryIntegrityError, match="differs from supplied"):
        reconstruct_history_projection(evidence, selection())


INPUT = _continuation(OUTCOME, "unified")
EDGE = _lineage(PREDECESSOR, INPUT, "unified")
CANDIDATE = CandidateResolution(
    REQUEST.identity, EDGE.successor.context_envelope_identity,
    CandidateAttribution(ref("provider"), ref("candidate")), "Continue exact work.",
)
WRAPPER = SuccessorCandidateResolution(PREDECESSOR, (INPUT,), CANDIDATE)
EDGE_WITH_CANDIDATE = replace(EDGE, successor=replace(EDGE.successor, candidate_inputs=(CANDIDATE,)))


def with_reentry(**kwargs):
    defaults = dict(
        selected_lifecycle_identities=ids((ATTEMPT, OUTCOME, INPUT)),
        continuation_source_identities=(OUTCOME.identity,),
    )
    defaults.update(kwargs)
    return selection(**defaults)


def test_available_continuation_does_not_invent_successor_context() -> None:
    view = reconstruct_history_projection(assemble(*BASE, INPUT), with_reentry())
    assert view.resolutions[0].dataflow.lifecycle.lifecycle.unconsumed_continuation_inputs == (INPUT,)
    assert view.successor_frontiers == ()


def test_pending_selected_successor_candidate_replays_existing_m4() -> None:
    view = reconstruct_history_projection(
        assemble(*BASE, INPUT, WRAPPER),
        with_reentry(successor_candidate_identities=(WRAPPER.identity,)),
    )
    assert len(view.successor_frontiers) == 1
    frontier = view.successor_frontiers[0]
    assert frontier.kind is SuccessorResolutionFrontierKind.ADMISSION_REQUIRED
    assert frontier.candidate_inputs == (WRAPPER,)
    assert frontier.successor_lineage is None
    assert view.lineage.last_observed_output == PREDECESSOR


def test_distinct_pending_context_branches_are_not_selected() -> None:
    context = ContextEnvelope(REQUEST.identity, SourceAttribution(ref("host"), ref("next-context")), ())
    wrapper = replace(WRAPPER, candidate=replace(CANDIDATE, context_envelope_identity=context.identity))
    view = reconstruct_history_projection(
        assemble(*BASE, INPUT, WRAPPER, wrapper, context),
        with_reentry(successor_candidate_identities=ids((WRAPPER, wrapper))),
    )
    assert len(view.successor_frontiers) == 2
    assert {frontier.context_envelope_identity for frontier in view.successor_frontiers} == {
        CONTEXT.identity, context.identity,
    }
    assert all(frontier.successor_lineage is None for frontier in view.successor_frontiers)


def test_admitted_successor_with_exact_candidate_provenance() -> None:
    edge = EDGE_WITH_CANDIDATE
    view = reconstruct_history_projection(
        assemble(*BASE, INPUT, WRAPPER, edge, edge.successor),
        with_reentry(resolution_admitted_identities=ids((PREDECESSOR, edge.successor, edge)),
                     successor_candidate_identities=(WRAPPER.identity,)),
    )
    frontier = view.successor_frontiers[0]
    assert frontier.kind is SuccessorResolutionFrontierKind.RESOLUTION_OUTPUT_AVAILABLE
    assert frontier.successor_lineage == edge
    assert view.lineage.last_observed_output == edge.successor
    assert view.resolutions[0].dataflow.lifecycle.lifecycle.unconsumed_continuation_inputs == ()
    assert all("OBSERVED_SUCCESSOR_EXISTS" in step.blockers for step in view.resolutions[0].steps)


def test_embedded_candidate_does_not_establish_selected_wrapper() -> None:
    edge = EDGE_WITH_CANDIDATE
    with pytest.raises(ValidationError, match="complete exact successor candidate provenance"):
        reconstruct_history_projection(
            assemble(*BASE, INPUT, WRAPPER, edge, edge.successor),
            with_reentry(resolution_admitted_identities=ids((PREDECESSOR, edge.successor, edge))),
        )


def test_admitted_successor_without_candidates_replays_exactly() -> None:
    view = reconstruct_history_projection(
        assemble(*BASE, INPUT, EDGE, EDGE.successor),
        with_reentry(resolution_admitted_identities=ids((PREDECESSOR, EDGE.successor, EDGE))),
    )
    assert view.successor_frontiers[0].successor_lineage == EDGE


def test_missing_candidate_or_input_not_inferred() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="missing selected successor candidate"):
        reconstruct_history_projection(
            assemble(*BASE, INPUT),
            with_reentry(successor_candidate_identities=(WRAPPER.identity,)),
        )
    with pytest.raises(HistoryLineageIncompleteError, match="selected continuation input"):
        reconstruct_history_projection(
            assemble(*BASE, INPUT, WRAPPER),
            selection(successor_candidate_identities=(WRAPPER.identity,)),
        )


def test_missing_pending_context_not_inferred() -> None:
    wrapper = replace(WRAPPER, candidate=replace(
        CANDIDATE, context_envelope_identity=RecordIdentity("sha256", "a" * 64),
    ))
    with pytest.raises(HistoryLineageIncompleteError, match="missing successor context"):
        reconstruct_history_projection(
            assemble(*BASE, INPUT, wrapper),
            with_reentry(successor_candidate_identities=(wrapper.identity,)),
        )


def test_candidate_for_different_admitted_branch_rejected() -> None:
    ctx = ContextEnvelope(REQUEST.identity, SourceAttribution(ref("host"), ref("other-context")), ())
    wrapper = replace(WRAPPER, candidate=replace(CANDIDATE, context_envelope_identity=ctx.identity))
    with pytest.raises(HistoryLineageConflictError, match="differs from admitted successor branch"):
        reconstruct_history_projection(
            assemble(*BASE, INPUT, wrapper, ctx, EDGE, EDGE.successor),
            with_reentry(resolution_admitted_identities=ids((PREDECESSOR, EDGE.successor, EDGE)),
                         successor_candidate_identities=(wrapper.identity,)),
        )


def symbolic_graph(*, drift: bool):
    original, _, old_bound, _, _ = symbolic_attempt_fixture()
    old_eval = original.capability_evaluation
    old_plan = old_eval.requirement.work_plan
    symbol = replace(old_bound.rule.symbolic_reference, resolved_intent_identity=PREDECESSOR.identity)
    step = replace(original.work_step, resolved_intent_identity=PREDECESSOR.identity,
                   inputs=(replace(original.work_step.inputs[0], reference=symbol),))
    independent = replace(step, step_ref=ref("independent"), inputs=(), description="Independent step.")
    plan = replace(old_plan, resolved_intent_identity=PREDECESSOR.identity, steps=(step, independent))
    requirement = replace(old_eval.requirement, work_plan=plan)
    evaluation = replace(old_eval, requirement=requirement, compatible_matches=(
        replace(old_eval.compatible_matches[0], requirement=requirement),
    ))
    rule = replace(old_bound.rule, resolved_intent_identity=PREDECESSOR.identity, symbolic_reference=symbol)
    source = replace(old_bound.binding_inputs[0], resolved_intent_identity=PREDECESSOR.identity)
    historical = replace(old_bound, rule=rule, binding_inputs=(source,), selected_input_identity=source.identity)
    observed = replace(historical, binding_attribution=replace(
        historical.binding_attribution, binding_event_ref=ref("different-binding"),
    )) if drift else historical
    attempt = replace(original, capability_evaluation=evaluation, presented_authorizations=(),
                      bound_inputs=(AttemptBoundInput("workspace", historical),))
    work = AdmittedWorkPlan(PREDECESSOR.identity,
        WorkDispositionAdmissionAttribution(ref("resolver"), ref("symbolic-work")), plan)
    evidence = assemble(REQUEST, CONTEXT, PREDECESSOR, work, rule, observed, requirement, evaluation, attempt)
    selected = selection(selected_work_identities=ids((work, rule, observed)),
                         selected_governance_identities=ids((requirement, evaluation)),
                         selected_lifecycle_identities=(attempt.identity,), selected_dataflow_identities=())
    return reconstruct_history_projection(evidence, selected), attempt, independent


@pytest.mark.parametrize("drift", [False, True])
def test_historical_target_input_drift_blocks_independent_step(drift) -> None:
    view, attempt, independent = symbolic_graph(drift=drift)
    steps = {item.step_ref: item for item in view.resolutions[0].steps}
    marker = f"HISTORICAL_INPUT_DRIFT:{attempt.step_ref.namespace}:{attempt.step_ref.value}"
    assert "ATTEMPT_ALREADY_EXISTS" in steps[attempt.step_ref].blockers
    assert (marker in steps[attempt.step_ref].blockers) is drift
    assert (marker in steps[independent.step_ref].blockers) is drift
    assert steps[independent.step_ref].ready_for_attempt is not drift
