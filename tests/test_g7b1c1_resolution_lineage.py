from __future__ import annotations

from itertools import permutations

import pytest

from intent_resolution_runtime import (
    BindingAttribution,
    BindingInputRole,
    BindingIssue,
    BindingRule,
    BindingSelectionMode,
    BindingSelectionPolicy,
    ClarificationNeed,
    ContextEnvelope,
    ContinuationInput,
    ContinuationInputAttribution,
    ContinuationSourceKind,
    HistoryEvidenceBatch,
    HistoryIntegrityError,
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    HistoryRecord,
    InformationNeed,
    IntentExpression,
    IntentRequest,
    InterchangeableChoicePolicy,
    OriginAttribution,
    OriginKind,
    RecordIdentity,
    ResolutionAttribution,
    ResolutionIssue,
    ResolutionIssueImpact,
    ResolutionIssueKind,
    ResolvedIntent,
    SourceAttribution,
    StableRef,
    SuccessorResolutionKind,
    SuccessorResolutionLineage,
    SymbolicReference,
    ValidationError,
    assemble_history_evidence,
    evaluate_binding,
    reconstruct_resolution_lineage,
)


def ref(value: str) -> StableRef:
    return StableRef("test", value)


def request(label: str) -> IntentRequest:
    return IntentRequest(
        OriginAttribution(OriginKind.HUMAN, ref("human"), ref("request-" + label)),
        ref("principal"),
        IntentExpression("Inspect " + label),
    )


def context(req: IntentRequest, label: str) -> ContextEnvelope:
    return ContextEnvelope(req.identity, SourceAttribution(ref("host"), ref("context-" + label)), ())


def attribution(label: str) -> ResolutionAttribution:
    return ResolutionAttribution(ref("resolver"), ref("admission-" + label))


def resolved(req: IntentRequest, ctx: ContextEnvelope, label: str) -> ResolvedIntent:
    return ResolvedIntent(req.identity, ctx.identity, attribution(label), "Resolve " + label)


REQ = request("target")
ROOT = context(REQ, "root")
CTX2 = context(REQ, "second")
CTX3 = context(REQ, "third")
A = resolved(REQ, ROOT, "a")
B = resolved(REQ, CTX2, "b")
C = resolved(REQ, CTX3, "c")
OTHER = request("foreign")
OTHER_CTX = context(OTHER, "foreign")
FOREIGN = resolved(OTHER, OTHER_CTX, "foreign")


def continuation(predecessor: ResolvedIntent, label: str) -> ContinuationInput:
    scope = "workspace:" + label
    symbolic = SymbolicReference(predecessor.identity, ref("slot-" + label), "artifact.path",
                                 scope, "Select exact path.")
    rule = BindingRule(
        predecessor.identity, ref("rule-" + label), symbolic,
        (BindingInputRole.PLAN_LOCAL_OUTPUT,), (ref("source-" + label),),
        (RecordIdentity("sha256", "4" * 64),), "artifact.path", scope, (),
        BindingSelectionPolicy(BindingSelectionMode.REQUIRE_UNIQUE, (), (),
                               InterchangeableChoicePolicy.NONE),
        "Require exact path.", (), (), (),
    )
    issue = evaluate_binding(rule, (), attribution=BindingAttribution(
        ref("evaluator"), ref("binding-" + label)))
    assert type(issue) is BindingIssue
    return ContinuationInput(
        ContinuationInputAttribution(ref("host"), ref("reentry-" + label)),
        ContinuationSourceKind.BINDING_ISSUE, issue,
    )


def link(predecessor, successor, label):
    kind = {
        ResolvedIntent: SuccessorResolutionKind.RESOLVED_INTENT,
        ClarificationNeed: SuccessorResolutionKind.CLARIFICATION_NEED,
        InformationNeed: SuccessorResolutionKind.INFORMATION_NEED,
    }[type(successor)]
    return SuccessorResolutionLineage(predecessor, (continuation(predecessor, label),),
                                      kind, successor)


AB = link(A, B, "ab")
BC = link(B, C, "bc")


def batch(*values):
    return HistoryEvidenceBatch(ref("store"), tuple(
        value if type(value) is HistoryRecord else HistoryRecord.from_canonical_bytes(value.canonical_bytes())
        for value in values
    ))


def reconstruct(selected=(), *, observed=None, anchor=ROOT, req=REQ):
    values = (REQ, ROOT, CTX2, CTX3, *selected) if observed is None else observed
    evidence = assemble_history_evidence((batch(*values),))
    return reconstruct_resolution_lineage(
        evidence, request_identity=req.identity, initial_context_identity=anchor.identity,
        admitted_identities=tuple(value.identity for value in selected),
    )


def test_empty_selection_is_only_empty_observation() -> None:
    view = reconstruct(observed=(REQ, ROOT, A, AB))
    assert view.outputs == view.lineages == ()
    assert view.initial_output is view.last_observed_output is None
    assert view.contexts == (ROOT,)


def test_initial_output_only() -> None:
    view = reconstruct((A,))
    assert view.initial_output == view.last_observed_output == A
    assert view.outputs == (A,)
    assert view.request == REQ and view.initial_context == ROOT


