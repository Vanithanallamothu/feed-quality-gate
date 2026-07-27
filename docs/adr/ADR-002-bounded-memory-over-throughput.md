# ADR-002: Bounded memory over maximum throughput

Status: accepted

## Context

The gate must handle whatever size feed the upstream sends, on whatever
runner operations gives it: a laptop, a small VM, a container with a
memory limit. The benchmark exposed that the first implementation,
despite chunked CSV reading, held every row fingerprint in Python sets
and concatenated all rows for the outlier statistics: measured peak RSS
was 1,041 MB at 3 million rows and growing linearly. A 20M-row feed
would OOM a 4 GB runner.

## Options considered

1. Keep in-memory set arithmetic (fastest).
   Measured 47k rows/s end to end, but memory is O(rows): the gate's
   capacity becomes a function of the biggest feed anyone ever sends,
   which is exactly the variable the gate does not control.
2. Bloom filters for duplicate detection.
   Constant memory, but probabilistic: a false positive quarantines a
   legitimate feed with an unexplainable "duplicate" verdict. A gate
   whose evidence can be wrong forfeits the trust it exists to build.
3. Stage fingerprints into SQLite and let SQL do the set arithmetic
   (chosen), with outlier statistics accumulated as float64 arrays only.

## Decision

Option 3. Fingerprints are staged chunk by chunk into a SQLite table;
within-file and cross-file duplicate counts are SQL queries; accepted
fingerprints move to the ledger with one INSERT SELECT. Outliers keep
only per-type amount arrays (24 MB for 3M rows) plus a bounded evidence
heap.

## Consequences

- Measured on the 2-CPU benchmark container: peak gate RSS plateaus at
  257 MB from 1M through 3M rows (previously 1,041 MB and climbing),
  at a throughput cost of roughly 40 percent (47k to 25k rows/s at 3M).
- The trade is correct for this workload: 25k rows/s clears a 3M-row
  daily mega-feed in about two minutes, and the gate's memory ceiling
  is now a constant the operations team can plan around instead of a
  function of upstream behavior.
- Exact evidence is preserved: every duplicate verdict names real
  transaction ids, which the bloom-filter option could not guarantee.
