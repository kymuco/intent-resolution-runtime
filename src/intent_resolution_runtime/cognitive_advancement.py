"""G7B.2D.1 — offline preparation of cognitive request projections."""

from __future__ import annotations

from dataclasses import dataclass

from .advancement_analyzer import SuccessorBranchSelection, analyze_advancement
from .advancement_contract import AdvancementKind as K, AdvancementOpportunity
from .cognitive_provider import CognitiveProviderRequest, build_cognitive_provider_request
from .context import ContextEnvelope
from .errors import ValidationError
from .history_evidence import HistoryEvidenceAssembly
from .history_lineage import _decode
from .history_projection import HistorySelection
from .identity import RecordIdentity
from .intent import StableRef
from .resolution import ResolvedIntent
from .successor_cognitive_provider import (
    SuccessorCognitiveProviderRequest,
    build_successor_cognitive_provider_request,
)


@dataclass(frozen=True, slots=True)
class PreparedCognitiveRequest:
    """Local review material, not a disclosure decision or invocation receipt."""

    opportunity: AdvancementOpportunity
    successor_branch: SuccessorBranchSelection | None
    proposed_context_identities: tuple[RecordIdentity, ...]
    request: CognitiveProviderRequest | SuccessorCognitiveProviderRequest

    @property
    def limitations(self) -> tuple[str, ...]:
        return (
            "SOURCE_COVERAGE_UNVERIFIED",
            "CROSS_STORE_SNAPSHOT_UNVERIFIED",
            "HOST_ADMISSION_PROVENANCE_UNVERIFIED",
            "CURRENT_ACTIVE_TIP_UNVERIFIED",
            "CURRENT_AUTHORITY_UNVERIFIED",
            "DISCLOSURE_NOT_AUTHORIZED",
            "PROVIDER_COMMITMENT_STATE_UNVERIFIED",
            "PROVIDER_NOT_INVOKED",
            "RESULT_ADMISSION_NOT_ESTABLISHED",
        )

    @property
    def disclosure_review_surfaces(self) -> tuple[str, ...]:
        """Whole surfaces to review, not a redaction or permission mechanism."""
        common = (
            "PROVIDER_AND_INVOCATION_REFS",
            "REQUEST_AND_CONTEXT_IDENTITIES",
            "INTENT_EXPRESSION",
            "EXACT_SELECTED_CONTEXT_RECORDS",
        )
        if type(self.request) is SuccessorCognitiveProviderRequest:
            return common + (
                "PREDECESSOR_IDENTITY_AND_SEMANTICS",
                "PREDECESSOR_ASSUMPTIONS_AND_UNRESOLVED_ISSUES",
                "FULL_CONTINUATION_INPUTS_AND_NESTED_SOURCE_MATERIAL",
            )
        return common


def _replay(evidence, selection, opportunity, kind, branch):
    if type(opportunity) is not AdvancementOpportunity or opportunity.kind is not kind:
        raise ValidationError("exact matching cognitive opportunity required")
    analysis = analyze_advancement(evidence, selection, successor_branch=branch)
    if opportunity not in analysis.opportunities:
        raise ValidationError("opportunity differs from reconstructed analysis")
    if opportunity.semantic_blockers:
        raise ValidationError("cognitive opportunity has semantic blockers")
    if opportunity.required_material:
        raise ValidationError("cognitive opportunity has missing material")
    return analysis.projection


def _context_ids(values: tuple[RecordIdentity, ...]) -> tuple[RecordIdentity, ...]:
    if type(values) is not tuple or any(type(i) is not RecordIdentity for i in values):
        raise ValidationError("exact proposed context identity tuple required")
    if len(set(values)) != len(values):
        raise ValidationError("duplicate proposed context identity")
    return tuple(sorted(values, key=str))


def prepare_initial_cognitive_request(
    evidence: HistoryEvidenceAssembly,
    selection: HistorySelection,
    opportunity: AdvancementOpportunity,
    *,
    provider_ref: StableRef,
    invocation_ref: StableRef,
    proposed_context_identities: tuple[RecordIdentity, ...],
) -> PreparedCognitiveRequest:
    """Build an offline initial projection for independent Host review.

    The explicit context subset is a proposal for review, not permission to
    transmit it. The native builder validates dependency closure. Even an
    empty subset includes the original intent expression. No provider is
    accepted or invoked and no occurrence is committed.
    """
    projection = _replay(evidence, selection, opportunity, K.INITIAL_PROPOSAL, None)
    context_ids = _context_ids(proposed_context_identities)
    request = build_cognitive_provider_request(
        provider_ref=provider_ref,
        invocation_ref=invocation_ref,
        intent_request=projection.lineage.request,
        context_envelope=projection.lineage.initial_context,
        disclosed_context_identities=context_ids,
    )
    return PreparedCognitiveRequest(opportunity, None, context_ids, request)


def prepare_successor_cognitive_request(
    evidence: HistoryEvidenceAssembly,
    selection: HistorySelection,
    opportunity: AdvancementOpportunity,
    *,
    successor_branch: SuccessorBranchSelection,
    provider_ref: StableRef,
    invocation_ref: StableRef,
    proposed_context_identities: tuple[RecordIdentity, ...],
) -> PreparedCognitiveRequest:
    """Build an offline M4 request for one explicitly selected candidate-free branch.

    The native analyzer rejects foreign, consumed, ambiguous or competing
    branch material. The request includes whole selected continuation records
    (including their nested source), not merely identities. All such data
    and predecessor semantics require independent disclosure review before
    a Host may use the native provider boundary.
    """
    if type(successor_branch) is not SuccessorBranchSelection:
        raise ValidationError("exact SuccessorBranchSelection required")
    projection = _replay(evidence, selection, opportunity, K.SUCCESSOR_PROPOSAL, successor_branch)
    context_ids = _context_ids(proposed_context_identities)
    predecessor = projection.lineage.last_observed_output
    if type(predecessor) is not ResolvedIntent or predecessor.identity != successor_branch.predecessor_identity:
        raise ValidationError("exact successor predecessor required")
    entry = next(item for item in projection.resolutions
                 if item.dataflow.lifecycle.lifecycle.predecessor == predecessor)
    available = {i.identity: i for i in entry.dataflow.lifecycle.lifecycle.unconsumed_continuation_inputs}
    # Context and input scope have been checked by the analyzer, including native M4 replay.
    record = next(r for r in projection.evidence.records if r.identity == successor_branch.context_identity)
    context = _decode(record, ContextEnvelope.from_json_bytes)
    inputs = tuple(available[i] for i in successor_branch.continuation_identities)
    request = build_successor_cognitive_provider_request(
        provider_ref=provider_ref,
        invocation_ref=invocation_ref,
        intent_request=projection.lineage.request,
        predecessor=predecessor,
        context_envelope=context,
        continuation_inputs=inputs,
        disclosed_context_identities=context_ids,
    )
    return PreparedCognitiveRequest(opportunity, successor_branch, context_ids, request)


__all__ = (
    "PreparedCognitiveRequest", "prepare_initial_cognitive_request",
    "prepare_successor_cognitive_request",
)
