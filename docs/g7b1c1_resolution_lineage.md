# G7B.1C.1 — Selected resolution lineage reconstruction

Reconstruct a non-canonical ResolutionLineageView from B2 evidence and exact
request/initial-context identities. The caller separately supplies identities
of resolution outputs and successor lineage records whose admission it has
established. History presence is not admission. This pure operation cannot
authenticate or prove completeness of the caller's selection. Unselected
records are not promoted, including output-shaped records. The future Host
composition must supply the complete validated selection for the intended scope.

The request, initial context, every selected record and every output's context
must be observed. Existing M1 decoders and exact canonical round trips validate
typed material. Every successor edge must have both endpoints independently
selected and observed; nested bytes alone do not establish their admission.
Continuation material embedded in an edge is structurally validated by M1,
not independently reconciled against the lifecycle repositories in C1.

The existing M2.1 single initial output and M2.4 single successor semantics
are preserved. The observed chain is determined by exact predecessor/successor
identities, not digest ordering, recency, context ordering or source priority.
Competing roots, branches, converging predecessors, reused resolution admission
occurrences and cycles fail explicitly. Missing context, endpoints or links
fail as incomplete evidence. Foreign selected records fail; unrelated
unselected observations do not become part of the chain.

An empty selection yields no observed output, not proof that no resolution
exists. The last observed output is not a verified active tip or a completion
claim. ClarificationNeed and InformationNeed remain their exact types.
C2/C3 will reconstruct existing frontiers and independently reconcile attempts,
outcomes and continuation material. No repository access, new admission,
semantic lifecycle schema, authority, effects or retry is introduced.