def test_multistep_order_is_graph_order_not_input_order() -> None:
    expected = reconstruct((A, B, C, AB, BC))
    assert expected.outputs == (A, B, C)
    assert expected.lineages == (AB, BC)
    for order in permutations((A, B, C, AB, BC)):
        assert reconstruct(order) == expected


def test_foreign_observations_are_not_selected() -> None:
    view = reconstruct((A,), observed=(REQ, ROOT, A, OTHER, OTHER_CTX, FOREIGN))
    assert view.outputs == (A,)


def need(cls, ctx, label):
    issue = ResolutionIssue(ResolutionIssueKind.MISSING_INFORMATION,
                            ResolutionIssueImpact.BLOCKING, "scope", "Missing material.")
    if cls is ClarificationNeed:
        return cls(REQ.identity, ctx.identity, attribution(label), "Which path?", "scope", (issue,))
    return cls(REQ.identity, ctx.identity, attribution(label), "Need path", "scope",
               "Required to resolve.", (issue,))


@pytest.mark.parametrize("cls", [ClarificationNeed, InformationNeed])
def test_initial_need_is_not_resolved_intent(cls) -> None:
    output = need(cls, ROOT, "initial-need")
    view = reconstruct((output,))
    assert type(view.last_observed_output) is cls
    assert view.lineages == ()


@pytest.mark.parametrize("cls", [ClarificationNeed, InformationNeed])
def test_successor_need_preserved_as_exact_type(cls) -> None:
    output = need(cls, CTX2, "successor-need")
    edge = link(A, output, "need")
    view = reconstruct((A, output, edge))
    assert view.outputs == (A, output)
    assert type(view.last_observed_output) is cls


@pytest.mark.parametrize("values", [(ROOT,), (REQ,), (REQ, ROOT)])
def test_missing_anchors_or_selected_output(values) -> None:
    with pytest.raises(HistoryLineageIncompleteError):
        reconstruct((A,), observed=values)


def test_missing_successor_context_is_not_inferred() -> None:
    with pytest.raises(HistoryLineageIncompleteError):
        reconstruct((A, B, AB), observed=(REQ, ROOT, A, B, AB))


def test_missing_selected_endpoint_is_not_inferred_from_embedded_material() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="endpoint"):
        reconstruct((A, AB), observed=(REQ, ROOT, CTX2, A, B, AB))


def test_disconnected_resolution_is_not_chosen_by_identity() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="disconnected"):
        reconstruct((A, B))


def test_no_root_in_requested_initial_context() -> None:
    with pytest.raises(HistoryLineageIncompleteError, match="initial resolution root"):
        reconstruct((B,))


def test_competing_initial_outputs() -> None:
    other = resolved(REQ, ROOT, "alternative")
    with pytest.raises(HistoryLineageConflictError, match="competing initial"):
        reconstruct((A, other))


def test_competing_successors() -> None:
    ac = link(A, C, "ac")
    with pytest.raises(HistoryLineageConflictError, match="competing successor"):
        reconstruct((A, B, C, AB, ac))


def test_competing_predecessors() -> None:
    ac = link(A, C, "ac")
    with pytest.raises(HistoryLineageConflictError, match="competing predecessors"):
        reconstruct((A, B, C, BC, ac))


def test_cycle_cannot_be_reconstructed() -> None:
    ba = link(B, A, "ba")
    with pytest.raises(HistoryLineageConflictError, match="cycle"):
        reconstruct((A, B, AB, ba))


def test_foreign_selected_output() -> None:
    with pytest.raises(HistoryLineageConflictError, match="foreign selected"):
        reconstruct((FOREIGN,), observed=(REQ, ROOT, FOREIGN, OTHER_CTX))


def test_foreign_context_anchor() -> None:
    with pytest.raises(HistoryLineageConflictError, match="foreign context"):
        reconstruct(observed=(REQ, OTHER_CTX), anchor=OTHER_CTX)


def test_admission_occurrence_collision() -> None:
    other = resolved(REQ, CTX2, "a")
    with pytest.raises(HistoryLineageConflictError, match="admission occurrence"):
        reconstruct((A, other))


def test_candidate_or_unrelated_schema_not_accepted_as_admitted_output() -> None:
    with pytest.raises(ValidationError, match="not a resolution output"):
        reconstruct((CTX2,), observed=(REQ, ROOT, CTX2))


def test_malformed_typed_record_rejected_even_with_correct_hash() -> None:
    malformed = HistoryRecord.from_canonical_bytes(b'{"schema":"irr.resolved_intent.v1"}')
    with pytest.raises(HistoryIntegrityError, match="invalid typed history"):
        reconstruct((malformed,), observed=(REQ, ROOT, malformed))


def test_wrong_request_anchor_schema() -> None:
    with pytest.raises(HistoryIntegrityError, match="not an IntentRequest"):
        reconstruct(observed=(REQ, ROOT, A), req=A)


def test_duplicate_selection_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate admitted"):
        reconstruct((A, A), observed=(REQ, ROOT, A))
