# G7B.1C.3A — Observed capability lifecycle composition

Compose the existing C2B projection with M2.4 for each observed ResolvedIntent.
The caller independently establishes admission and scope of the selected
records. Attempts require an exact selected admitted plan and capability
evaluation. Any presented Authorization must be separately selected; an
Attempt without a presented grant is still an observation, not permission.

Outcomes require their exact independently selected Attempt. The continuation
source role is separate from lifecycle selection: an Outcome source must
also be selected as Outcome; external BindingIssue, CapabilityMatchIssue and
GovernanceContinuationMaterial must match the corresponding C2A/C2B slice.
Each source and input must be independently observed. Nested source/attempt/
input bytes never establish admission or selection. M2.4 checks predecessor
and successor linkage, competing outcomes, pending outcomes and unconsumed
or ambiguous continuation inputs. Multiple observed attempts are preserved.

This capability-only projection does not reconcile worker results, plan-local
binding issue sources, use admission, dispatch commitments, bound-input
readiness, independent data dependencies, result admissions, current
authority, retry eligibility or global history completeness. Unsupported
selected source schemas fail, rather than silently dropping evidence.
No provider invocation, persistence, new admissions, or external effects.
