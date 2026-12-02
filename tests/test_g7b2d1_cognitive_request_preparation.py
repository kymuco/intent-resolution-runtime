from dataclasses import FrozenInstanceError, replace

import pytest

from intent_resolution_runtime import (
    ClaimRecord, EvidenceRecord, ContextEnvelope, HistorySelection, RecordIdentity,
    SourceAttribution, ValidationError, build_cognitive_provider_request,
    build_successor_cognitive_provider_request,
)
from intent_resolution_runtime.advancement_analyzer import analyze_advancement
from intent_resolution_runtime.advancement_contract import AdvancementKind as K
from intent_resolution_runtime.cognitive_advancement import (
    prepare_initial_cognitive_request, prepare_successor_cognitive_request,
)
from tests.test_m3_2_cognitive_provider_integration_port import (
    _request, _context, _provider_ref, _invocation_ref, _candidate,
)
from tests.test_g7b1c3d_history_projection import (
    BASE, INPUT, OUTCOME, EDGE, WRAPPER, CONTEXT, PREDECESSOR, REQUEST,
    assemble, with_reentry, ids, ref,
)
from tests.test_g7b2b2_lifecycle_successor_analysis import branch, one
from tests.test_g7b1c3a_lifecycle_frontiers import _continuation

REQ = _request()
CTX = _context(REQ)
CLAIM = next(r for r in CTX.records if type(r) is ClaimRecord)
EVIDENCE = next(r for r in CTX.records if type(r) is EvidenceRecord)


def initial_graph(*, candidates=(), extra=(), expected=()):
    return assemble(REQ, CTX, *candidates, *extra), HistorySelection(
        REQ.identity, CTX.identity,
        initial_candidate_identities=ids(candidates), expected_source_refs=expected,
    )


def initial(graph=None, op=None, **changes):
    graph = initial_graph() if graph is None else graph
    if op is None:
        op = one(analyze_advancement(*graph), K.INITIAL_PROPOSAL)
    args = dict(provider_ref=_provider_ref(), invocation_ref=_invocation_ref(),
                proposed_context_identities=(CLAIM.identity,))
    args.update(changes)
    return prepare_initial_cognitive_request(*graph, op, **args)


def successor_graph(*extra, selected=None):
    return assemble(*BASE, INPUT, *extra), selected if selected is not None else with_reentry()


def successor(graph=None, op=None, *, chosen=None, **changes):
    graph = successor_graph() if graph is None else graph
    chosen = branch() if chosen is None else chosen
    if op is None:
        op = one(analyze_advancement(*graph, successor_branch=chosen), K.SUCCESSOR_PROPOSAL)
    args = dict(provider_ref=_provider_ref(), invocation_ref=_invocation_ref(),
                proposed_context_identities=())
    args.update(changes)
    return prepare_successor_cognitive_request(*graph, op, successor_branch=chosen, **args)


def test_initial_exact_native_projection():
    result = initial()
    expected = build_cognitive_provider_request(
        provider_ref=_provider_ref(), invocation_ref=_invocation_ref(),
        intent_request=REQ, context_envelope=CTX, disclosed_context_identities=(CLAIM.identity,),
    )
    assert result.request == expected
    assert result.proposed_context_identities == (CLAIM.identity,)
    assert result.successor_branch is None
    assert result == initial()
    assert "DISCLOSURE_NOT_AUTHORIZED" in result.limitations
    assert not hasattr(result, "execution_authorized")
    assert not hasattr(result.request, "principal_ref")
    with pytest.raises(FrozenInstanceError):
        result.request = expected


def test_explicit_empty_context_still_includes_intent():
    result = initial(proposed_context_identities=())
    assert result.request.context_records == ()
    assert result.request.intent_expression == REQ.expression
    assert "INTENT_EXPRESSION" in result.disclosure_review_surfaces


def test_closed_context_subset_order_independent():
    chosen = (CLAIM.identity, EVIDENCE.identity)
    assert initial(proposed_context_identities=chosen) == initial(proposed_context_identities=chosen[::-1])


def test_dependency_incomplete_context_rejected():
    with pytest.raises(ValidationError, match="target of every disclosed EvidenceRecord"):
        initial(proposed_context_identities=(EVIDENCE.identity,))


def test_foreign_context_record_not_promoted():
    foreign_context = _context(_request("foreign"), "foreign")
    foreign = next(r for r in foreign_context.records if type(r) is ClaimRecord)
    assert foreign_context.intent_request_identity != CTX.intent_request_identity
    assert foreign.identity not in {record.identity for record in CTX.records}
    with pytest.raises(ValidationError, match="only records from the exact ContextEnvelope"):
        initial(initial_graph(extra=(foreign,)), proposed_context_identities=(foreign.identity,))


