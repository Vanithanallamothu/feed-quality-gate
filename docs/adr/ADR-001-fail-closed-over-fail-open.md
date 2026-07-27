# ADR-001: Fail closed, quarantine by default

Status: accepted

## Context

A validation gate in front of financial reporting can respond to a
suspect feed in two ways: let it through annotated (fail open) or hold
it back (fail closed). The choice decides what kind of bad day the team
has. Fail open risks wrong numbers reaching dashboards, reconciliations,
and eventually executives; fail closed risks a delayed feed and a phone
call to the sender.

## Options considered

1. Fail open with annotations.
   Pros: no delivery delays; downstream jobs never block.
   Cons: an annotation nobody reads is indistinguishable from silence;
   once a truncated feed lands in the warehouse, unwinding it means
   restating reports, and trust in every number moves with it.
2. Fail closed with quarantine (chosen).
   Pros: bad data never reaches reporting; the quarantine folder plus a
   machine-readable verdict makes every rejection reviewable and
   reprocessable; the cost of a false rejection is bounded (one delayed
   feed) while the cost of a false acceptance is not.
   Cons: a too-strict gate delays legitimate feeds, so severity must be
   tunable per check.

## Decision

Fail closed. A feed is accepted only when every reject-severity check
passes. Ambiguous signals (amount outliers) default to warn severity:
they annotate the verdict without blocking, and the policy is
configurable to reject for feeds where size discipline is contractual.
A feed the gate cannot even read is quarantined with the reason, never
skipped: one broken file must not stop the rest of the inbox, and it
must not silently vanish either.

## Consequences

- The asymmetry is priced in: delayed feed versus wrong numbers in
  reporting. In a controls environment, the second is strictly worse.
- Every rejection produces evidence (verdict JSON with per-check stats
  and bounded sample rows), so the conversation with the sender starts
  from facts, not from "your file looked wrong."
- Rejected files do not poison the duplicate ledger; a corrected
  redelivery of the same business rows is new, not a duplicate.
