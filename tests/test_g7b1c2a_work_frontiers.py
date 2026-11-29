from __future__ import annotations

from itertools import permutations

import pytest

from intent_resolution_runtime import (
    AdmittedWorkPlan,
    BindingAttribution,
    BindingInput,
    BindingInputRole,
    BindingIssue,
    BindingRule,
    BindingSelectionMode,
    BindingSelectionPolicy,
    CandidateAttribution,
    CandidateResolution,
    CandidateWorkDisposition,
    ClarificationNeed,
    ContextEnvelope,
    ContinuationInput,
    ContinuationInputAttribution,
    ContinuationSourceKind,
    HistoryEvidenceBatch,
    HistoryLineageConflictError,
    HistoryLineageIncompleteError,
    HistoryRecord,
    InformationNeed,
    InitialResolutionFrontierKind,
    IntentExpression,
    IntentRequest,
    NoOperationalWork,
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
    WorkContinuationMode,
    WorkDispositionAdmissionAttribution,
    WorkDispositionFrontierKind,
    WorkDispositionKind,
    WorkDispositionProposalAttribution,
    WorkLiteralInput,
    WorkPlan,
    WorkStep,
    WorkSymbolicInput,
    assemble_history_evidence,
    evaluate_binding,
    reconstruct_work_history,
)


def ref(label: str) -> StableRef:
    return StableRef("test", label)


REQ = IntentRequest(
    OriginAttribution(OriginKind.HUMAN, ref("human"), ref("request")),
    ref("principal"), IntentExpression("Inspect report."),
)
CTX = ContextEnvelope(REQ.identity, SourceAttribution(ref("host"), ref("context")), ())
CTX2 = ContextEnvelope(REQ.identity, SourceAttribution(ref("host"), ref("context2")), ())
RES = ResolvedIntent(REQ.identity, CTX.identity, ResolutionAttribution(
    ref("resolver"), ref("resolve")), "Inspect report.")
RES2 = ResolvedIntent(REQ.identity, CTX2.identity, ResolutionAttribution(
    ref("resolver"), ref("resolve2")), "Inspect updated report.")
CAND = CandidateResolution(REQ.identity, CTX.identity,
                           CandidateAttribution(ref("provider"), ref("invocation")),
                           "Inspect report.")
SOURCE = RecordIdentity("sha256", "4" * 64)


def plan(res: ResolvedIntent, label: str = "main", *, symbolic: bool = False) -> WorkPlan:
    plan_ref = ref("plan-" + label)
    inputs = (
        WorkSymbolicInput("path", SymbolicReference(
            res.identity, ref("slot-" + label), "artifact.path", "workspace", "Select path."
        )),
    ) if symbolic else (WorkLiteralInput("descriptor", "artifact.label", "report"),)
    step = WorkStep(res.identity, plan_ref, ref("step-" + label), "artifact.inspect",
                    "workspace", inputs, (), (), WorkContinuationMode.NONE,
                    "Inspection result produced.", "Inspect artifact.")
    return WorkPlan(res.identity, plan_ref, (step,), "Inspection complete.", "Inspect.")


def candidate(res: ResolvedIntent, work_plan: WorkPlan | None, label: str = "main"):
    return CandidateWorkDisposition(
        res.identity, WorkDispositionProposalAttribution(ref("planner"), ref("propose-" + label)),
        WorkDispositionKind.NO_OPERATIONAL_WORK if work_plan is None else WorkDispositionKind.WORK_PLAN,
        work_plan, "Bounded work disposition.",
    )


def admit(res: ResolvedIntent, work_plan: WorkPlan, label: str = "main", candidates=()):
    return AdmittedWorkPlan(
        res.identity, WorkDispositionAdmissionAttribution(ref("resolver"), ref("admit-" + label)),
        work_plan, candidates,
    )


def no_work(res: ResolvedIntent):
    return NoOperationalWork(res.identity, WorkDispositionAdmissionAttribution(
        ref("resolver"), ref("admit-no-work")), "No work needed.")


