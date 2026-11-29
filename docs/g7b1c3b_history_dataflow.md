# G7B.1C.3B — Observed plan-local dataflow

Compose C3A with exact canonical CandidatePlanOutput, AdmittedPlanOutput,
PlanLocalBinding and AdmittedDataDependency records. A selected candidate
requires the exact admitted plan and separately selected outcome. An output
admission requires its separately selected candidate. A local binding requires
its separately selected output admission. Its embedded admitted rule and bound
value are validated by the existing canonical bundle replay, not silently
inserted into external binding history.

A dependency requires the exact selected producer outcome and all referenced
local bindings. The existing readiness validator checks each isolated release
against the producer attempt, outcome and exact binding set, including effect
eligibility and separate assessment material. Its readiness result is discarded:
the isolated edge is not a complete active graph. No data admission rewrites
the outcome or claims completion. Distinct historical outputs and releases
remain observations; competing active records and cross-edge constraints
must be checked during C3C full-graph readiness.

The Host independently establishes admission and provenance of each selected
admission or bundle. An embedded record can be exposed as an exact observed
record by a future adapter, but observation alone is not separate admission.
Assessment authenticity, source coverage, current authority, dispatch receipts
and retry permission are outside this projection. No new record schemas,
providers, writes, or external effects.
