from dataclasses import FrozenInstanceError, replace

import pytest

from intent_resolution_runtime.advancement_contract import (
    AdvancementKind as K,
    AdvancementOpportunity as Opportunity,
    AdvancementPrerequisite as P,
    HostObligation as H,
    TransitionClass as C,
)
from intent_resolution_runtime.errors import ValidationError
from intent_resolution_runtime.identity import RecordIdentity
from intent_resolution_runtime.intent import StableRef


def ident(ch):
    return RecordIdentity("sha256", ch * 64)


REQUEST, CONTEXT, PREDECESSOR, PLAN, SUBJECT = map(ident, "12345")
STEP = StableRef("test.step", "one")
INITIAL = {K.INITIAL_PROPOSAL, K.INITIAL_ADMISSION, K.INITIAL_ADJUDICATION}
PLAN_KINDS = {
    K.BINDING_MATERIAL, K.BINDING_EVALUATION, K.CAPABILITY_REQUIREMENT,
    K.CAPABILITY_EVALUATION, K.GOVERNANCE_PROPOSAL, K.GOVERNANCE_REVIEW,
    K.AUTHORIZATION_MATERIALIZATION, K.INITIAL_ATTEMPT,
}


def example(kind=K.INITIAL_ATTEMPT, **changes):
    initial = kind in INITIAL
    branch = kind is K.SUCCESSOR_BRANCH_PREPARATION
    subjects = () if kind is K.INITIAL_PROPOSAL else (SUBJECT,)
    evidence = (REQUEST,) + (() if branch else (CONTEXT,)) + (
        () if initial else (PREDECESSOR,)
    ) + subjects
    fields = dict(
        kind=kind, intent_request_identity=REQUEST, evidence_identities=evidence,
        predecessor_identity=None if initial else PREDECESSOR,
        context_identity=None if branch else CONTEXT,
        work_plan_identity=PLAN if kind in PLAN_KINDS else None,
        step_ref=STEP if kind in PLAN_KINDS - {K.BINDING_MATERIAL, K.BINDING_EVALUATION} else None,
        subject_identities=subjects,
    )
    fields.update(changes)
    return Opportunity(**fields)


@pytest.mark.parametrize("kind", tuple(K))
def test_every_kind_is_conditional(kind):
    value = example(kind)
    assert type(value.transition_class) is C
    assert {H.VERIFY_SOURCE_COVERAGE, H.VERIFY_SNAPSHOT, H.VERIFY_ADMISSION_PROVENANCE,
            H.VERIFY_ACTIVE_TIP, H.VERIFY_CURRENT_AUTHORITY} <= set(value.host_obligations)
    assert not hasattr(value, "execution_authorized")
    assert not hasattr(value, "ready")
    assert not hasattr(value, "canonical_bytes")


def test_frozen_and_deterministic():
    value = example(semantic_blockers=("Z", "A"), required_material=(P.OUTCOME_EVIDENCE, P.AUTHORIZATION))
    assert value == replace(value, evidence_identities=value.evidence_identities[::-1],
                            semantic_blockers=("A", "Z"), required_material=value.required_material[::-1])
    with pytest.raises(FrozenInstanceError):
        value.kind = K.INITIAL_PROPOSAL
    assert value.semantic_blockers == ("A", "Z")


@pytest.mark.parametrize("changes", [
    {"kind": "initial_attempt"},
    {"intent_request_identity": "request"},
    {"context_identity": "context"},
    {"predecessor_identity": None},
    {"work_plan_identity": None},
    {"step_ref": None},
    {"step_ref": "step"},
    {"evidence_identities": (REQUEST, CONTEXT, PREDECESSOR)},
    {"evidence_identities": (REQUEST, CONTEXT, PREDECESSOR, SUBJECT, SUBJECT)},
    {"evidence_identities": [REQUEST, CONTEXT, PREDECESSOR, SUBJECT]},
    {"subject_identities": (SUBJECT, SUBJECT)},
    {"semantic_blockers": ("",)},
    {"semantic_blockers": (" X",)},
    {"semantic_blockers": ("A\nB",)},
    {"semantic_blockers": ("X" * 1025,)},
    {"semantic_blockers": ("A", "A")},
    {"required_material": ("authorization",)},
    {"required_material": (P.AUTHORIZATION, P.AUTHORIZATION)},
])
def test_reject_invalid_shape(changes):
    # use dataclass replacement so invalid kind is not used in fixture construction
    with pytest.raises(ValidationError):
        replace(example(), **changes)


def test_branch_preparation_never_invents_context():
    value = example(K.SUCCESSOR_BRANCH_PREPARATION, required_material=(P.CONTEXT_SELECTION,))
    assert value.context_identity is None
    assert H.VERIFY_CONTINUATION_CONSUMPTION in value.host_obligations
    with pytest.raises(ValidationError, match="context scope"):
        replace(value, context_identity=CONTEXT)
    with pytest.raises(ValidationError, match="subject"):
        replace(value, subject_identities=())


def test_successor_proposal_requires_disclosure_and_commitment():
    value = example(K.SUCCESSOR_PROPOSAL)
    assert value.transition_class is C.COGNITIVE
    assert {H.VERIFY_DISCLOSURE, H.VERIFY_PROVIDER_COMMITMENT,
            H.VERIFY_CONTINUATION_CONSUMPTION} <= set(value.host_obligations)


def test_attempt_is_not_use_admission_or_dispatch():
    value = example(semantic_blockers=("ATTEMPT_ALREADY_EXISTS",))
    assert value.transition_class is C.MECHANICAL
    assert H.VERIFY_ATTEMPT_USE_AND_DISPATCH in value.host_obligations
    assert H.VERIFY_GOVERNANCE_RECEIPT in value.host_obligations
    assert not hasattr(value, "retry_authorized")


def test_admission_and_adjudication_are_distinct():
    assert H.EXPLICIT_ADMISSION in example(K.SUCCESSOR_ADMISSION).host_obligations
    assert H.EXPLICIT_ADJUDICATION in example(K.SUCCESSOR_ADJUDICATION).host_obligations
    assert example(K.SUCCESSOR_ADMISSION).transition_class is C.ADMISSION
    assert example(K.SUCCESSOR_ADJUDICATION).transition_class is C.ADJUDICATION


def test_plan_identity_is_not_claimed_as_independently_selected():
    value = example()
    assert value.work_plan_identity == PLAN
    assert PLAN not in value.evidence_identities


def test_initial_scope_and_subjects():
    value = example(K.INITIAL_PROPOSAL)
    with pytest.raises(ValidationError):
        replace(value, predecessor_identity=PREDECESSOR)
    with pytest.raises(ValidationError):
        replace(value, subject_identities=(SUBJECT,))
    with pytest.raises(ValidationError):
        replace(example(K.INITIAL_ADMISSION), subject_identities=())