PLAN = plan(RES)
ADMITTED = admit(RES, PLAN)
EXTERNAL = plan(RES, "external", symbolic=True)
EXTERNAL_ADMITTED = admit(RES, EXTERNAL, "external")
SYMBOL = EXTERNAL.steps[0].inputs[0].reference
RULE = BindingRule(
    RES.identity, ref("rule"), SYMBOL, (BindingInputRole.CONTEXT,),
    (ref("binding-source"),), (SOURCE,), SYMBOL.semantic_type, SYMBOL.selection_scope,
    (), BindingSelectionPolicy(BindingSelectionMode.REQUIRE_UNIQUE), "Choose path.",
)
ISSUE = evaluate_binding(RULE, (), attribution=BindingAttribution(ref("evaluator"), ref("issue")))
assert type(ISSUE) is BindingIssue
INPUT = BindingInput(RES.identity, ref("binding-input"),
                     SourceAttribution(ref("binding-source"), ref("input-event")),
                     BindingInputRole.CONTEXT, SOURCE, "artifact.path", "report.txt",
                     "workspace", "report.txt")
BOUND = evaluate_binding(RULE, (INPUT,), attribution=BindingAttribution(ref("evaluator"), ref("bound")))
CONT = ContinuationInput(ContinuationInputAttribution(ref("host"), ref("reentry")),
                         ContinuationSourceKind.BINDING_ISSUE, ISSUE)
EDGE = SuccessorResolutionLineage(RES, (CONT,), SuccessorResolutionKind.RESOLVED_INTENT, RES2)


def rebuild(resolutions=(RES,), *, initial_candidates=(), work=(), extra=(), observed=None):
    values = (REQ, CTX, CTX2, *resolutions, *initial_candidates, *work, *extra)
    if observed is not None:
        values = observed
    unique = {value.identity: value for value in values}
    evidence = assemble_history_evidence((HistoryEvidenceBatch(ref("store"), tuple(
        HistoryRecord.from_canonical_bytes(value.canonical_bytes()) for value in unique.values()
    )),))
    return reconstruct_work_history(
        evidence, request_identity=REQ.identity, initial_context_identity=CTX.identity,
        resolution_admitted_identities=tuple(value.identity for value in resolutions),
        initial_candidate_identities=tuple(value.identity for value in initial_candidates),
        selected_work_identities=tuple(value.identity for value in work),
    )


def test_empty_observation_does_not_invent_work() -> None:
    history = rebuild(())
    assert history.initial_resolution.kind is InitialResolutionFrontierKind.RESOLUTION_INPUT_REQUIRED
    assert history.work == ()


def test_candidate_only_requires_admission() -> None:
    history = rebuild((), initial_candidates=(CAND,))
    assert history.initial_resolution.kind is InitialResolutionFrontierKind.ADMISSION_REQUIRED
    assert history.work == ()


def test_unselected_initial_candidate_and_output_are_not_promoted() -> None:
    history = rebuild((), extra=(CAND, RES, ADMITTED))
    assert history.initial_resolution.kind is InitialResolutionFrontierKind.RESOLUTION_INPUT_REQUIRED
    assert history.work == ()


def test_initial_resolution_and_missing_disposition() -> None:
    history = rebuild()
    assert history.initial_resolution.resolution_output == RES
    item = history.work[0]
    assert item.resolved_intent == RES
    assert item.disposition.kind is WorkDispositionFrontierKind.PROPOSAL_INPUT_REQUIRED
    assert item.binding is None


def test_competing_unrelated_initial_candidate_rejected() -> None:
    with pytest.raises(ValidationError, match="orphaned"):
        rebuild(initial_candidates=(CAND,))


@pytest.mark.parametrize("cls", [ClarificationNeed, InformationNeed])
def test_need_is_not_work(cls) -> None:
    issue = ResolutionIssue(ResolutionIssueKind.MISSING_INFORMATION,
                            ResolutionIssueImpact.BLOCKING, "workspace", "Missing path.")
    args = (REQ.identity, CTX.identity, ResolutionAttribution(ref("resolver"), ref("need")))
    output = (cls(*args, "Which path?", "workspace", (issue,)) if cls is ClarificationNeed
              else cls(*args, "Need path.", "workspace", "Required.", (issue,)))
    history = rebuild((output,))
    assert type(history.initial_resolution.resolution_output) is cls
    assert history.work == ()
    with pytest.raises(HistoryLineageConflictError):
        rebuild((output,), work=(ADMITTED,))


