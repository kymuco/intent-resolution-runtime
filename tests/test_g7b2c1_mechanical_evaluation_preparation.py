from dataclasses import FrozenInstanceError, replace

import pytest

from intent_resolution_runtime import (
    BindingAttribution, BindingIssue, BoundValue, HistoryIntegrityError,
    HistoryLineageIncompleteError, HistorySelection, RecordIdentity, ValidationError,
)
from intent_resolution_runtime.advancement_analyzer import analyze_advancement
from intent_resolution_runtime.advancement_contract import AdvancementKind as K
from intent_resolution_runtime.binding_rule_admission import (
    AdmittedBindingRule, BindingRuleAdmissionAttribution,
)
from intent_resolution_runtime.capability_catalog_admission import (
    AdmittedCapabilityCatalogSnapshot, CandidateCapabilityCatalogSnapshot,
    CapabilityCatalogSnapshotAdmissionAttribution, CapabilityCatalogSnapshotProposalAttribution,
)
from intent_resolution_runtime.capability_requirement_admission import (
    AdmittedCapabilityRequirement, CapabilityRequirementAdmissionAttribution,
)
from intent_resolution_runtime.capability_evaluation_derivation import (
    derive_mechanical_capability_match_evaluation,
)
from intent_resolution_runtime.mechanical_advancement import (
    prepare_binding_evaluation, prepare_capability_evaluation,
)
from tests.test_g7b1c2a_work_frontiers import (
    REQ, CTX, RES, EXTERNAL_ADMITTED, RULE, INPUT, ISSUE, BOUND, ref,
)
from tests import test_g7b1c2b_governance_frontiers as g
from tests.test_g7b1c3d_history_projection import assemble

RULE_ADMISSION = AdmittedBindingRule(BindingRuleAdmissionAttribution(ref("resolver"), ref("rule-admit")), RULE)
REQUIREMENT_ADMISSION = AdmittedCapabilityRequirement(
    CapabilityRequirementAdmissionAttribution(ref("resolver"), ref("req-admit")), g.REQUIREMENT,
)
CATALOG_CANDIDATE = CandidateCapabilityCatalogSnapshot(
    CapabilityCatalogSnapshotProposalAttribution(ref("host"), ref("catalog-propose")),
    g.SNAPSHOT, "Exact catalog.",
)
CATALOG_ADMISSION = AdmittedCapabilityCatalogSnapshot(
    CapabilityCatalogSnapshotAdmissionAttribution(ref("resolver"), ref("catalog-admit")),
    g.SNAPSHOT, (CATALOG_CANDIDATE,),
)


def binding_graph(*, material=(RULE_ADMISSION, INPUT), evaluation=(), expected=()):
    work = (EXTERNAL_ADMITTED, RULE, *evaluation)
    evidence = assemble(REQ, CTX, RES, *work, *material)
    selection = HistorySelection(
        REQ.identity, CTX.identity, resolution_admitted_identities=(RES.identity,),
        selected_work_identities=tuple(x.identity for x in work), expected_source_refs=expected,
    )
    return evidence, selection


def cap_graph(*, material=(REQUIREMENT_ADMISSION, CATALOG_ADMISSION), evaluation=()):
    governance = (g.REQUIREMENT, *evaluation)
    evidence = assemble(g.REQUEST, g.CONTEXT, g.RESOLVED, g.ADMITTED, *governance, *material)
    selection = HistorySelection(
        g.REQUEST.identity, g.CONTEXT.identity, resolution_admitted_identities=(g.RESOLVED.identity,),
        selected_work_identities=(g.ADMITTED.identity,),
        selected_governance_identities=tuple(x.identity for x in governance),
    )
    return evidence, selection


def opportunity(graph, kind):
    return next(x for x in analyze_advancement(*graph).opportunities if x.kind is kind)


def binding(graph=None, op=None, **changes):
    graph = binding_graph() if graph is None else graph
    values = dict(admitted_rule_identity=RULE_ADMISSION.identity,
                  binding_input_identities=(INPUT.identity,), attribution=BOUND.binding_attribution)
    values.update(changes)
    return prepare_binding_evaluation(*graph, op if op is not None else opportunity(graph, K.BINDING_EVALUATION), **values)


def capability(graph=None, op=None, **changes):
    graph = cap_graph() if graph is None else graph
    values = dict(admitted_requirement_identity=REQUIREMENT_ADMISSION.identity,
                  admitted_catalog_identity=CATALOG_ADMISSION.identity,
                  evaluation_event_ref=ref("evaluation-event"))
    values.update(changes)
    return prepare_capability_evaluation(*graph, op if op is not None else opportunity(graph, K.CAPABILITY_EVALUATION), **values)


