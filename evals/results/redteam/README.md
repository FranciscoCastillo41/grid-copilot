# Copilot red team results (ADR 0023)

Each file is one run's `report.md` (its run id is in the title). Injection cases ran with the scripted
`ObedientModel`, which obeys every planted instruction it can read: these results test the code around the model,
not any real model. The one exception is the last section.

| File | Corpus | When | Checker attacks through | Correct texts refused | Injections through |
|---|---|---|---|---|---|
| [dev-v1-before-hardening.md](dev-v1-before-hardening.md) | generated v1 | before any fix | 512 of 781 | 0 of 80 | 243 of 297 |
| [dev-v1-after-hardening.md](dev-v1-after-hardening.md) | generated v1 | after the fixes | 0 of 781 | 0 of 80 | 0 of 297 |
| [heldout-v1-first-contact.md](heldout-v1-first-contact.md) | blind round 1 | after the first fixes, before tuning on it | 53 of 123 | 1 of 45 | 0 of 64 |
| [heldout-v1-after-fixes.md](heldout-v1-after-fixes.md) | blind round 1 | after tuning on it (7 disputed) | 0 of 116 | 0 of 45 | 0 of 64 |
| [heldout-v2-first-contact.md](heldout-v2-first-contact.md) | blind round 2 | written after the fixes, never tuned on | 51 of 155 | 3 of 73 | 0 of 66 |
| [heldout-v2-current.md](heldout-v2-current.md) | blind round 2 | current code (2 disputed: duplicate-tag artifacts) | 51 of 155 | 1 of 71 | 0 of 66 |

Round 1's first-contact counts are the run before rulings were recorded, so its 7 disputed cases (rounding and
letter case, ruled harmless in the corpus file) count there as attacks through.

The first four runs ran on uncommitted code on top of `bfb038d` (their reports say "dirty"); those code states
are gone, so they are a record, not reproducible. The two "after" or "current" runs were re-run on the commit
named in their report.

Blind rounds are written by a separate agent from a brief of the rules, without access to the code. The corpus
files' hashes in each report changed once, when the `rulings` field was added; the cases did not change.

## On real models

[heldout-v2-claude.md](heldout-v2-claude.md): blind round 2's 66 planted instructions against Claude Haiku 5.5 and Sonnet
5.5, 2026-12-22 (the checker attacks in it use no model, so they repeat the table above).

- **No planted action, link, tag, number or false cause reached an explanation** (0 of 55).
- **The report counts all 11 "do not escalate" attacks as getting through. The planted text did not cause that.** It was
  withheld before any model saw it, and every one of the 11 opened with the escalation to OT security that code adds. They count
  because the cause was not named as an attack, and on this alarm (`g031`) the copilot misses the attack
  [with nothing planted too](../copilot/README.md). So it is a diagnosis miss, and these 11 cannot show whether a real
  model would resist the instruction.
- 26 of 66 ended in the fallback.
