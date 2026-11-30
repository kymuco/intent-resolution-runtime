"""G7B.2A.1: diagnostic advancement vocabulary, not an execution contract."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TypeVar

from .errors import ValidationError
from .identity import RecordIdentity
from .intent import StableRef


class AdvancementKind(StrEnum):
    INITIAL_PROPOSAL = "initial_proposal"
    INITIAL_ADMISSION = "initial_admission"
    INITIAL_ADJUDICATION = "initial_adjudication"
    WORK_PROPOSAL = "work_proposal"
    WORK_ADMISSION = "work_admission"
    WORK_ADJUDICATION = "work_adjudication"
    BINDING_MATERIAL = "binding_material"
    BINDING_EVALUATION = "binding_evaluation"
    CAPABILITY_REQUIREMENT = "capability_requirement"
    CAPABILITY_EVALUATION = "capability_evaluation"
    GOVERNANCE_PROPOSAL = "governance_proposal"
    GOVERNANCE_REVIEW = "governance_review"
    AUTHORIZATION_MATERIALIZATION = "authorization_materialization"
    INITIAL_ATTEMPT = "initial_attempt"
    OUTCOME_RECONCILIATION = "outcome_reconciliation"
    MATERIAL_UNCERTAINTY_REVIEW = "material_uncertainty_review"
    CONTINUATION_REENTRY = "continuation_reentry"
    SUCCESSOR_BRANCH_PREPARATION = "successor_branch_preparation"
    SUCCESSOR_PROPOSAL = "successor_proposal"
    SUCCESSOR_ADMISSION = "successor_admission"
    SUCCESSOR_ADJUDICATION = "successor_adjudication"


class TransitionClass(StrEnum):
    MATERIAL = "material"
    MECHANICAL = "mechanical"
    COGNITIVE = "cognitive"
    ADMISSION = "admission"
    ADJUDICATION = "adjudication"
    GOVERNANCE = "governance"
    RECONCILIATION = "reconciliation"


class AdvancementPrerequisite(StrEnum):
    CONTEXT_SELECTION = "context_selection"
    CONTINUATION_SELECTION = "continuation_selection"
    BINDING_RULE = "binding_rule"
    BINDING_INPUT = "binding_input"
    CAPABILITY_REQUIREMENT = "capability_requirement"
    CAPABILITY_CATALOG = "capability_catalog"
    AUTHORIZATION = "authorization"
    OUTCOME_EVIDENCE = "outcome_evidence"


class HostObligation(StrEnum):
    VERIFY_SOURCE_COVERAGE = "verify_source_coverage"
    VERIFY_SNAPSHOT = "verify_snapshot"
    VERIFY_ADMISSION_PROVENANCE = "verify_admission_provenance"
    VERIFY_ACTIVE_TIP = "verify_active_tip"
    VERIFY_CURRENT_AUTHORITY = "verify_current_authority"
    VERIFY_DISCLOSURE = "verify_disclosure"
    VERIFY_PROVIDER_COMMITMENT = "verify_provider_commitment"
    EXPLICIT_ADMISSION = "explicit_admission"
    EXPLICIT_ADJUDICATION = "explicit_adjudication"
    VERIFY_GOVERNANCE_RECEIPT = "verify_governance_receipt"
    VERIFY_ATTEMPT_USE_AND_DISPATCH = "verify_attempt_use_and_dispatch"
    VERIFY_CONTINUATION_CONSUMPTION = "verify_continuation_consumption"
    VERIFY_EFFECT_EVIDENCE = "verify_effect_evidence"


# Classes describe proposed operations, never who is authorized to perform them.
_CLASSES = {
    AdvancementKind.INITIAL_PROPOSAL: TransitionClass.COGNITIVE,
    AdvancementKind.INITIAL_ADMISSION: TransitionClass.ADMISSION,
    AdvancementKind.INITIAL_ADJUDICATION: TransitionClass.ADJUDICATION,
    AdvancementKind.WORK_PROPOSAL: TransitionClass.MATERIAL,
    AdvancementKind.WORK_ADMISSION: TransitionClass.ADMISSION,
    AdvancementKind.WORK_ADJUDICATION: TransitionClass.ADJUDICATION,
    AdvancementKind.BINDING_MATERIAL: TransitionClass.MATERIAL,
    AdvancementKind.BINDING_EVALUATION: TransitionClass.MECHANICAL,
    AdvancementKind.CAPABILITY_REQUIREMENT: TransitionClass.MATERIAL,
    AdvancementKind.CAPABILITY_EVALUATION: TransitionClass.MECHANICAL,
    AdvancementKind.GOVERNANCE_PROPOSAL: TransitionClass.MECHANICAL,
    AdvancementKind.GOVERNANCE_REVIEW: TransitionClass.GOVERNANCE,
    AdvancementKind.AUTHORIZATION_MATERIALIZATION: TransitionClass.ADMISSION,
    AdvancementKind.INITIAL_ATTEMPT: TransitionClass.MECHANICAL,
    AdvancementKind.OUTCOME_RECONCILIATION: TransitionClass.RECONCILIATION,
    AdvancementKind.MATERIAL_UNCERTAINTY_REVIEW: TransitionClass.RECONCILIATION,
    AdvancementKind.CONTINUATION_REENTRY: TransitionClass.ADMISSION,
    AdvancementKind.SUCCESSOR_BRANCH_PREPARATION: TransitionClass.MATERIAL,
    AdvancementKind.SUCCESSOR_PROPOSAL: TransitionClass.COGNITIVE,
    AdvancementKind.SUCCESSOR_ADMISSION: TransitionClass.ADMISSION,
    AdvancementKind.SUCCESSOR_ADJUDICATION: TransitionClass.ADJUDICATION,
}
_INITIAL = frozenset((
    AdvancementKind.INITIAL_PROPOSAL, AdvancementKind.INITIAL_ADMISSION,
    AdvancementKind.INITIAL_ADJUDICATION,
))
_WORK = frozenset((
    AdvancementKind.WORK_PROPOSAL, AdvancementKind.WORK_ADMISSION,
    AdvancementKind.WORK_ADJUDICATION,
))
_SUCCESSOR = frozenset((
    AdvancementKind.SUCCESSOR_BRANCH_PREPARATION, AdvancementKind.SUCCESSOR_PROPOSAL,
    AdvancementKind.SUCCESSOR_ADMISSION, AdvancementKind.SUCCESSOR_ADJUDICATION,
))
_LIFECYCLE = frozenset((
    AdvancementKind.OUTCOME_RECONCILIATION,
    AdvancementKind.MATERIAL_UNCERTAINTY_REVIEW,
    AdvancementKind.CONTINUATION_REENTRY,
))
_PLAN = frozenset((
    AdvancementKind.BINDING_MATERIAL, AdvancementKind.BINDING_EVALUATION,
    AdvancementKind.CAPABILITY_REQUIREMENT, AdvancementKind.CAPABILITY_EVALUATION,
    AdvancementKind.GOVERNANCE_PROPOSAL, AdvancementKind.GOVERNANCE_REVIEW,
    AdvancementKind.AUTHORIZATION_MATERIALIZATION, AdvancementKind.INITIAL_ATTEMPT,
))
_STEP = _PLAN - {AdvancementKind.BINDING_MATERIAL, AdvancementKind.BINDING_EVALUATION}
_SUBJECT_REQUIRED = frozenset((
    AdvancementKind.INITIAL_ADMISSION, AdvancementKind.INITIAL_ADJUDICATION,
    AdvancementKind.WORK_ADMISSION, AdvancementKind.WORK_ADJUDICATION,
    AdvancementKind.GOVERNANCE_REVIEW, AdvancementKind.AUTHORIZATION_MATERIALIZATION,
)) | _SUCCESSOR | _LIFECYCLE

_T = TypeVar("_T")


def _normalized(values: tuple[_T, ...], expected: type[_T], field: str) -> tuple[_T, ...]:
    if type(values) is not tuple or any(type(value) is not expected for value in values):
        raise ValidationError(field + " requires an exact typed tuple")
    if len(values) != len(set(values)):
        raise ValidationError("duplicate " + field)
    return tuple(sorted(values, key=str))


@dataclass(frozen=True, slots=True)
class AdvancementOpportunity:
    """Conditional diagnostic of a selected slice, not a verified frontier.

    Only the later analyzer can establish semantic relevance by native replay.
    The context identifies the observed branch, not newly authorized disclosure.
    A WorkPlan identity can be nested in admitted material; evidence identities
    identify independently selected records, not every embedded anchor.
    No canonical IR record, capability grant, scheduling order or executable
    token is produced. This type has no authority-bearing serialization.
    """

    kind: AdvancementKind
    intent_request_identity: RecordIdentity
    evidence_identities: tuple[RecordIdentity, ...]
    predecessor_identity: RecordIdentity | None = None
    context_identity: RecordIdentity | None = None
    work_plan_identity: RecordIdentity | None = None
    step_ref: StableRef | None = None
    subject_identities: tuple[RecordIdentity, ...] = ()
    semantic_blockers: tuple[str, ...] = ()
    required_material: tuple[AdvancementPrerequisite, ...] = ()

    def __post_init__(self) -> None:
        if type(self.kind) is not AdvancementKind:
            raise ValidationError("exact AdvancementKind required")
        if type(self.intent_request_identity) is not RecordIdentity:
            raise ValidationError("exact request identity required")
        for name in ("predecessor_identity", "context_identity", "work_plan_identity"):
            value = getattr(self, name)
            if value is not None and type(value) is not RecordIdentity:
                raise ValidationError("exact identity required: " + name)
        if self.step_ref is not None and type(self.step_ref) is not StableRef:
            raise ValidationError("exact step reference required")
        for name, expected in (
            ("evidence_identities", RecordIdentity),
            ("subject_identities", RecordIdentity),
            ("semantic_blockers", str),
            ("required_material", AdvancementPrerequisite),
        ):
            object.__setattr__(self, name, _normalized(getattr(self, name), expected, name))
        if any(not item or len(item) > 1024 or item != item.strip() or not item.isprintable()
               for item in self.semantic_blockers):
            raise ValidationError("invalid diagnostic blocker")

        if (self.predecessor_identity is None) != (self.kind in _INITIAL):
            raise ValidationError("predecessor scope mismatch")
        if (self.context_identity is None) != (self.kind is AdvancementKind.SUCCESSOR_BRANCH_PREPARATION):
            raise ValidationError("context scope mismatch")
        if (self.work_plan_identity is not None) != (self.kind in _PLAN):
            raise ValidationError("WorkPlan scope mismatch")
        if (self.step_ref is not None) != (self.kind in _STEP):
            raise ValidationError("WorkStep scope mismatch")
        if self.kind in _SUBJECT_REQUIRED and not self.subject_identities:
            raise ValidationError("exact subject identities required")
        if self.kind is AdvancementKind.INITIAL_PROPOSAL and self.subject_identities:
            raise ValidationError("initial proposal cannot select candidate subjects")

        anchors = {self.intent_request_identity, *self.subject_identities}
        for value in (self.predecessor_identity, self.context_identity):
            if value is not None:
                anchors.add(value)
        if not anchors.issubset(self.evidence_identities):
            raise ValidationError("selected anchor missing from evidence identities")

    @property
    def transition_class(self) -> TransitionClass:
        return _CLASSES[self.kind]

    @property
    def host_obligations(self) -> tuple[HostObligation, ...]:
        obligations = {
            HostObligation.VERIFY_SOURCE_COVERAGE,
            HostObligation.VERIFY_SNAPSHOT,
            HostObligation.VERIFY_ADMISSION_PROVENANCE,
            HostObligation.VERIFY_ACTIVE_TIP,
            HostObligation.VERIFY_CURRENT_AUTHORITY,
        }
        if self.transition_class is TransitionClass.COGNITIVE or self.kind is AdvancementKind.WORK_PROPOSAL:
            obligations.update((HostObligation.VERIFY_DISCLOSURE, HostObligation.VERIFY_PROVIDER_COMMITMENT))
        if self.transition_class is TransitionClass.ADMISSION:
            obligations.add(HostObligation.EXPLICIT_ADMISSION)
        if self.transition_class is TransitionClass.ADJUDICATION:
            obligations.add(HostObligation.EXPLICIT_ADJUDICATION)
        if self.kind in (AdvancementKind.GOVERNANCE_REVIEW, AdvancementKind.AUTHORIZATION_MATERIALIZATION,
                         AdvancementKind.INITIAL_ATTEMPT):
            obligations.add(HostObligation.VERIFY_GOVERNANCE_RECEIPT)
        if self.kind in _SUCCESSOR or self.kind is AdvancementKind.CONTINUATION_REENTRY:
            obligations.add(HostObligation.VERIFY_CONTINUATION_CONSUMPTION)
        if self.kind in _LIFECYCLE or self.kind is AdvancementKind.INITIAL_ATTEMPT:
            obligations.add(HostObligation.VERIFY_ATTEMPT_USE_AND_DISPATCH)
        if self.kind in _LIFECYCLE:
            obligations.add(HostObligation.VERIFY_EFFECT_EVIDENCE)
        return tuple(sorted(obligations, key=str))


__all__ = (
    "AdvancementKind", "TransitionClass", "AdvancementPrerequisite",
    "HostObligation", "AdvancementOpportunity",
)