def test_identical_claim_in_distinct_context_is_same_record():
    other_context = _context(_request("foreign"), "primary")
    shared = next(r for r in other_context.records if type(r) is ClaimRecord)
    assert other_context.intent_request_identity != CTX.intent_request_identity
    assert other_context.identity != CTX.identity
    assert shared.identity == CLAIM.identity
    assert shared.canonical_bytes() == CLAIM.canonical_bytes()
    result = initial(initial_graph(extra=(shared,)), proposed_context_identities=(shared.identity,))
    assert result.request.context_envelope_identity == CTX.identity
    assert result.request.context_records == (CLAIM,)
    assert "DISCLOSURE_NOT_AUTHORIZED" in result.limitations


@pytest.mark.parametrize("bad", [[], (CLAIM.identity, CLAIM.identity), ("wrong",)])
def test_invalid_context_selection(bad):
    with pytest.raises(ValidationError):
        initial(proposed_context_identities=bad)


@pytest.mark.parametrize("changes", [{"provider_ref": "wrong"}, {"invocation_ref": None}])
def test_invalid_refs(changes):
    with pytest.raises(ValidationError):
        initial(**changes)


def test_missing_expected_source_blocks_preparation():
    with pytest.raises(ValidationError, match="semantic blockers"):
        initial(initial_graph(expected=(ref("missing"),)))


def test_forged_opportunity_rejected():
    graph = initial_graph()
    op = one(analyze_advancement(*graph), K.INITIAL_PROPOSAL)
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        initial(graph, replace(op, evidence_identities=(*op.evidence_identities, CLAIM.identity)))


def test_existing_initial_candidate_invalidates_opportunity():
    old = initial()
    candidate = _candidate(old.request)
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        initial(initial_graph(candidates=(candidate,)), old.opportunity)


def test_successor_exact_native_projection():
    result = successor()
    assert result.request == build_successor_cognitive_provider_request(
        provider_ref=_provider_ref(), invocation_ref=_invocation_ref(),
        intent_request=REQUEST, predecessor=PREDECESSOR, context_envelope=CONTEXT,
        continuation_inputs=(INPUT,), disclosed_context_identities=(),
    )
    assert result.request.continuation_inputs == (INPUT,)
    assert result.request.continuation_inputs[0].source == OUTCOME
    assert result.request.context_records == ()
    assert result.request.predecessor_semantics == PREDECESSOR.semantics
    assert "FULL_CONTINUATION_INPUTS_AND_NESTED_SOURCE_MATERIAL" in result.disclosure_review_surfaces
    assert "PREDECESSOR_IDENTITY_AND_SEMANTICS" in result.disclosure_review_surfaces
    assert result == successor()


def test_successor_new_explicit_observed_context():
    ctx = ContextEnvelope(REQUEST.identity, SourceAttribution(ref("host"), ref("next")), ())
    result = successor(successor_graph(ctx), chosen=branch(ctx.identity))
    assert result.request.context_envelope_identity == ctx.identity
    assert result.successor_branch.context_identity == ctx.identity


def test_successor_branch_preparation_is_not_proposal():
    graph = successor_graph()
    op = one(analyze_advancement(*graph), K.SUCCESSOR_BRANCH_PREPARATION)
    with pytest.raises(ValidationError, match="matching cognitive opportunity"):
        successor(graph, op)


def test_successor_existing_candidate_invalidates_opportunity():
    old = successor()
    graph = successor_graph(WRAPPER, selected=with_reentry(successor_candidate_identities=(WRAPPER.identity,)))
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        successor(graph, old.opportunity)


def test_successor_ambiguous_reentry_blocks_preparation():
    other = _continuation(OUTCOME, "other-reentry")
    selected = with_reentry(selected_lifecycle_identities=(*with_reentry().selected_lifecycle_identities, other.identity))
    graph = successor_graph(other, selected=selected)
    with pytest.raises(ValidationError, match="semantic blockers"):
        successor(graph)


def test_successor_consumed_branch_cannot_be_prepared():
    old = successor()
    graph = successor_graph(EDGE, EDGE.successor, selected=with_reentry(
        resolution_admitted_identities=ids((PREDECESSOR, EDGE.successor, EDGE))))
    with pytest.raises(ValidationError, match="last observed"):
        successor(graph, old.opportunity)


def test_successor_different_context_invalidates_opportunity():
    old = successor()
    ctx = ContextEnvelope(REQUEST.identity, SourceAttribution(ref("host"), ref("next")), ())
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        successor(successor_graph(ctx), old.opportunity, chosen=branch(ctx.identity))


def test_successor_wrong_branch_type():
    graph = successor_graph()
    op = successor().opportunity
    with pytest.raises(ValidationError, match="exact SuccessorBranchSelection"):
        prepare_successor_cognitive_request(*graph, op, successor_branch=None,
            provider_ref=_provider_ref(), invocation_ref=_invocation_ref(), proposed_context_identities=())


def test_no_history_change_or_invocation():
    graph = successor_graph()
    before = analyze_advancement(*graph, successor_branch=branch())
    result = successor(graph)
    assert analyze_advancement(*graph, successor_branch=branch()) == before
    assert "PROVIDER_NOT_INVOKED" in result.limitations
    assert "PROVIDER_COMMITMENT_STATE_UNVERIFIED" in result.limitations
    assert not hasattr(result, "canonical_bytes")
