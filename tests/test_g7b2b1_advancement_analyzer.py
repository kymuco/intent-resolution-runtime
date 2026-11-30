from dataclasses import replace

import pytest

from intent_resolution_runtime import (
    GovernanceDecisionKind, HistorySelection, HistoryLineageIncompleteError,
    HistoryIntegrityError,
)
from intent_resolution_runtime.advancement_contract import AdvancementKind as K, HostObligation as H
from intent_resolution_runtime.advancement_analyzer import analyze_advancement
from tests.test_g7b1c2a_work_frontiers import (
    REQ, CTX, RES, CAND, PLAN, ADMITTED, EXTERNAL_ADMITTED, RULE, ISSUE, BOUND,
    candidate, no_work, ref,
)
from tests import test_g7b1c2b_governance_frontiers as g
from tests.test_g7b1c3d_history_projection import assemble, BASE, selection
from tests.test_g7b1c3b_history_dataflow import ATTEMPT, DEPENDENCY


def view(*, resolved=(), initial=(), work=(), extra=(), expected=()):
    values = (REQ, CTX, *resolved, *initial, *work, *extra)
    return analyze_advancement(assemble(*values), HistorySelection(
        REQ.identity, CTX.identity,
        resolution_admitted_identities=tuple(x.identity for x in resolved),
        initial_candidate_identities=tuple(x.identity for x in initial),
        selected_work_identities=tuple(x.identity for x in work),
        expected_source_refs=expected,
    ))


def govern(selected=(), extra=()):
    return analyze_advancement(
        assemble(g.REQUEST, g.CONTEXT, g.RESOLVED, g.ADMITTED, *selected, *extra),
        HistorySelection(g.REQUEST.identity, g.CONTEXT.identity,
                         resolution_admitted_identities=(g.RESOLVED.identity,),
                         selected_work_identities=(g.ADMITTED.identity,),
                         selected_governance_identities=tuple(x.identity for x in selected)),
    )


def kinds(result):
    return {o.kind for o in result.opportunities}


def one(result, kind):
    return next(o for o in result.opportunities if o.kind is kind)


@pytest.mark.parametrize("candidates,expected", [
    ((), K.INITIAL_PROPOSAL),
    ((CAND,), K.INITIAL_ADMISSION),
    ((CAND, replace(CAND, proposed_semantics="Different intent.")), K.INITIAL_ADJUDICATION),
])
def test_initial(candidates, expected):
    assert kinds(view(initial=candidates)) == {expected}


def test_unselected_material_not_promoted():
    result = view(extra=(RES, ADMITTED, CAND))
    assert kinds(result) == {K.INITIAL_PROPOSAL}
    assert set(result.opportunities[0].evidence_identities) == {REQ.identity, CTX.identity}


@pytest.mark.parametrize("work,expected", [
    ((), K.WORK_PROPOSAL),
    ((candidate(RES, PLAN),), K.WORK_ADMISSION),
    ((candidate(RES, PLAN), candidate(RES, None, "none")), K.WORK_ADJUDICATION),
])
def test_work(work, expected):
    assert kinds(view(resolved=(RES,), work=work)) == {expected}


def test_no_operational_work_is_not_completion():
    result = view(resolved=(RES,), work=(no_work(RES),))
    assert not result.opportunities
    assert "WORKPLAN_COMPLETION_NOT_ESTABLISHED" in result.limitations


@pytest.mark.parametrize("work,kind", [
    ((EXTERNAL_ADMITTED,), K.BINDING_MATERIAL),
    ((EXTERNAL_ADMITTED, RULE), K.BINDING_EVALUATION),
    ((EXTERNAL_ADMITTED, RULE, ISSUE), K.BINDING_MATERIAL),
])
def test_binding(work, kind):
    result = view(resolved=(RES,), work=work)
    assert kind in kinds(result)
    assert one(result, K.INITIAL_ATTEMPT).semantic_blockers
    if ISSUE in work:
        assert "BINDING_ISSUE_REVIEW_REQUIRED" in one(result, kind).semantic_blockers
        assert K.BINDING_EVALUATION not in kinds(result)


