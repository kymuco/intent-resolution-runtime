"""Native history fixtures exercise conditional lifecycle diagnostics."""
from dataclasses import replace

import pytest

from intent_resolution_runtime import (
    ContextEnvelope, HistoryIntegrityError, HistoryLineageIncompleteError,
    RecordIdentity, SourceAttribution, ValidationError,
)
from intent_resolution_runtime.advancement_analyzer import (
    SuccessorBranchSelection, analyze_advancement,
)
from intent_resolution_runtime.advancement_contract import (
    AdvancementKind as K, AdvancementPrerequisite as P, HostObligation as H,
)
from tests.test_g7b1c3d_history_projection import (
    BASE, INPUT, EDGE, WRAPPER, CANDIDATE, CONTEXT, PREDECESSOR, REQUEST,
    assemble, selection, with_reentry, ids, ref,
)
from tests.test_g7b1c3a_lifecycle_frontiers import _continuation
from tests.test_g7b1c3b_history_dataflow import ATTEMPT, OUTCOME, FULL


def run(*extra, selected=None, branch=None):
    return analyze_advancement(assemble(*BASE, *extra),
                               selected if selected is not None else selection(),
                               successor_branch=branch)


def opportunities(view, kind):
    return tuple(o for o in view.opportunities if o.kind is kind)


def one(view, kind):
    values = opportunities(view, kind)
    assert len(values) == 1
    return values[0]


def branch(context=CONTEXT.identity, inputs=(INPUT.identity,), predecessor=PREDECESSOR.identity):
    return SuccessorBranchSelection(predecessor, context, inputs)


def test_unknown_is_not_missing_outcome():
    result = run()
    op = one(result, K.MATERIAL_UNCERTAINTY_REVIEW)
    assert op.subject_identities == (OUTCOME.identity,)
    assert op.semantic_blockers == ("MATERIAL_OUTCOME_UNKNOWN",)
    assert H.VERIFY_EFFECT_EVIDENCE in op.host_obligations
    assert not opportunities(result, K.OUTCOME_RECONCILIATION)
    assert not opportunities(result, K.CONTINUATION_REENTRY)


def test_missing_outcome_is_only_reconciliation():
    selected = selection(selected_lifecycle_identities=(ATTEMPT.identity,),
                         selected_dataflow_identities=())
    result = run(selected=selected)
    op = one(result, K.OUTCOME_RECONCILIATION)
    assert op.subject_identities == (ATTEMPT.identity,)
    assert op.required_material == (P.OUTCOME_EVIDENCE,)
    assert H.VERIFY_ATTEMPT_USE_AND_DISPATCH in op.host_obligations
    assert not opportunities(result, K.MATERIAL_UNCERTAINTY_REVIEW)
    assert any("ATTEMPT_ALREADY_EXISTS" in o.semantic_blockers
               for o in opportunities(result, K.INITIAL_ATTEMPT))


def test_explicit_source_requires_reentry():
    result = run(selected=selection(continuation_source_identities=(OUTCOME.identity,)))
    op = one(result, K.CONTINUATION_REENTRY)
    assert op.subject_identities == (OUTCOME.identity,)
    assert H.EXPLICIT_ADMISSION in op.host_obligations
    assert not opportunities(result, K.SUCCESSOR_BRANCH_PREPARATION)


def test_available_inputs_do_not_invent_branch():
    result = run(INPUT, selected=with_reentry())
    op = one(result, K.SUCCESSOR_BRANCH_PREPARATION)
    assert op.subject_identities == (INPUT.identity,)
    assert op.context_identity is None
    assert set(op.required_material) == {P.CONTEXT_SELECTION, P.CONTINUATION_SELECTION}
    assert not opportunities(result, K.SUCCESSOR_PROPOSAL)
    assert not opportunities(result, K.CONTINUATION_REENTRY)
    assert one(result, K.MATERIAL_UNCERTAINTY_REVIEW).subject_identities == (OUTCOME.identity,)


def test_explicit_branch_reuses_m4_without_provider():
    result = run(INPUT, selected=with_reentry(), branch=branch())
    op = one(result, K.SUCCESSOR_PROPOSAL)
    assert op.subject_identities == (INPUT.identity,)
    assert op.context_identity == CONTEXT.identity
    assert not op.semantic_blockers
    assert H.VERIFY_DISCLOSURE in op.host_obligations
    assert H.VERIFY_PROVIDER_COMMITMENT in op.host_obligations
    assert not opportunities(result, K.SUCCESSOR_BRANCH_PREPARATION)
    assert not opportunities(result, K.SUCCESSOR_ADMISSION)


def test_new_context_is_explicit_and_observed():
    ctx = ContextEnvelope(REQUEST.identity, SourceAttribution(ref("host"), ref("next")), ())
    result = run(INPUT, ctx, selected=with_reentry(), branch=branch(ctx.identity))
    op = one(result, K.SUCCESSOR_PROPOSAL)
    assert op.context_identity == ctx.identity
    assert ctx.identity in op.evidence_identities


