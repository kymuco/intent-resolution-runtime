# G7B.1B.2 — Mechanical history evidence assembly

Builds on G7B.1B.1 and M3.1 without changing their contracts.
HistoryEvidenceBatch represents a finite observation of one source view
identified by a Host-supplied StableRef. An empty observation is retained;
an omitted source is not an empty observation. The source label does not
authenticate the source or prove its completeness. Multiple views of one
physical store must use distinct source-view labels or be assembled by the
caller into one validated observation. Duplicate labels in an assembly fail.

Assembly validates exact HistoryRecord values using the existing canonical
byte/schema/identity contract. Duplicate identities within a source are
rejected; equal records across sources are merged with all source labels.
Distinct identities are retained even when their semantic claims compete.
No source priority or latest-write-wins rule exists. Records, source labels
and batches are sorted mechanically to make equivalent input permutations
produce equal immutable assemblies. A conflicting same-identity record is
an integrity failure, not an alternative record to select.

HistoryEvidenceAssembly is an in-memory, non-canonical view, not a durable
ledger, new semantic schema or admission receipt. The assembly performs no
repository reads or writes. It accepts only finite tuples; acquisition
budgets and trustworthy source provenance remain caller responsibilities.
B1 can exhaust an individual exposed query, but B2 does not prove global
coverage or a consistent cross-store snapshot. Expected source coverage,
typed semantic decoding, active lineage, conflicting admitted outputs and
frontier projection remain later milestones. No current permission,
completion, effect certainty or execution authority is inferred.
