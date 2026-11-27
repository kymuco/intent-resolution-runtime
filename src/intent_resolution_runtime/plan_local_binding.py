"""G7A.8 neutral, explicit plan-local output admission and binding.

The caller owns evidence interpretation, trusted admission and durable
history. IRR checks exact structural lineage; it never treats a provider
statement, its digest, or a successful protocol as proof of completion.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

from .binding import (
    BindingAttribution,
    BindingInput,
    BindingInputRole,
    BindingRule,
    BindingSelectionMode,
    BindingSelectionPolicy,
    BoundValue,
    SymbolicReference,
    evaluate_binding,
)
from .binding_rule_admission import AdmittedBindingRule
from .canonical import canonical_json_bytes, parse_json_object
from .context import EvidenceRelation, SourceAttribution
from .errors import SerializationError, ValidationError
from .identity import RecordIdentity, identity_for_bytes
from .intent import StableRef
from .outcome import (
    CapabilityOutcome,
    OutcomeCompletionState,
    OutcomeEvidence,
    OutcomeLifecycleState,
)
from .work import WorkPlan, WorkSymbolicInput


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValidationError(message)


def _text(value: object, field: str) -> None:
    if type(value) is not str or not value.strip() or any(
        0xD800 <= ord(ch) <= 0xDFFF for ch in value
    ):
        raise ValidationError(field + " must be nonempty Unicode text")


def _fields(value: object, schema: str, keys: set[str]) -> dict[str, Any]:
    if (type(value) is not dict or set(value) != keys | {"schema"}
            or value["schema"] != schema):
        raise SerializationError("invalid " + schema)
    return value


class _CanonicalPlanLocalRecord:
    __slots__ = ()

    def to_primitive(self) -> dict[str, object]:
        raise NotImplementedError

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.to_primitive())

    @property
    def identity(self) -> RecordIdentity:
        return identity_for_bytes(self.canonical_bytes())


@dataclass(frozen=True, slots=True)
class CandidatePlanOutput(_CanonicalPlanLocalRecord):
    """Explicit proposed textual value from one exact Outcome output slot.

    The proposed value is an external interpretation of evidence, not a fact
    inferred by IRR. No binding can consume this unadmitted record.
    """

    SCHEMA: ClassVar[str] = "irr.candidate_plan_output.v1"

    outcome: CapabilityOutcome
    output_name: str
    evidence_ref: StableRef
    value: str
    proposer_ref: StableRef
    proposal_event_ref: StableRef

    def __post_init__(self) -> None:
        _require(type(self.outcome) is CapabilityOutcome, "exact Outcome required")
        for ref in (self.evidence_ref, self.proposer_ref, self.proposal_event_ref):
            _require(type(ref) is StableRef, "exact output attribution refs required")
        _text(self.output_name, "output name")
        _text(self.value, "output value")
        attempt = self.outcome.attempt
        _require(
            self.outcome.lifecycle.state is OutcomeLifecycleState.NORMAL_PROTOCOL_COMPLETED
            and self.outcome.completion.state is not OutcomeCompletionState.NOT_SATISFIED,
            "output admission v1 requires normal protocol without known failed completion",
        )
        _require(
            self.proposal_event_ref not in (
                attempt.attribution.attempt_event_ref,
                self.outcome.attribution.outcome_event_ref,
            ),
            "output proposal must be a distinct occurrence",
        )
        evidence = self.evidence
        _require(evidence.scope == attempt.work_step.scope, "foreign output evidence scope")
        _require(evidence.relation is EvidenceRelation.SUPPORTS, "non-supporting output evidence")
        symbol = self.symbolic_reference
        match = attempt.capability_match
        output_matches = tuple(
            item for item in match.output_matches
            if item.work_output_name == self.output_name
        )
        _require(len(output_matches) == 1, "output must have exact CapabilityOutputMatch")
        descriptor = tuple(
            item for item in match.catalog_snapshot.descriptors
            if item.capability_ref == match.capability_ref
            and item.identity == match.capability_contract_identity
        )
        _require(len(descriptor) == 1, "exact matched descriptor required")
        contracts = tuple(
            item for item in descriptor[0].output_contracts
            if item.output_ref == output_matches[0].descriptor_output_ref
        )
        _require(len(contracts) == 1 and contracts[0].semantic_type == symbol.semantic_type,
                 "output contract semantics differ")

    @property
    def evidence(self) -> OutcomeEvidence:
        values = tuple(
            item for item in self.outcome.evidence if item.evidence_ref == self.evidence_ref
        )
        _require(len(values) == 1, "exact Outcome evidence required")
        return values[0]

    @property
    def symbolic_reference(self) -> SymbolicReference:
        outputs = tuple(
            item for item in self.outcome.attempt.work_step.outputs
            if item.name == self.output_name
        )
        _require(len(outputs) == 1, "unknown producer output")
        return outputs[0].reference

    def to_primitive(self) -> dict[str, object]:
        return {
            "schema": self.SCHEMA,
            "outcome": self.outcome.to_primitive(),
            "output_name": self.output_name,
            "evidence_ref": self.evidence_ref.to_primitive(),
            "value": self.value,
            "proposer_ref": self.proposer_ref.to_primitive(),
            "proposal_event_ref": self.proposal_event_ref.to_primitive(),
        }

    @classmethod
    def from_primitive(cls, value: object) -> CandidatePlanOutput:
        obj = _fields(value, cls.SCHEMA, {
            "outcome", "output_name", "evidence_ref", "value", "proposer_ref",
            "proposal_event_ref",
        })
        try:
            return cls(
                outcome=CapabilityOutcome.from_primitive(obj["outcome"]),
                output_name=obj["output_name"],
                evidence_ref=StableRef.from_primitive(obj["evidence_ref"], field=cls.SCHEMA + ".evidence_ref"),
                value=obj["value"],
                proposer_ref=StableRef.from_primitive(obj["proposer_ref"], field=cls.SCHEMA + ".proposer_ref"),
                proposal_event_ref=StableRef.from_primitive(obj["proposal_event_ref"], field=cls.SCHEMA + ".proposal_event_ref"),
            )
        except ValidationError as exc:
            raise SerializationError("invalid candidate plan output") from exc

    @classmethod
    def from_json_bytes(cls, data: bytes | bytearray | memoryview) -> CandidatePlanOutput:
        return cls.from_primitive(parse_json_object(data))


@dataclass(frozen=True, slots=True)
class AdmittedPlanOutput(_CanonicalPlanLocalRecord):
    """Attributable exact candidate admission, not execution or completion authority.

    assessment_identity refers to the external assessment material. Merely
    constructing or parsing this record does not authenticate that assessment.
    """

    SCHEMA: ClassVar[str] = "irr.admitted_plan_output.v1"

    candidate: CandidatePlanOutput
    resolver_ref: StableRef
    admission_event_ref: StableRef
    assessment_identity: RecordIdentity

    def __post_init__(self) -> None:
        _require(type(self.candidate) is CandidatePlanOutput, "exact output candidate required")
        _require(type(self.resolver_ref) is StableRef
                 and type(self.admission_event_ref) is StableRef, "exact admission refs required")
        _require(type(self.assessment_identity) is RecordIdentity, "assessment identity required")
        outcome = self.candidate.outcome
        _require(self.assessment_identity not in (
            outcome.identity, self.candidate.evidence.identity,
            self.candidate.identity, self.candidate.evidence.source_identity,
        ), "distinct external assessment material required")
        _require(self.admission_event_ref not in (
            self.candidate.proposal_event_ref, outcome.attribution.outcome_event_ref,
            outcome.attempt.attribution.attempt_event_ref,
        ), "output admission must be a distinct occurrence")

    def to_primitive(self) -> dict[str, object]:
        return {
            "schema": self.SCHEMA,
            "candidate": self.candidate.to_primitive(),
            "resolver_ref": self.resolver_ref.to_primitive(),
            "admission_event_ref": self.admission_event_ref.to_primitive(),
            "assessment_identity": self.assessment_identity.to_primitive(),
        }

    @classmethod
    def from_primitive(cls, value: object) -> AdmittedPlanOutput:
        obj = _fields(value, cls.SCHEMA, {
            "candidate", "resolver_ref", "admission_event_ref", "assessment_identity",
        })
        try:
            return cls(
                candidate=CandidatePlanOutput.from_primitive(obj["candidate"]),
                resolver_ref=StableRef.from_primitive(obj["resolver_ref"], field=cls.SCHEMA + ".resolver_ref"),
                admission_event_ref=StableRef.from_primitive(obj["admission_event_ref"], field=cls.SCHEMA + ".admission_event_ref"),
                assessment_identity=RecordIdentity.from_primitive(obj["assessment_identity"], field=cls.SCHEMA + ".assessment_identity"),
            )
        except ValidationError as exc:
            raise SerializationError("invalid admitted plan output") from exc

    @classmethod
    def from_json_bytes(cls, data: bytes | bytearray | memoryview) -> AdmittedPlanOutput:
        return cls.from_primitive(parse_json_object(data))


def admit_plan_output(
    candidate: CandidatePlanOutput,
    *,
    resolver_ref: StableRef,
    admission_event_ref: StableRef,
    admitter: Callable[[CandidatePlanOutput, StableRef, StableRef], AdmittedPlanOutput | None],
) -> AdmittedPlanOutput | None:
    """Explicit trusted external decision. No callback means no admission."""
    _require(type(candidate) is CandidatePlanOutput and callable(admitter),
             "exact candidate and explicit admitter required")
    _require(type(resolver_ref) is StableRef and type(admission_event_ref) is StableRef,
             "exact admission refs required")
    _require(admission_event_ref not in (
        candidate.proposal_event_ref, candidate.outcome.attribution.outcome_event_ref,
        candidate.outcome.attempt.attribution.attempt_event_ref,
    ), "output admission must be a distinct occurrence")
    result = admitter(candidate, resolver_ref, admission_event_ref)
    if result is None:
        return None
    _require(type(result) is AdmittedPlanOutput and result.candidate == candidate
             and result.resolver_ref == resolver_ref
             and result.admission_event_ref == admission_event_ref,
             "output admitter changed exact candidate or attribution")
    return result


def _slot(
    plan: WorkPlan, consumer_step_ref: StableRef, input_name: str,
    admitted_output: AdmittedPlanOutput,
) -> SymbolicReference:
    _require(type(plan) is WorkPlan and type(admitted_output) is AdmittedPlanOutput,
             "exact WorkPlan and admitted output required")
    _require(type(consumer_step_ref) is StableRef, "exact consumer ref required")
    _text(input_name, "consumer input name")
    candidate = admitted_output.candidate
    attempt = candidate.outcome.attempt
    _require(attempt.capability_evaluation.requirement.work_plan == plan,
             "foreign producer WorkPlan")
    steps = {step.step_ref: step for step in plan.steps}
    _require(consumer_step_ref in steps and consumer_step_ref != attempt.step_ref,
             "foreign consumer WorkStep")
    consumer = steps[consumer_step_ref]
    _require(consumer.scope == attempt.work_step.scope,
             "cross-scope plan-local binding is unsupported in v1")
    inputs = tuple(item for item in consumer.inputs if item.name == input_name)
    if len(inputs) != 1 or type(inputs[0]) is not WorkSymbolicInput:
        raise ValidationError("exact symbolic consumer input required")
    symbol = candidate.symbolic_reference
    _require(inputs[0].reference == symbol, "producer/consumer symbolic slot differs")
    # WorkPlan validates unique producers and transitive dependency lineage.
    return symbol


def build_plan_local_binding_rule(
    plan: WorkPlan, consumer_step_ref: StableRef, input_name: str,
    admitted_output: AdmittedPlanOutput,
) -> BindingRule:
    """Propose the fixed exact-source rule; not an admitted rule."""
    symbol = _slot(plan, consumer_step_ref, input_name, admitted_output)
    return BindingRule(
        resolved_intent_identity=plan.resolved_intent_identity,
        rule_ref=StableRef("irr.plan_local_binding_rule", admitted_output.identity.digest),
        symbolic_reference=symbol,
        allowed_input_roles=(BindingInputRole.PLAN_LOCAL_OUTPUT,),
        allowed_source_refs=(admitted_output.resolver_ref,),
        allowed_source_identities=(admitted_output.identity,),
        input_semantic_type=symbol.semantic_type,
        required_selection_scope=symbol.selection_scope,
        constraints=(),
        selection_policy=BindingSelectionPolicy(BindingSelectionMode.REQUIRE_UNIQUE),
        description="Exact admitted plan-local output only.",
        required_evidence_refs=(
            admitted_output.candidate.outcome.identity,
            admitted_output.candidate.evidence.identity,
            admitted_output.assessment_identity,
        ),
    )


def bind_admitted_plan_output(
    plan: WorkPlan, consumer_step_ref: StableRef, input_name: str,
    admitted_output: AdmittedPlanOutput,
    admitted_rule: AdmittedBindingRule,
    *,
    attribution: BindingAttribution,
) -> BoundValue:
    """Mechanical exact-source binding; no readiness or execution decision."""
    _require(type(admitted_rule) is AdmittedBindingRule, "explicit admitted BindingRule required")
    _require(type(attribution) is BindingAttribution, "exact binding attribution required")
    expected = build_plan_local_binding_rule(plan, consumer_step_ref, input_name, admitted_output)
    _require(admitted_rule.rule == expected, "admitted rule does not equal exact local output rule")
    candidate = admitted_output.candidate
    _require(admitted_rule.admission_attribution.admission_event_ref not in (
        candidate.proposal_event_ref, admitted_output.admission_event_ref,
        candidate.outcome.attribution.outcome_event_ref,
        candidate.outcome.attempt.attribution.attempt_event_ref,
    ), "rule admission must be a distinct occurrence")
    _require(attribution.binding_event_ref not in (
        candidate.proposal_event_ref, admitted_output.admission_event_ref,
        admitted_rule.admission_attribution.admission_event_ref,
        candidate.outcome.attribution.outcome_event_ref,
        candidate.outcome.attempt.attribution.attempt_event_ref,
    ), "binding evaluation must be a distinct occurrence")
    binding_input = BindingInput(
        resolved_intent_identity=plan.resolved_intent_identity,
        input_ref=StableRef("irr.plan_local_binding_input", admitted_output.identity.digest),
        attribution=SourceAttribution(admitted_output.resolver_ref, admitted_output.admission_event_ref),
        role=BindingInputRole.PLAN_LOCAL_OUTPUT,
        source_identity=admitted_output.identity,
        semantic_type=expected.input_semantic_type,
        value=candidate.value,
        selection_scope=expected.required_selection_scope,
        value_scope=candidate.outcome.attempt.work_step.scope,
        evidence_refs=expected.required_evidence_refs,
    )
    value = evaluate_binding(expected, (binding_input,), attribution=attribution)
    if type(value) is not BoundValue:
        raise ValidationError("exact local binding unexpectedly unresolved")
    return value


@dataclass(frozen=True, slots=True)
class PlanLocalBinding(_CanonicalPlanLocalRecord):
    """Replayable proof bundle for one consumer input, not a readiness grant."""

    SCHEMA: ClassVar[str] = "irr.plan_local_binding.v1"

    admitted_output: AdmittedPlanOutput
    admitted_rule: AdmittedBindingRule
    consumer_step_ref: StableRef
    input_name: str
    bound_value: BoundValue

    def __post_init__(self) -> None:
        _require(type(self.admitted_output) is AdmittedPlanOutput
                 and type(self.admitted_rule) is AdmittedBindingRule
                 and type(self.bound_value) is BoundValue,
                 "exact plan-local binding lineage required")
        plan = self.admitted_output.candidate.outcome.attempt.capability_evaluation.requirement.work_plan
        replayed = bind_admitted_plan_output(
            plan, self.consumer_step_ref, self.input_name,
            self.admitted_output, self.admitted_rule,
            attribution=self.bound_value.binding_attribution,
        )
        _require(replayed == self.bound_value, "plan-local BoundValue replay differs")

    def to_primitive(self) -> dict[str, object]:
        return {
            "schema": self.SCHEMA,
            "admitted_output": self.admitted_output.to_primitive(),
            "admitted_rule": self.admitted_rule.to_primitive(),
            "consumer_step_ref": self.consumer_step_ref.to_primitive(),
            "input_name": self.input_name,
            "bound_value": self.bound_value.to_primitive(),
        }

    @classmethod
    def from_primitive(cls, value: object) -> PlanLocalBinding:
        obj = _fields(value, cls.SCHEMA, {
            "admitted_output", "admitted_rule", "consumer_step_ref",
            "input_name", "bound_value",
        })
        try:
            return cls(
                admitted_output=AdmittedPlanOutput.from_primitive(obj["admitted_output"]),
                admitted_rule=AdmittedBindingRule.from_primitive(obj["admitted_rule"]),
                consumer_step_ref=StableRef.from_primitive(obj["consumer_step_ref"], field=cls.SCHEMA + ".consumer_step_ref"),
                input_name=obj["input_name"],
                bound_value=BoundValue.from_primitive(obj["bound_value"]),
            )
        except ValidationError as exc:
            raise SerializationError("invalid plan-local binding") from exc

    @classmethod
    def from_json_bytes(cls, data: bytes | bytearray | memoryview) -> PlanLocalBinding:
        return cls.from_primitive(parse_json_object(data))


def build_plan_local_binding(
    plan: WorkPlan, consumer_step_ref: StableRef, input_name: str,
    admitted_output: AdmittedPlanOutput,
    admitted_rule: AdmittedBindingRule,
    *,
    attribution: BindingAttribution,
) -> PlanLocalBinding:
    """Preserve both admission records and exact consumer input for cold replay."""
    value = bind_admitted_plan_output(
        plan, consumer_step_ref, input_name, admitted_output, admitted_rule,
        attribution=attribution,
    )
    return PlanLocalBinding(
        admitted_output, admitted_rule, consumer_step_ref, input_name, value,
    )


__all__ = (
    "AdmittedPlanOutput",
    "CandidatePlanOutput",
    "PlanLocalBinding",
    "admit_plan_output",
    "bind_admitted_plan_output",
    "build_plan_local_binding",
    "build_plan_local_binding_rule",
)
