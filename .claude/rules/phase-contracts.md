---
paths:
  - "contracts/**"
---
# Contracts

Before a non-trivial change here, read `docs/standards/00-cross-cutting.md` (its Non-negotiables and Definition of Done apply to every change in this directory). Run `/verify` before calling the work done.

Contracts are the interfaces between phases. A change here needs: an ADR (`/adr`), a semver bump in the schema's `version`, updated golden fixtures, and every consumer updated in the same PR. Additive optional fields are minor; anything else is major.
