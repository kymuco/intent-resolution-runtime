# G7B.1B.1 — Read-only history retrieval

The existing M3.1 HistoryRecord, HistoryQuery and HistoryPage remain unchanged.
HistoryReader is a structural get/read protocol; AdmittedHistoryRepository
keeps its existing get/read/persist surface. Neither protocol certifies the
physical read-only behavior of an implementation.

read_history_records exhausts one exposed query under explicit positive page
and record limits. It preserves canonical bytes, verifies page limits, exact
schema filters, strict identity order and continuation cursor consistency.
A nonterminal page may be short but must contain at least one record; a
continuation must equal its last record identity. An empty initial page with
no continuation is valid. An empty page after an advertised continuation is
inconsistent with the required stable view. The record budget caps each
request; a terminal page exactly at either budget is valid. Exhausted budgets
raise HistoryReadLimitError. Malformed pagination raises HistoryIntegrityError.
Reader exceptions propagate without retry or a partial success result.

Traversal relies on the reader providing a stable view and faithful pagination.
It cannot establish that an implementation omitted nothing, prove cross-store
snapshot consistency, or certify a physical read-only backend. Identity
ordering is not chronology or semantic precedence. Query exhaustion does not
establish global history completeness, active lineage, admission, current
authorization, effect certainty, or work completion.

No storage migration, filesystem access, provider invocation or new canonical
lifecycle record is introduced. Evidence assembly and production read-only
adapters belong to subsequent milestones.
