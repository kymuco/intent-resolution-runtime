# G7A.8C — WorkStep readiness v1

Base: G7A.8A–B tested at 940045985fb6961dfae18b6bc26bc4e78cf32270
(845 tests passed on Windows). This change adds a separate derived view and
does not mutate canonical WorkPlan, WorkBindingFrontier, Outcome or Attempt.

## Inputs and trust boundary

The Host supplies the complete selected active Attempt/Outcome history,
exact external WorkBindingFrontier, canonical PlanLocalBindings, and
explicit AdmittedDataDependency records. These are already externally
authenticated admissions: structural validation or deserialization does
not authenticate them, establish durability, or authorize execution.
Missing or contradictory history must never be treated as permission.
V1 does not select among retries, competing Attempts, competing Outcomes,
or competing active output admissions. Existing Attempt blocks a new one.

## Readiness

For one target step, traverse the entire transitive ancestor subgraph.
Require external binding completeness, exact active outcomes for dependencies,
and all symbolic input values from the appropriate external or plan-local
surface. Internal binding must refer to the exact active producer outcome;
a conflicting slot admission or consumer binding is refused. Historical
ancestor Attempt bound inputs must still match the supplied binding surface.
Order-only dependencies need normal, satisfied completion, no unknown or
partial effects and confirmed occurrence of unavoidable effects.

The result is a noncanonical WorkStepReadiness projection of bound inputs
and blockers. READY means only structurally ready for initial Attempt
construction under the supplied trusted history. It is not Authorization,
Applicability, durable admission, scheduler policy, or dispatch authority.

## Data-only dependency admission

A normal provider protocol with an unknown Outcome is not sufficient.
For a named consumer that actually uses producer outputs, a trusted Host
may independently assess that the exact admitted values are sufficient
for that dependency and that unresolved effects/completion are immaterial
to that dependency. The resulting AdmittedDataDependency binds the exact
WorkPlan, active producer Outcome, consumer, all consumed local binding
identities, distinct assessment identity and admission attribution.

V1 only permits this explicit release if the matched descriptor has no
unavoidable effects, no known failed completion or interrupted protocol,
and no confirmed occurred/partial effects. This is a structural necessary
condition, not evidence that a possible effect is harmless. The Host must
verify its own policy and the assessment; a provider claim alone cannot
admit the dependency. Order-only dependencies cannot use this exception.
The original Outcome and its UNKNOWN dimensions remain immutable.

## Integration pending

G7A.7 live records remain pinned to the old IRR. The next HDE integration
must verify the original durable first Outcome, separately assess and
persist the exact output/rule/binding and any data dependency admission,
replay these records, and rederive readiness. Only then can M33.9 be
extended to consume this separate readiness surface with current Core
consent and original Authorization. No live ledger changes, re-dispatch,
new Attempt or CWA call belong to this IRR-only milestone.
