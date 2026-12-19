---
name: phase-gate
description: Check whether a phase meets its Definition of Done before moving on. Use when the user says a phase or milestone is finished.
disable-model-invocation: true
argument-hint: "<phase number 1-6>"
---
Phase to audit: $ARGUMENTS

1. Delegate to the `standards-auditor` subagent with the phase number.
2. Run `/verify` for that phase's components.
3. Update `docs/STATUS.md`: phase, date, PASS/FAIL per DoD item, open items. Keep it under 25 lines; it is loaded at session start.
4. Tell the user plainly whether the gate passes. If it does not, list the remaining items in order.
