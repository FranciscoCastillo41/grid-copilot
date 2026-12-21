# 0004 · Missing and bad data policy for ingest v1

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** The standard says every data-quality issue is counted and reported, never silently dropped, and the policy applied is written into the manifest. Downstream phases (windowing, model, evals) need a regular 1 Hz time axis and must never see data from the future. HAI 21.03 is clean in practice (0 duplicates, 0 gaps, 0 NaN across all 8 files; see the validation report), so v1 should be strict and simple, and visible when that changes.

**Decision:** One fixed policy, recorded in every manifest under `policy`:

| Issue | Action | Why |
|---|---|---|
| Empty or unparseable timestamp | drop row | A row with no time cannot be placed on the axis. |
| Duplicate timestamp | keep first | The first value is what an online system would have seen. |
| Out-of-order timestamp | drop row; **fail the file** after 60 in a row | Re-sorting would need the whole file in memory and could move later data earlier. Streaming order is the truth. The limit stops one far-future typo from silently emptying the rest of the file. |
| Wrong number of fields | drop row | Cannot tell which value belongs to which tag. |
| Step not a whole number of seconds | flag only | HAI should sit on a 1 Hz grid; off-grid steps point at clock problems. |
| Gap > 1 s | flag only | Filling invents data. Windowing (Phase 2) decides how to treat windows that cross a gap. |
| Non-numeric or NaN/inf cell | set null | Keeps the row and the other tags; null is explicit, unlike NaN. |
| Constant column | flag only | Constant in one file may vary in another; the model phase decides. |
| All-null column | flag only | A dead sensor; the model phase decides whether to drop the tag. |
| Out-of-range value | not checked yet | Needs per-tag ranges in `contracts/` (`docs/ROADMAP.md`). |

**Alternatives considered:**
- *Forward-fill with a limit* for gaps and nulls: common in OT, but it hides sensor dropouts that may themselves be attack signals. Planned as an opt-in policy (`docs/ROADMAP.md`).
- *Fail the whole file on any issue*: safest, but one bad row would block a 5-day file.
- *Sort by timestamp, then dedupe*: handles shuffled input, but costs full-file memory and breaks the streaming design.

**Consequences:** Output may have gaps; consumers must check `issues.gaps` in the manifest. Adding a policy option later is a minor manifest change.

**Verification:** Unit and property tests in `hai-ingest::validate` (gap detection agrees with a naive reference across random batch sizes). Every validation report lists every issue type, zeros included.
