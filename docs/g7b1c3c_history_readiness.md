# G7B.1C.3C — Observed WorkStep readiness

Compose C3B and the existing derive_work_step_readiness for each step of
each selected admitted plan. All selected attempts, outcomes, local bindings
and data dependencies are passed to every target validator. Nothing chooses
a preferred record or silently discards a competing observation. V1 also
rejects competing admitted outputs for one plan slot even if unbound.

The existing validator blocks initial attempts when a historical attempt is
already present and preserves independent data-only releases. This projection
additionally reports historical input drift for the attempted target itself
and conservatively blocks all steps of the affected plan on that drift.
An observed successor adds OBSERVED_SUCCESSOR_EXISTS to the predecessor's
step blockers; it does not delete the historical plan or mark it completed.

Readiness is conditional on the supplied selected graph. The Host must
establish complete scope and authenticate all admissions and assessments.
Neither absence of a successor nor a ready_for_attempt flag establishes
the current active tip, current permission, use admission, dispatch status,
retry eligibility or WorkPlan completion. Plans with no admitted work have
no step projections. Worker and dispatch receipt composition are not added
here. No storage, provider invocation or external effects.