def test_bound_value_not_reevaluated():
    result = view(resolved=(RES,), work=(EXTERNAL_ADMITTED, RULE, BOUND))
    assert not ({K.BINDING_MATERIAL, K.BINDING_EVALUATION} & kinds(result))


@pytest.mark.parametrize("selected,kind", [
    ((), K.CAPABILITY_REQUIREMENT),
    ((g.REQUIREMENT,), K.CAPABILITY_EVALUATION),
    (g.PREFIX[:2], K.GOVERNANCE_PROPOSAL),
    (g.PREFIX, K.GOVERNANCE_REVIEW),
    ((*g.PREFIX, g.ALLOW), K.AUTHORIZATION_MATERIALIZATION),
])
def test_governance_frontiers(selected, kind):
    result = govern(selected)
    assert kinds(result) == {kind, K.INITIAL_ATTEMPT}
    assert "AUTHORIZATION_NOT_OBSERVED" in one(result, K.INITIAL_ATTEMPT).semantic_blockers


def test_derived_authorization_is_not_selected_evidence():
    result = govern((*g.PREFIX, g.ALLOW), extra=(g.GRANT,))
    op = one(result, K.AUTHORIZATION_MATERIALIZATION)
    assert op.subject_identities == (g.ALLOW.identity,)
    assert g.GRANT.identity not in op.evidence_identities


@pytest.mark.parametrize("kind,blocker", [
    (GovernanceDecisionKind.DENY, "GOVERNANCE_DENIED"),
    (GovernanceDecisionKind.CONSTRAIN, "GOVERNANCE_CONSTRAINED"),
    (GovernanceDecisionKind.REQUIRE_REVIEW, "GOVERNANCE_REVIEW_REQUIRED"),
])
def test_non_authorizing_decision(kind, blocker):
    result = govern((*g.PREFIX, g.decision(kind, "other")))
    assert kinds(result) == {K.INITIAL_ATTEMPT}
    assert blocker in one(result, K.INITIAL_ATTEMPT).semantic_blockers


def test_historical_grant_still_requires_host():
    op = one(govern(g.FULL), K.INITIAL_ATTEMPT)
    assert not op.semantic_blockers
    assert g.GRANT.identity in op.subject_identities
    assert H.VERIFY_CURRENT_AUTHORITY in op.host_obligations
    assert H.VERIFY_ATTEMPT_USE_AND_DISPATCH in op.host_obligations


def test_existing_attempt_blocks_and_unobserved_grant_blocks_other_step():
    result = analyze_advancement(assemble(*BASE), selection())
    ops = {o.step_ref: o for o in result.opportunities if o.kind is K.INITIAL_ATTEMPT}
    assert "ATTEMPT_ALREADY_EXISTS" in ops[ATTEMPT.step_ref].semantic_blockers
    assert "AUTHORIZATION_NOT_OBSERVED" in ops[DEPENDENCY.consumer_step_ref].semantic_blockers
    native = result.projection.resolutions[0].steps
    assert all(set(s.blockers) <= set(ops[s.step_ref].semantic_blockers) for s in native)


def test_missing_expected_source_is_diagnostic():
    op = view(expected=(ref("missing"),)).opportunities[0]
    assert "EXPECTED_SOURCE_NOT_OBSERVED" in op.semantic_blockers


def test_order_independent():
    a = govern(g.FULL)
    b = govern(tuple(reversed(g.FULL)))
    assert a == b


def test_missing_explicit_record_rejected():
    with pytest.raises(HistoryLineageIncompleteError):
        analyze_advancement(assemble(REQ, CTX), HistorySelection(
            REQ.identity, CTX.identity, resolution_admitted_identities=(RES.identity,)))


def test_inconsistent_assembly_rejected():
    evidence = assemble(REQ, CTX)
    object.__setattr__(evidence, "entries", ())
    with pytest.raises(HistoryIntegrityError):
        analyze_advancement(evidence, HistorySelection(REQ.identity, CTX.identity))
