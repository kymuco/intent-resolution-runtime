"""Derived WorkStep readiness over exact, externally admitted active records.

No scheduling, persistence, authorization, execution, or recovery. The Host
must authenticate the complete active history and assessment admissions.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from .attempt import AttemptBoundInput, CapabilityAttempt
from .binding import BoundValue
from .canonical import canonical_json_bytes, parse_json_object
from .capability import CapabilityEffectRequirement
from .errors import SerializationError, ValidationError
from .identity import RecordIdentity, identity_for_bytes
from .intent import StableRef
from .outcome import (
    CapabilityOutcome,
    OutcomeCompletionState,
    OutcomeEffectCertainty,
    OutcomeLifecycleState,
)
from .plan_local_binding import PlanLocalBinding
from .work import WorkPlan, WorkStep, WorkSymbolicInput
from .work_binding import WorkBindingFrontier


def _ref_key(ref: StableRef) -> tuple[str, str]:
    return ref.namespace, ref.value


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValidationError(message)


@dataclass(frozen=True, slots=True)
class AdmittedDataDependency:
    """Explicit Host-assessed data-only release for one exact dependency.

    This record does not assert producer completion or absence of effects.
    A trusted Host must independently establish that the specified data is
    sufficient for this consumer and that unresolved effects are immaterial
    to this dependency. It must retain and authenticate assessment material.
    """

    SCHEMA: ClassVar[str] = "irr.admitted_data_dependency.v1"

    work_plan_identity: RecordIdentity
    producer_outcome_identity: RecordIdentity
    consumer_step_ref: StableRef
    binding_identities: tuple[RecordIdentity, ...]
    assessment_identity: RecordIdentity
    resolver_ref: StableRef
    admission_event_ref: StableRef

    def __post_init__(self) -> None:
        for item in (self.work_plan_identity, self.producer_outcome_identity,
                     self.assessment_identity):
            _require(type(item) is RecordIdentity, "exact dependency identities required")
        for ref in (self.consumer_step_ref, self.resolver_ref, self.admission_event_ref):
            _require(type(ref) is StableRef, "exact dependency refs required")
        _require(type(self.binding_identities) is tuple and bool(self.binding_identities)
                 and all(type(item) is RecordIdentity for item in self.binding_identities),
                 "nonempty exact dependency binding identities required")
        _require(len(set(self.binding_identities)) == len(self.binding_identities),
                 "duplicate dependency binding identity")
        object.__setattr__(self, "binding_identities",
                           tuple(sorted(self.binding_identities, key=str)))
        _require(self.assessment_identity not in (
            self.work_plan_identity, self.producer_outcome_identity, *self.binding_identities,
        ), "distinct dependency assessment required")

    def to_primitive(self) -> dict[str, object]:
        return {
            "schema": self.SCHEMA,
            "work_plan_identity": self.work_plan_identity.to_primitive(),
            "producer_outcome_identity": self.producer_outcome_identity.to_primitive(),
            "consumer_step_ref": self.consumer_step_ref.to_primitive(),
            "binding_identities": [item.to_primitive() for item in self.binding_identities],
            "assessment_identity": self.assessment_identity.to_primitive(),
            "resolver_ref": self.resolver_ref.to_primitive(),
            "admission_event_ref": self.admission_event_ref.to_primitive(),
        }

    def canonical_bytes(self) -> bytes:
        return canonical_json_bytes(self.to_primitive())

    @property
    def identity(self) -> RecordIdentity:
        return identity_for_bytes(self.canonical_bytes())

    @classmethod
    def from_primitive(cls, value: object) -> AdmittedDataDependency:
        if type(value) is not dict or set(value) != {
            "schema", "work_plan_identity", "producer_outcome_identity",
            "consumer_step_ref", "binding_identities", "assessment_identity",
            "resolver_ref", "admission_event_ref",
        } or value["schema"] != cls.SCHEMA or type(value["binding_identities"]) is not list:
            raise SerializationError("invalid admitted data dependency")
        try:
            return cls(
                work_plan_identity=RecordIdentity.from_primitive(
                    value["work_plan_identity"], field="work_plan_identity"),
                producer_outcome_identity=RecordIdentity.from_primitive(
                    value["producer_outcome_identity"], field="producer_outcome_identity"),
                consumer_step_ref=StableRef.from_primitive(
                    value["consumer_step_ref"], field="consumer_step_ref"),
                binding_identities=tuple(RecordIdentity.from_primitive(
                    item, field="binding_identities") for item in value["binding_identities"]),
                assessment_identity=RecordIdentity.from_primitive(
                    value["assessment_identity"], field="assessment_identity"),
                resolver_ref=StableRef.from_primitive(value["resolver_ref"], field="resolver_ref"),
                admission_event_ref=StableRef.from_primitive(
                    value["admission_event_ref"], field="admission_event_ref"),
            )
        except ValidationError as exc:
            raise SerializationError("invalid admitted data dependency") from exc

    @classmethod
    def from_json_bytes(cls, data: bytes | bytearray | memoryview) -> AdmittedDataDependency:
        return cls.from_primitive(parse_json_object(data))


@dataclass(frozen=True, slots=True)
class WorkStepReadiness:
    """Noncanonical projection, never an admission or permission to dispatch."""

    work_plan_identity: RecordIdentity
    step_ref: StableRef
    bound_inputs: tuple[AttemptBoundInput, ...]
    blockers: tuple[str, ...]

    @property
    def ready_for_attempt(self) -> bool:
        return not self.blockers


def _data_only_allowed(outcome: CapabilityOutcome) -> bool:
    match = outcome.attempt.capability_match
    descriptor = next(item for item in match.catalog_snapshot.descriptors
                      if item.identity == match.capability_contract_identity
                      and item.capability_ref == match.capability_ref)
    return (
        outcome.lifecycle.state is OutcomeLifecycleState.NORMAL_PROTOCOL_COMPLETED
        and outcome.completion.state is not OutcomeCompletionState.NOT_SATISFIED
        and all(item.requirement is CapabilityEffectRequirement.POSSIBLE
                for item in descriptor.effects)
        and all(item.certainty in (OutcomeEffectCertainty.UNKNOWN,
                                   OutcomeEffectCertainty.CONFIRMED_NOT_OCCURRED)
                for item in outcome.effect_assessments)
    )


def _ordinary_dependency_satisfied(outcome: CapabilityOutcome) -> bool:
    match = outcome.attempt.capability_match
    descriptor = next(item for item in match.catalog_snapshot.descriptors
                      if item.identity == match.capability_contract_identity
                      and item.capability_ref == match.capability_ref)
    unavoidable = {item.effect_ref for item in descriptor.effects
                   if item.requirement is CapabilityEffectRequirement.UNAVOIDABLE}
    required = {item.requested_effect_ref for item in match.effect_matches
                if item.descriptor_effect_ref in unavoidable}
    return (
        outcome.lifecycle.state is OutcomeLifecycleState.NORMAL_PROTOCOL_COMPLETED
        and outcome.completion.state is OutcomeCompletionState.SATISFIED
        and not outcome.has_material_unknown
        and all(item.certainty is not OutcomeEffectCertainty.CONFIRMED_PARTIAL
                and (item.requested_effect_ref not in required
                     or item.certainty is OutcomeEffectCertainty.CONFIRMED_OCCURRED)
                for item in outcome.effect_assessments)
    )


def derive_work_step_readiness(
    external: WorkBindingFrontier,
    step_ref: StableRef,
    *,
    attempts: tuple[CapabilityAttempt, ...] = (),
    outcomes: tuple[CapabilityOutcome, ...] = (),
    local_bindings: tuple[PlanLocalBinding, ...] = (),
    data_dependencies: tuple[AdmittedDataDependency, ...] = (),
) -> WorkStepReadiness:
    """Derive one initial-attempt readiness from complete selected active history.

    V1 does not select among competing Attempts or Outcomes and does not
    authorize retries. Every ancestor must have exact active history and
    satisfied dependency edges. Existing historical bound inputs must still
    equal the supplied binding surface. Missing material blocks; contradictory
    or orphaned supplied material raises ValidationError.
    """
    if type(external) is not WorkBindingFrontier or type(external.work_plan) is not WorkPlan:
        raise ValidationError("exact external frontier with active WorkPlan required")
    plan = external.work_plan
    steps = {item.step_ref: item for item in plan.steps}
    _require(type(step_ref) is StableRef and step_ref in steps, "foreign readiness target")
    for records, cls in ((attempts, CapabilityAttempt), (outcomes, CapabilityOutcome),
                         (local_bindings, PlanLocalBinding),
                         (data_dependencies, AdmittedDataDependency)):
        _require(type(records) is tuple and all(type(item) is cls for item in records),
                 "exact active history tuples required")

    producer_by_slot = {
        item.reference.slot_ref: step.step_ref for step in plan.steps for item in step.outputs
    }
    by_attempt: dict[StableRef, CapabilityAttempt] = {}
    active_events: set[StableRef] = set()
    for attempt in attempts:
        _require(attempt.capability_evaluation.requirement.work_plan == plan,
                 "foreign active Attempt plan")
        _require(attempt.step_ref not in by_attempt, "competing active Attempts")
        _require(attempt.attribution.attempt_event_ref not in active_events,
                 "reused active Attempt event")
        active_events.add(attempt.attribution.attempt_event_ref)
        by_attempt[attempt.step_ref] = attempt

    by_outcome: dict[StableRef, CapabilityOutcome] = {}
    for active_outcome in outcomes:
        ref = active_outcome.attempt.step_ref
        _require(by_attempt.get(ref) == active_outcome.attempt, "orphaned or foreign Outcome")
        _require(ref not in by_outcome, "competing active Outcomes")
        _require(active_outcome.attribution.outcome_event_ref not in active_events,
                 "reused active Outcome event")
        active_events.add(active_outcome.attribution.outcome_event_ref)
        by_outcome[ref] = active_outcome

    by_input: dict[tuple[StableRef, str], PlanLocalBinding] = {}
    by_slot: dict[StableRef, RecordIdentity] = {}
    for binding in local_bindings:
        candidate = binding.admitted_output.candidate
        producer = candidate.outcome.attempt.step_ref
        _require(candidate.outcome.attempt.capability_evaluation.requirement.work_plan == plan
                 and by_outcome.get(producer) == candidate.outcome,
                 "orphaned or foreign local binding Outcome")
        key = binding.consumer_step_ref, binding.input_name
        _require(key not in by_input, "competing local bindings")
        slot = candidate.symbolic_reference.slot_ref
        previous = by_slot.get(slot)
        _require(previous is None or previous == binding.admitted_output.identity,
                 "competing admitted outputs for one slot")
        by_slot[slot] = binding.admitted_output.identity
        by_input[key] = binding

    def local_edges(consumer: WorkStep) -> dict[StableRef, tuple[str, ...]]:
        result: dict[StableRef, list[str]] = {}
        for item in consumer.inputs:
            if type(item) is WorkSymbolicInput:
                producer = producer_by_slot.get(item.reference.slot_ref)
                if producer is not None:
                    result.setdefault(producer, []).append(item.name)
        return {producer: tuple(sorted(names)) for producer, names in result.items()}

    released: set[tuple[StableRef, StableRef]] = set()
    outcome_by_identity = {item.identity: item for item in outcomes}
    admission_events: set[StableRef] = set()
    for admission in data_dependencies:
        outcome = outcome_by_identity.get(admission.producer_outcome_identity)
        if admission.work_plan_identity != plan.identity or outcome is None:
            raise ValidationError("foreign data dependency lineage")
        consumer = steps.get(admission.consumer_step_ref)
        if consumer is None:
            raise ValidationError("foreign data dependency consumer")
        producer = outcome.attempt.step_ref
        names = local_edges(consumer).get(producer, ())
        _require(bool(names), "data dependency requires exact consumed producer slots")
        bindings = tuple(by_input.get((consumer.step_ref, name)) for name in names)
        if any(item is None for item in bindings):
            raise ValidationError("data dependency missing admitted binding")
        present = tuple(item for item in bindings if item is not None)
        expected = tuple(sorted((item.identity for item in present), key=str))
        _require(expected == admission.binding_identities,
                 "data dependency binding identity set differs")
        _require(_data_only_allowed(outcome),
                 "data-only dependency not eligible for release")
        forbidden = {outcome.identity, outcome.attempt.identity, plan.identity}
        forbidden.update(item.identity for item in outcome.evidence)
        forbidden.update(item.source_identity for item in outcome.evidence)
        prior_events = {
            outcome.attribution.outcome_event_ref,
            outcome.attempt.attribution.attempt_event_ref,
        }
        for item in present:
            forbidden.update((
                item.identity, item.admitted_output.identity,
                item.admitted_output.candidate.identity,
                item.admitted_output.assessment_identity,
                item.admitted_rule.identity, item.admitted_rule.rule.identity,
                item.bound_value.identity,
                *(value.identity for value in item.bound_value.binding_inputs),
            ))
            prior_events.update((
                item.admitted_output.candidate.proposal_event_ref,
                item.admitted_output.admission_event_ref,
                item.admitted_rule.admission_attribution.admission_event_ref,
                item.bound_value.binding_attribution.binding_event_ref,
            ))
        _require(admission.assessment_identity not in forbidden,
                 "dependency assessment must be separate material")
        _require(admission.admission_event_ref not in admission_events
                 and admission.admission_event_ref not in active_events
                 and admission.admission_event_ref not in prior_events,
                 "duplicate or reused data dependency event")
        edge = consumer.step_ref, producer
        _require(edge not in released, "competing data dependency admissions")
        released.add(edge)
        admission_events.add(admission.admission_event_ref)

    external_values = {
        item.rule.symbolic_reference.slot_ref: item for item in external.bound_values
    }
    blockers: set[str] = set()
    if not external.external_binding_complete:
        blockers.add("EXTERNAL_BINDING_INCOMPLETE")
    if step_ref in by_attempt:
        blockers.add("ATTEMPT_ALREADY_EXISTS")
    # Traverse all transitive ancestors, not WorkPlan serialization order.
    relevant: set[StableRef] = set()
    pending = [step_ref]
    while pending:
        ref = pending.pop()
        if ref not in relevant:
            relevant.add(ref)
            pending.extend(steps[ref].depends_on)

    target_inputs: tuple[AttemptBoundInput, ...] = ()
    for ref in sorted(relevant, key=_ref_key):
        step = steps[ref]
        local = local_edges(step)
        dependencies = set(step.depends_on) | set(local)
        for producer in sorted(dependencies, key=_ref_key):
            outcome = by_outcome.get(producer)
            if outcome is None:
                blockers.add(f"DEPENDENCY_OUTCOME_MISSING:{ref.namespace}:{ref.value}:{producer.namespace}:{producer.value}")
            elif (not _ordinary_dependency_satisfied(outcome)
                  and (ref, producer) not in released):
                blockers.add(f"DEPENDENCY_UNRESOLVED:{ref.namespace}:{ref.value}:{producer.namespace}:{producer.value}")
        inputs: list[AttemptBoundInput] = []
        for symbol in step.inputs:
            if type(symbol) is not WorkSymbolicInput:
                continue
            bound: BoundValue | None
            if symbol.reference.slot_ref in producer_by_slot:
                local_binding = by_input.get((ref, symbol.name))
                bound = None if local_binding is None else local_binding.bound_value
            else:
                bound = external_values.get(symbol.reference.slot_ref)
            if bound is None:
                blockers.add(f"SYMBOLIC_INPUT_MISSING:{ref.namespace}:{ref.value}:{symbol.name}")
            else:
                _require(bound.rule.symbolic_reference == symbol.reference,
                         "foreign symbolic input value")
                inputs.append(AttemptBoundInput(symbol.name, bound))
        exact_inputs = tuple(sorted(inputs, key=lambda item: item.input_name))
        if ref == step_ref:
            target_inputs = exact_inputs
        elif ref in by_attempt and by_attempt[ref].bound_inputs != exact_inputs:
            blockers.add(f"HISTORICAL_INPUT_DRIFT:{ref.namespace}:{ref.value}")

    return WorkStepReadiness(plan.identity, step_ref, target_inputs, tuple(sorted(blockers)))


__all__ = ("AdmittedDataDependency", "WorkStepReadiness", "derive_work_step_readiness")
