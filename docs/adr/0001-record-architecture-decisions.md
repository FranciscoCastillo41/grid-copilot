# 0001 · Record architecture decisions

**Status:** Accepted

**Context:** The project spans five languages and six phases, built largely with an AI coding agent. Decisions made in chat are lost between sessions.

**Decision:** Record significant decisions as numbered ADRs in `docs/adr/`, created with the `/adr` skill. The agent proposes; the owner accepts.

**Alternatives considered:** Decisions in PR descriptions only (hard to find later); a wiki (drifts from code).

**Consequences:** A little writing per decision; in return, any session (human or agent) can recover why the system is the way it is. ADRs double as interview material.

**Verification:** Every contract change and new heavyweight dependency in git history links an ADR.