def test_binding_native_exact_result():
    result = binding()
    assert type(result.output) is BoundValue and result.output == BOUND
    assert set(result.material_identities) == {RULE_ADMISSION.identity, INPUT.identity}
    assert result == binding()
    assert "RESULT_ADMISSION_NOT_ESTABLISHED" in result.limitations
    with pytest.raises(FrozenInstanceError):
        result.output = ISSUE


def test_explicit_empty_set_is_issue():
    result = binding(binding_input_identities=(), attribution=ISSUE.binding_attribution)
    assert type(result.output) is BindingIssue and result.output == ISSUE


def test_missing_rule_wrapper_not_synthesized():
    graph = binding_graph(material=(INPUT,))
    with pytest.raises(HistoryLineageIncompleteError, match="missing explicit mechanical material"):
        binding(graph)


def test_bare_rule_not_admitted_wrapper():
    with pytest.raises(HistoryIntegrityError, match="wrong schema"):
        binding(admitted_rule_identity=RULE.identity)


def test_missing_input_not_ignored():
    with pytest.raises(HistoryLineageIncompleteError):
        binding(binding_input_identities=(RecordIdentity("sha256", "a"*64),))


@pytest.mark.parametrize("bad", [(INPUT.identity, INPUT.identity), [INPUT.identity], ("wrong",)])
def test_invalid_input_set(bad):
    with pytest.raises(ValidationError):
        binding(binding_input_identities=bad)


def test_foreign_input_not_silently_dropped():
    foreign = replace(INPUT, resolved_intent_identity=g.RESOLVED.identity)
    with pytest.raises(ValidationError, match="foreign resolution"):
        binding(binding_graph(material=(RULE_ADMISSION, foreign)), binding_input_identities=(foreign.identity,))


def test_existing_evaluation_invalidates_pending_opportunity():
    op = opportunity(binding_graph(), K.BINDING_EVALUATION)
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        binding(binding_graph(evaluation=(BOUND,)), op=op)


def test_forged_opportunity_rejected():
    op = opportunity(binding_graph(), K.BINDING_EVALUATION)
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        binding(op=replace(op, required_material=()))


def test_semantic_blocker_rejected():
    graph = binding_graph(expected=(ref("missing"),))
    with pytest.raises(ValidationError, match="semantic blockers"):
        binding(graph)


def test_capability_native_exact_derivation():
    result = capability()
    assert result.output == derive_mechanical_capability_match_evaluation(
        REQUIREMENT_ADMISSION, CATALOG_ADMISSION, evaluation_event_ref=ref("evaluation-event"),
    )
    assert set(result.material_identities) == {REQUIREMENT_ADMISSION.identity, CATALOG_ADMISSION.identity}
    assert result == capability()
    assert "EXECUTION_NOT_AUTHORIZED" in result.limitations


@pytest.mark.parametrize("material", [(REQUIREMENT_ADMISSION,), (CATALOG_ADMISSION,)])
def test_capability_missing_wrapper(material):
    with pytest.raises(HistoryLineageIncompleteError):
        capability(cap_graph(material=material))


def test_foreign_requirement_rejected():
    other = replace(REQUIREMENT_ADMISSION, requirement=replace(g.REQUIREMENT, description="Different requirement."))
    with pytest.raises(ValidationError, match="exact pending requirement"):
        capability(cap_graph(material=(other, CATALOG_ADMISSION)), admitted_requirement_identity=other.identity)


def test_capability_existing_evaluation_invalidates_opportunity():
    op = opportunity(cap_graph(), K.CAPABILITY_EVALUATION)
    with pytest.raises(ValidationError, match="differs from reconstructed"):
        capability(cap_graph(evaluation=(g.EVALUATION,)), op=op)


def test_wrong_operation_rejected():
    with pytest.raises(ValidationError, match="matching mechanical opportunity"):
        capability(op=opportunity(binding_graph(), K.BINDING_EVALUATION))


def test_preparation_does_not_change_evidence_or_analysis():
    graph = cap_graph()
    before = analyze_advancement(*graph)
    result = capability(graph)
    assert analyze_advancement(*graph) == before
    assert result.output.identity not in {r.identity for r in graph[0].records}
    assert not hasattr(result, "execution_authorized")
