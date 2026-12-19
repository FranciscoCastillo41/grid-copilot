---
name: adr
description: Record an architecture decision (contract change, dependency choice, model architecture, metric choice) as a numbered ADR in docs/adr.
argument-hint: "<short decision title>"
---
Decision: $ARGUMENTS

1. Next number = highest `docs/adr/NNNN-*.md` + 1, zero-padded to 4 digits.
2. Write `docs/adr/NNNN-<kebab-title>.md` with these sections, each a few sentences:
   **Status** (Proposed / Accepted / Superseded by NNNN), **Context**, **Decision**, **Alternatives considered** (at least two, with why not), **Consequences** (including what gets harder), **Verification** (how we will know it was right: a metric, benchmark or test).
3. If it changes a contract, list every consumer that must change in the same PR.
4. Leave Status as Proposed; the user accepts it.
