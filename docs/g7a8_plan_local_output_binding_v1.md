# G7A.8A–B — Plan-local output admission and binding v1

## Scope

An internal WorkPlan symbolic slot has exactly one producer and a consumer
that depends transitively on that producer. Existing WorkPlan validation
already establishes these structural facts. M2.2 WorkBindingFrontier and
its external-symbol-only invariant are unchanged.

This module supplies neutral IR records, not a Runplane implementation,
scheduler, durable ledger, or provider-specific semantic verifier.

## A. Explicit result material

1. An external trusted host reads the original durable CapabilityOutcome.
2. It proposes CandidatePlanOutput for one matched WorkOutput, referencing
   exact supporting evidence, the proposed text value and proposal occurrence.
3. An explicit admitter may return AdmittedPlanOutput for that exact
   candidate, resolver and admission occurrence, or decline.
   Its assessment identity points to separate external assessment material.
   The trusted host must authenticate and retain the assessment and verify
   the actual value/evidence relationship; the neutral IRR cannot infer it
   from free text, a checksum or successful protocol alone.
4. The records are canonical, closed types and can be replayed from bytes.
   Deserialization is validation of structure, not proof of admission or
   durability.

V1 requires a normal protocol and no known failed completion, supporting
evidence with the exact producer scope, an exact matched output and nonempty
Unicode text. UNKNOWN completion/effect certainty is not rewritten.

## B. Explicit plan-local binding

The exact admitted output and named symbolic consumer input determine a
single-source BindingRule proposal. The existing BindingRule admission
mechanism remains explicit. An admitted exact rule and admitted output
produce an existing PLAN_LOCAL_OUTPUT BindingInput and the existing
evaluate_binding result (BoundValue). No alternative source or fallback
is considered. The BindingInput source identity is the output admission,
and its evidence identities bind the original Outcome, exact OutcomeEvidence
and separate assessment. V1 refuses cross-WorkStep-scope transfer and does
not coerce arbitrary typed values into strings.

PlanLocalBinding retains the exact admitted output, admitted rule, consumer
step/input and BoundValue. Construction and deserialization recompute the
binding and require exact equality. The caller must independently anchor
these canonical identities and verify the admission records against trusted
history. There is no implicit persistence.

## C. Explicitly out of scope

Neither a result admission nor a PlanLocalBinding establishes that a
producer's completion contract is satisfied, that its possible effects
are reconciled, or that a consumer is ready or authorized. A later
readiness frontier must account for all dependency states, external and
internal inputs, exact current admissions, and competing active outputs
or bindings (never last-writer-wins). It must not insert a local value
into M2.2's external WorkBindingFrontier.

The original G7A.7 Outcome remains immutable. In HDE the next boundary
must independently assess the exact admitted operation's observed value
and its dependency policy, persist/replay admission records, then feed
a new separate local-binding/readiness frontier to M33.9. No new
Attempt, Authorization, dispatch or CWA invocation belongs to A–B.