def test_candidate_plan_not_active() -> None:
    proposed = candidate(RES, PLAN)
    item = rebuild(work=(proposed,), extra=(PLAN, ADMITTED)).work[0]
    assert item.disposition.kind is WorkDispositionFrontierKind.ADMISSION_REQUIRED
    assert item.binding is None


def test_divergent_candidates_require_adjudication() -> None:
    item = rebuild(work=(candidate(RES, PLAN), candidate(RES, None, "none"))).work[0]
    assert item.disposition.kind is WorkDispositionFrontierKind.ADJUDICATION_REQUIRED
    assert item.binding is None


def test_explicit_no_operational_work_has_no_binding() -> None:
    output = no_work(RES)
    item = rebuild(work=(output,)).work[0]
    assert item.disposition.disposition_output == output
    assert item.binding is None


def test_admitted_plan_produces_existing_binding_frontier() -> None:
    item = rebuild(work=(ADMITTED,)).work[0]
    assert item.disposition.disposition_output == ADMITTED
    assert item.binding is not None
    assert item.binding.work_plan == PLAN and item.binding.external_binding_complete


def test_external_symbol_requires_rule() -> None:
    binding = rebuild(work=(EXTERNAL_ADMITTED,)).work[0].binding
    assert binding is not None
    assert binding.missing_rule_references == (SYMBOL,)
    assert not binding.external_binding_complete


def test_rule_pending_without_evaluation() -> None:
    binding = rebuild(work=(EXTERNAL_ADMITTED, RULE)).work[0].binding
    assert binding is not None and binding.pending_rules == (RULE,)
    assert not binding.external_binding_complete


@pytest.mark.parametrize("evaluation", [ISSUE, BOUND], ids=["issue", "bound"])
def test_existing_binding_evaluation_preserved(evaluation) -> None:
    binding = rebuild(work=(EXTERNAL_ADMITTED, RULE, evaluation)).work[0].binding
    assert binding is not None
    if evaluation == ISSUE:
        assert binding.binding_issues == (ISSUE,) and not binding.external_binding_complete
    else:
        assert binding.bound_values == (BOUND,) and binding.external_binding_complete


@pytest.mark.parametrize("selected", [(RULE,), (no_work(RES), RULE)])
def test_binding_without_admitted_plan_rejected(selected) -> None:
    with pytest.raises(HistoryLineageConflictError, match="lacks an admitted"):
        rebuild(work=selected)


def test_orphan_evaluation_rejected_by_existing_frontier() -> None:
    with pytest.raises(ValidationError, match="orphaned"):
        rebuild(work=(EXTERNAL_ADMITTED, BOUND))


def test_competing_dispositions_rejected() -> None:
    with pytest.raises(ValidationError, match="competing"):
        rebuild(work=(ADMITTED, no_work(RES)))


def test_competing_binding_evaluations_rejected() -> None:
    with pytest.raises(ValidationError, match="competing"):
        rebuild(work=(EXTERNAL_ADMITTED, RULE, ISSUE, BOUND))


def test_bare_work_plan_is_not_admission() -> None:
    with pytest.raises(ValidationError, match="unsupported selected work"):
        rebuild(work=(PLAN,))


def test_missing_selected_work_is_not_absence() -> None:
    with pytest.raises(HistoryLineageIncompleteError):
        rebuild(work=(ADMITTED,), observed=(REQ, CTX, RES))


def test_duplicate_selection_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate work"):
        rebuild(work=(ADMITTED, ADMITTED))


def test_foreign_work_rejected() -> None:
    with pytest.raises(HistoryLineageConflictError, match="outside"):
        rebuild(work=(admit(RES2, plan(RES2, "foreign")),))


def test_multi_resolution_work_is_kept_separate_and_deterministic() -> None:
    second = admit(RES2, plan(RES2, "second"), "second")
    selection = (EXTERNAL_ADMITTED, RULE, ISSUE, second)
    result = rebuild((RES, RES2, EDGE), work=selection)
    assert result.lineage.outputs == (RES, RES2)
    assert tuple(item.resolved_intent for item in result.work) == (RES, RES2)
    assert result.work[0].binding is not None
    assert result.work[0].binding.binding_issues == (ISSUE,)
    assert result.work[1].binding is not None
    assert result.work[1].binding.work_plan == second.work_plan
    for order in permutations(selection):
        assert rebuild((EDGE, RES2, RES), work=order) == result
