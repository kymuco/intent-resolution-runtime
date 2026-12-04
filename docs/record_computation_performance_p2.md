# G7B IRR Runtime Performance P2 — content-witness record computation

Parent: 0d4d4ad20abb86a1cfe299233a3ce5c48ab682d5 (P1).
P1 full IRR 1256 passed, two-generation development 5 passed, not full
Shell acceptance. P1 profile SHA-256
b4aef1dd4451e8c8e734e1263d7acb41a9d5a4398784d92ad21ddf72282e6af9.
565784 canonical calls remained after P1, 626.239 cumulative seconds.

## Design
One private inherited slot for a memo of a pure calculation, not a schema
field or shared cache. Opt in exactly CapabilityMatch, CapabilityRequirement,
CapabilityMatchEvaluation, WorkProposal, GovernanceDecision, Authorization,
CapabilityAttempt, CapabilityOutcome, ContinuationInput. Other record types
retain the prior path.

Every use obtains fresh to_primitive() and snapshots only exact built-in
dict (exact str keys), list/tuple and str. Objects and arrays have distinct
structural tags. The snapshot is immutable and contains no aliases to
mutable containers. Only equality of the full fresh content witness admits a
hit. It is not a hash-only or id(object) key. On miss encode the private
snapshot via the unchanged P1 serializer, hash exact bytes, retain at most
one successful pair and witness per instance. A fresh RecordIdentity is
constructed from the cached digest; callers do not receive a shared cached
identity object. Unsupported container/string subtypes and excessive
witness size use P1 fallback. Limits: 16384 witness nodes (including keys),
256 KiB canonical bytes retained per record. Not a process-wide memory bound.
A reordered mapping may miss, never change canonical bytes.

No change to constructor validation, from_primitive, to_primitive, native
history reading, currentness, Core consent, governance authority, ledger
generation, or dispatch. A dataclass frozen flag alone is NOT trusted.
Even semantic field changes via object.__setattr__ produce a different
fresh witness. Arbitrary Python code execution, modification of the private
memo slot, or monkeypatching trusted serialization code is outside the
contract. Not a sandbox or atomic multi-source fence.

23 new tests: all nine actual record roots with direct encoder equality,
roundtrip, semantic field mutation, copy/replace/pickle, returned identity
and mutable primitive aliases, actual warm reuse, structural tags,
nonstandard types, invalid values, per-instance size limits, nonopted record.
No canonical wire/version changes. Synthetic local frozen-record benchmark
uses exact P1 canonical.py, errors.py, identity.py and P2 helper blobs:
1000 warm identities per trial, five alternating trials; observed
5.54x ASCII, 6.01x mixed, 10.30x escape dense relative to direct P1
canonical bytes plus hash. This is not a native-record or runtime benchmark;
fresh snapshot creation and cache misses can add overhead.

Gate: full IRR suite including P1 and P2; exact native-record P1/P2
separate-process benchmark; unchanged five multi-cycle scenarios, profiled
on the same Windows Host. Final composite still requires all 418 Shell
and 15 Core cases. No production execution or main merge.