@pytest.mark.parametrize("explicit", [False, True])
def test_existing_candidate_never_requests_provider(explicit):
    result = run(INPUT, WRAPPER, selected=with_reentry(successor_candidate_identities=(WRAPPER.identity,)),
                 branch=branch() if explicit else None)
    op = one(result, K.SUCCESSOR_ADMISSION)
    assert set(op.subject_identities) == {INPUT.identity, WRAPPER.identity}
    assert H.EXPLICIT_ADMISSION in op.host_obligations
    assert not opportunities(result, K.SUCCESSOR_PROPOSAL)
    assert not opportunities(result, K.SUCCESSOR_BRANCH_PREPARATION)


def test_divergent_candidates_require_adjudication():
    other = replace(WRAPPER, candidate=replace(CANDIDATE, proposed_semantics="Different semantics."))
    result = run(INPUT, WRAPPER, other,
                 selected=with_reentry(successor_candidate_identities=ids((WRAPPER, other))))
    op = one(result, K.SUCCESSOR_ADJUDICATION)
    assert set(op.subject_identities) == {INPUT.identity, WRAPPER.identity, other.identity}
    assert not opportunities(result, K.SUCCESSOR_ADMISSION)


def test_multiple_pending_branches_not_ranked():
    ctx = ContextEnvelope(REQUEST.identity, SourceAttribution(ref("host"), ref("other")), ())
    other = replace(WRAPPER, candidate=replace(CANDIDATE, context_envelope_identity=ctx.identity))
    selected = with_reentry(successor_candidate_identities=ids((WRAPPER, other)))
    result = run(INPUT, WRAPPER, other, ctx, selected=selected, branch=branch())
    ops = opportunities(result, K.SUCCESSOR_ADMISSION)
    assert len(ops) == 2
    assert {op.context_identity for op in ops} == {CONTEXT.identity, ctx.identity}
    assert all("COMPETING_SUCCESSOR_BRANCHES" in op.semantic_blockers for op in ops)


def test_existing_candidate_cannot_be_bypassed():
    ctx = ContextEnvelope(REQUEST.identity, SourceAttribution(ref("host"), ref("other")), ())
    with pytest.raises(ValidationError, match="bypass"):
        run(INPUT, WRAPPER, ctx, selected=with_reentry(successor_candidate_identities=(WRAPPER.identity,)),
            branch=branch(ctx.identity))


def test_ambiguous_reentry_blocks_successor():
    other = _continuation(OUTCOME, "different")
    selected = with_reentry(selected_lifecycle_identities=ids((ATTEMPT, OUTCOME, INPUT, other)))
    result = run(INPUT, other, selected=selected, branch=branch())
    assert "CONTINUATION_REENTRY_AMBIGUOUS" in one(result, K.SUCCESSOR_PROPOSAL).semantic_blockers


def test_admitted_successor_cannot_reoffer_predecessor():
    selected = with_reentry(resolution_admitted_identities=ids((PREDECESSOR, EDGE.successor, EDGE)))
    result = run(INPUT, EDGE, EDGE.successor, selected=selected)
    assert all(o.predecessor_identity == EDGE.successor.identity for o in result.opportunities)
    with pytest.raises(ValidationError, match="last observed"):
        run(INPUT, EDGE, EDGE.successor, selected=selected, branch=branch())


def test_missing_expected_source_blocks_successor():
    result = run(INPUT, selected=with_reentry(expected_source_refs=(ref("missing"),)), branch=branch())
    assert "EXPECTED_SOURCE_NOT_OBSERVED" in one(result, K.SUCCESSOR_PROPOSAL).semantic_blockers


def test_unselected_continuation_cannot_be_used():
    with pytest.raises(ValidationError, match="unconsumed selected"):
        run(INPUT, branch=branch())


def test_missing_explicit_context_rejected():
    with pytest.raises(HistoryLineageIncompleteError, match="missing explicit successor context"):
        run(INPUT, selected=with_reentry(), branch=branch(RecordIdentity("sha256", "a"*64)))


def test_wrong_context_schema_rejected():
    with pytest.raises(HistoryIntegrityError, match="wrong schema"):
        run(INPUT, selected=with_reentry(), branch=branch(OUTCOME.identity))


def test_foreign_predecessor_rejected():
    with pytest.raises(ValidationError, match="last observed"):
        run(INPUT, selected=with_reentry(), branch=branch(predecessor=OUTCOME.identity))


@pytest.mark.parametrize("bad", [(), (INPUT.identity, INPUT.identity), [INPUT.identity], ("wrong",)])
def test_branch_selection_rejects_invalid_input_set(bad):
    with pytest.raises(ValidationError):
        branch(inputs=bad)


def test_exact_branch_order_independent():
    other = _continuation(OUTCOME, "different")
    chosen = (INPUT.identity, other.identity)
    assert branch(inputs=chosen) == branch(inputs=chosen[::-1])


def test_branch_requires_exact_type():
    with pytest.raises(ValidationError, match="exact SuccessorBranchSelection"):
        run(INPUT, selected=with_reentry(), branch={"context": CONTEXT.identity})


def test_analysis_does_not_promote_unselected_candidate():
    result = run(INPUT, WRAPPER, selected=with_reentry())
    assert not opportunities(result, K.SUCCESSOR_ADMISSION)
    assert one(result, K.SUCCESSOR_BRANCH_PREPARATION).subject_identities == (INPUT.identity,)
    assert WRAPPER.identity not in one(result, K.SUCCESSOR_BRANCH_PREPARATION).evidence_identities
