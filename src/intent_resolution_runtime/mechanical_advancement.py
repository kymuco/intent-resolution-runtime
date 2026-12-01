"""G7B.2C.1 — pure preparation of exact mechanical evaluation material."""

from __future__ import annotations

from dataclasses import dataclass

from .advancement_analyzer import analyze_advancement
from .advancement_contract import AdvancementKind as K, AdvancementOpportunity
from .binding import BindingAttribution, BindingInput, BindingIssue, BoundValue, evaluate_binding
from .binding_rule_admission import AdmittedBindingRule
from .capability_catalog_admission import AdmittedCapabilityCatalogSnapshot
from .capability_evaluation_derivation import (
    MechanicallyDerivedCapabilityMatchEvaluation,
    derive_mechanical_capability_match_evaluation,
)
from .capability_requirement_admission import AdmittedCapabilityRequirement
from .errors import ValidationError
from .history import HistoryIntegrityError
from .history_evidence import HistoryEvidenceAssembly
from .history_lineage import HistoryLineageIncompleteError, _decode
from .history_projection import HistorySelection
from .identity import RecordIdentity
from .intent import StableRef


@dataclass(frozen=True, slots=True)
class PreparedMechanicalEvaluation:
    """Diagnostic preparation, not admission of its result or execution authority."""

    opportunity: AdvancementOpportunity
    material_identities: tuple[RecordIdentity, ...]
    output: BoundValue | BindingIssue | MechanicallyDerivedCapabilityMatchEvaluation

    @property
    def limitations(self) -> tuple[str, ...]:
        return (
            "MATERIAL_SELECTION_AND_PROVENANCE_UNVERIFIED",
            "CURRENT_AUTHORITY_UNVERIFIED",
            "CURRENT_ACTIVE_TIP_UNVERIFIED",
            "SOURCE_COVERAGE_UNVERIFIED",
            "CROSS_STORE_SNAPSHOT_UNVERIFIED",
            "RESULT_ADMISSION_NOT_ESTABLISHED",
            "EXECUTION_NOT_AUTHORIZED",
        )


def _replay(evidence, selection, opportunity, kind):
    if type(opportunity) is not AdvancementOpportunity or opportunity.kind is not kind:
        raise ValidationError("exact matching mechanical opportunity required")
    analysis = analyze_advancement(evidence, selection)
    if opportunity not in analysis.opportunities:
        raise ValidationError("opportunity differs from reconstructed analysis")
    if opportunity.semantic_blockers:
        raise ValidationError("mechanical opportunity has semantic blockers")
    return {r.identity: r for r in analysis.projection.evidence.records}


def _observed(records, identity, cls):
    if type(identity) is not RecordIdentity:
        raise ValidationError("exact material identity required")
    record = records.get(identity)
    if record is None:
        raise HistoryLineageIncompleteError("missing explicit mechanical material: " + str(identity))
    if record.record_type != cls.SCHEMA:
        raise HistoryIntegrityError("mechanical material has wrong schema: " + str(identity))
    return _decode(record, cls.from_json_bytes)


def _ids(values):
    if type(values) is not tuple or any(type(i) is not RecordIdentity for i in values):
        raise ValidationError("exact material identity tuple required")
    if len(set(values)) != len(values):
        raise ValidationError("duplicate mechanical material identity")
    return tuple(sorted(values, key=str))


def prepare_binding_evaluation(
    evidence: HistoryEvidenceAssembly,
    selection: HistorySelection,
    opportunity: AdvancementOpportunity,
    *,
    admitted_rule_identity: RecordIdentity,
    binding_input_identities: tuple[RecordIdentity, ...],
    attribution: BindingAttribution,
) -> PreparedMechanicalEvaluation:
    """Select one pending rule and an explicit observed input set; derive only.

    The admitted wrapper must itself be observed, not synthesized from the
    bare rule in the projection. An explicit empty input set is allowed and
    native evaluation may return a BindingIssue. Neither completeness nor
    admissibility of disclosure is inferred from the supplied input set.
    """
    records = _replay(evidence, selection, opportunity, K.BINDING_EVALUATION)
    admitted = _observed(records, admitted_rule_identity, AdmittedBindingRule)
    if admitted.rule.identity not in opportunity.subject_identities:
        raise ValidationError("admitted rule is not an exact pending rule")
    inputs = tuple(_observed(records, i, BindingInput) for i in _ids(binding_input_identities))
    if any(item.resolved_intent_identity != opportunity.predecessor_identity for item in inputs):
        raise ValidationError("binding input belongs to a foreign resolution")
    result = evaluate_binding(admitted.rule, inputs, attribution=attribution)
    return PreparedMechanicalEvaluation(
        opportunity, _ids((admitted_rule_identity, *binding_input_identities)), result,
    )


def prepare_capability_evaluation(
    evidence: HistoryEvidenceAssembly,
    selection: HistorySelection,
    opportunity: AdvancementOpportunity,
    *,
    admitted_requirement_identity: RecordIdentity,
    admitted_catalog_identity: RecordIdentity,
    evaluation_event_ref: StableRef,
) -> PreparedMechanicalEvaluation:
    """Derive a match evaluation using exact observed admitted wrappers.

    Catalog choice is explicit; matching does not establish live availability
    or select an ambiguous match. No new admission or persistence is performed.
    """
    records = _replay(evidence, selection, opportunity, K.CAPABILITY_EVALUATION)
    requirement = _observed(records, admitted_requirement_identity, AdmittedCapabilityRequirement)
    catalog = _observed(records, admitted_catalog_identity, AdmittedCapabilityCatalogSnapshot)
    if (opportunity.subject_identities != (requirement.requirement.identity,)
            or requirement.requirement.work_plan.identity != opportunity.work_plan_identity
            or requirement.requirement.step_ref != opportunity.step_ref):
        raise ValidationError("admitted requirement is not the exact pending requirement")
    result = derive_mechanical_capability_match_evaluation(
        requirement, catalog, evaluation_event_ref=evaluation_event_ref,
    )
    return PreparedMechanicalEvaluation(
        opportunity, _ids((admitted_requirement_identity, admitted_catalog_identity)), result,
    )


__all__ = (
    "PreparedMechanicalEvaluation", "prepare_binding_evaluation", "prepare_capability_evaluation",
)
