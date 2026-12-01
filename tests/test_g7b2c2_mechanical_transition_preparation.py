from dataclasses import FrozenInstanceError, replace

import pytest

from intent_resolution_runtime import (
    HistoryIntegrityError, HistoryLineageIncompleteError, RecordIdentity, ValidationError,
)
from intent_resolution_runtime.advancement_analyzer import analyze_advancement
from intent_resolution_runtime.advancement_contract import AdvancementKind as K
from intent_resolution_runtime.mechanical_advancement import (
    prepare_work_proposal, prepare_initial_attempt_material,
)
from tests import test_g7b1c2b_governance_frontiers as g
from tests.test_g7b1c3d_history_projection import BASE, assemble, selection
from tests.test_g7b1c3b_history_dataflow import ATTEMPT
from tests.test_g7b2c1_mechanical_evaluation_preparation import cap_graph, opportunity


def proposal_graph(extra=()):
    return cap_graph(material=extra, evaluation=(g.EVALUATION,))


def attempt_graph(extra=()):
    return cap_graph(material=extra, evaluation=(g.EVALUATION, g.PROPOSAL, g.ALLOW, g.GRANT))


def proposal(graph=None, op=None, **changes):
    graph = proposal_graph() if graph is None else graph
    args = dict(evaluation_identity=g.EVALUATION.identity, authority_material_identities=(),
                attribution=g.PROPOSAL.attribution, description=g.PROPOSAL.description)
    args.update(changes)
    return prepare_work_proposal(*graph, op if op is not None else opportunity(graph, K.GOVERNANCE_PROPOSAL), **args)


def attempt(graph=None, op=None, **changes):
    graph = attempt_graph() if graph is None else graph
    args = dict(evaluation_identity=g.EVALUATION.identity, authorization_identities=(g.GRANT.identity,))
    args.update(changes)
    return prepare_initial_attempt_material(*graph, op if op is not None else opportunity(graph, K.INITIAL_ATTEMPT), **args)


def test_proposal_exact_native_record():
    result = proposal()
    assert result.output == g.PROPOSAL
    assert result.material_identities == (g.EVALUATION.identity,)
    assert "GOVERNANCE_NOT_INVOKED" in result.limitations
    assert result == proposal()
    with pytest.raises(FrozenInstanceError):
        result.output = g.PROPOSAL


def test_proposal_rejects_foreign_evaluation():
    with pytest.raises(ValidationError, match="exact pending proposal"):
        proposal(evaluation_identity=g.REQUIREMENT.identity)


def test_proposal_missing_explicit_material():
    with pytest.raises(HistoryLineageIncompleteError):
        proposal(authority_material_identities=(RecordIdentity("sha256", "a"*64),))


def test_proposal_wrong_material_schema():
    with pytest.raises(HistoryIntegrityError):
        proposal(authority_material_identities=(g.REQUIREMENT.identity,))


@pytest.mark.parametrize("bad", [[], (g.REQUIREMENT.identity,)*2, ("wrong",)])
def test_proposal_invalid_material_selection(bad):
    with pytest.raises(ValidationError):
        proposal(authority_material_identities=bad)


def test_existing_proposal_refuses_old_opportunity():
    old = opportunity(proposal_graph(), K.GOVERNANCE_PROPOSAL)
    graph = cap_graph(material=(), evaluation=(g.EVALUATION, g.PROPOSAL))
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        proposal(graph, old)


def test_attempt_material_exact_selected_inputs():
    result = attempt()
    assert result.capability_evaluation == g.EVALUATION
    assert result.step_ref == g.STEP.step_ref
    assert result.bound_inputs == ()
    assert result.historical_authorizations == (g.GRANT,)
    assert set(result.material_identities) == {g.EVALUATION.identity, g.GRANT.identity}
    assert "AUTHORIZATION_APPLICABILITY_NOT_ESTABLISHED" in result.limitations
    assert "ATTEMPT_NOT_CONSTRUCTED_OR_ADMITTED" in result.limitations
    assert not hasattr(result, "identity")
    assert not hasattr(result, "canonical_bytes")
    assert not hasattr(result, "execution_authorized")
    assert result == attempt()


@pytest.mark.parametrize("bad", [(), (g.GRANT.identity, g.GRANT.identity), (g.ALLOW.identity,), [g.GRANT.identity]])
def test_attempt_requires_exact_grant_set(bad):
    with pytest.raises(ValidationError):
        attempt(authorization_identities=bad)


def test_attempt_rejects_foreign_evaluation():
    with pytest.raises(ValidationError, match="exact selected attempt evaluation"):
        attempt(evaluation_identity=g.REQUIREMENT.identity)


def test_missing_grant_cannot_be_replaced_by_unselected_grant():
    graph = cap_graph(material=(g.GRANT,), evaluation=(g.EVALUATION, g.PROPOSAL, g.ALLOW))
    with pytest.raises(ValidationError, match="semantic blockers"):
        attempt(graph)


def test_observed_attempt_never_prepared_again():
    graph = assemble(*BASE), selection()
    op = next(o for o in analyze_advancement(*graph).opportunities
              if o.kind is K.INITIAL_ATTEMPT and o.step_ref == ATTEMPT.step_ref)
    assert "ATTEMPT_ALREADY_EXISTS" in op.semantic_blockers
    with pytest.raises(ValidationError, match="semantic blockers"):
        attempt(graph, op)


def test_forged_blocker_removal_refused():
    graph = cap_graph(material=(), evaluation=(g.EVALUATION,))
    op = replace(opportunity(graph, K.INITIAL_ATTEMPT), semantic_blockers=())
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        attempt(graph, op)


def test_prepared_records_are_not_added_to_history():
    graph = proposal_graph()
    before = analyze_advancement(*graph)
    result = proposal(graph)
    assert result.output.identity not in {r.identity for r in graph[0].records}
    assert analyze_advancement(*graph) == before
