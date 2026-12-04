# Canonical encoding performance P1

Baseline d0ed6fef7bdb9ea683db0f1825f53bb332c29b6f.
Original canonical.py blob 89a86b16290b9458906b3d27556bce3b0db937c1.
Multi-cycle development profile SHA-256
5eb203229f8f78d20262aebc6dfefc84b599c05d49af1be8d467aaae85390e1f.
Profile showed 565784 canonical_json_bytes calls, 2729.644 cumulative
seconds out of 3019.535 profiled seconds; cProfile overhead is included.

Exact built-in str uses ASCII metadata / compiled surrogate search and
compiled escape substitution. Escape replacements preserve the M1.2
long lowercase control escapes, raw Unicode scalar characters, quotes
and backslashes. No normalization or schema changes. Mapping ordering,
recursive domain checking, parser, hashing, and str subclass iteration
fallback remain unchanged. No cache of data, identity, consent or authority.

Differential oracle is copied from the exact original encoder. Exercise
all Unicode scalars in chunks as keys and values, all surrogate code
points (three placements each), 6000 deterministic nested documents
with dict and UserDict, explicit golden escapes, unsupported domains,
str subclass iteration and parser rejection. Local isolated source
comparison (Python 3.13.5, stub exception class) reproduced exact Git
blob hashes and passed scalar/surrogate/random checks. Synthetic median
of five trials (1000 serializations/trial): ASCII 3.90x, mixed 3.69x,
escape dense 1.25x. Not a measured runtime speedup.

Acceptance: full IRR suite on pinned fast path, differential against
pinned original, microbenchmark and unchanged 418 Shell + 15 Core
regression, including two-generation cProfile. Compare like-for-like
profiled runs; do not require an arbitrary wall-time threshold for
correctness. No automatic production effects, schema migrations, main
merge, or cached currentness. Further profiling before P2/P3.
