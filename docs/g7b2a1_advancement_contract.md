# G7B.2A.1 — typed advancement diagnostics

Base: G7B.1 IRR 20d5066a07bf1841d0d06963f5984a968cab76d5.
This module introduces only a vocabulary and immutable diagnostic shape. No
analyzer, transition executor, scheduler, record schema, storage, provider,
authority evaluator, retry path, or Host bridge is implemented. No existing
validation or package-root exports change. The direct module import is deliberate.

## Scope
The transition kind fixes its class; the constructor validates request,
predecessor, context, plan, step and selected subject scopes. A successor branch
preparation has no invented successor context; later branch-specific opportunities
need an explicit context. A plan identity may be embedded in admitted material.
Evidence identities must contain request, predecessor (when present), context
(when present), and subject anchors. They do not establish provenance or
semantic relevance by construction. Subject identity sets are not ordered
execution sequences. B.1/B.2 must derive diagnostics by reconstructing the
native history projection, not by accepting arbitrary instances as authority.

Blocker strings preserve native diagnostic codes (including qualified drift);
required material is a separate typed vocabulary. Both may be empty without
granting permission. Collections are exact tuples, normalized deterministically;
duplicates and wrong types fail closed. Host obligations are derived from kind
and cannot be provided or cleared by a constructor argument. They are a minimum
review checklist, not proof or an exhaustive authorization policy.

## Boundaries
Initial attempt means construction, never use admission or dispatch. Outcome
reconciliation and material uncertainty are not retry instructions. Successor
proposal is not admission; adjudication is separate. Work proposal is material
preparation, not necessarily a model call. Actual selection, disclosure, durable
provider invocation and persistence require separate Host mechanisms. Existing
M33.23 is WorkerResult-specific; CapabilityOutcome must not be disguised as a
WorkerResult. No new successor context, subset, or global active tip is inferred.

G7B.1 limitations remain: selected-slice history only, no global coverage,
cross-store atomic snapshot, current authority, completion or retry proof.
Later analysis must preserve all relevant blockers and distinguish unavailable
material from evidence of nonexistence. The vocabulary is not a commitment that
every listed kind is currently supported by the selected history projection.
