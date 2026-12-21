# 0021 · Business case: a small model in code, exam results as the base, operator time as a cost

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** Phase 6 needs a one-page case whose numbers trace to eval runs or cited sources, and a check that fails
when they drift. Three choices decide what the case says: which detector result it plans on, how it counts operator
time, and which sites it covers. Each has an easy answer that flatters the product.

**Decision:**
1. **The base case pools the two one-shot exams** (HAI 22.04 and 23.05): 41 of 110 attacks caught, 2.1 false alarms
   a day. The held-out 21.03 result is only the optimistic value, because the rules were tuned on 21.03. The worse
   exam is the cautious value.
2. **Operator time on the system's alerts is a cost.** The system creates those alerts. A faster explanation makes
   the cost smaller; it is never added to the value. The hours it saves against an unexplained alert are reported
   on their own.
3. **Outage value starts from a yearly cost per plant** (EPRI and Strategic Power Systems) times an avoidable share
   times the catch rate. GE's published saving per monitored site is a comparison, not an input.
4. **The pilot gates on the avoidable share too**, the biggest guess: the other targets alone could pass while a
   fleet still loses money. Tested with all four targets exactly at their limits.
5. **Scope is one plant and a 30-plant fleet.** Substations stay out: the detector was only tested on plant data.
6. **Documents are templates filled by code.** `just business` writes them from `evals/results/*.json` and
   `inputs.py`. A test in `check-business` compares the committed files, so CI fails on drift; another refuses
   hand-typed dollar amounts and percentages in the one-page case. If new results flip the story (the base case
   pays, or the exams beat the home result), rendering stops until a person rewrites the words. Standard library only at run time.

**Alternatives considered:**
- *Plan on the best result (84% caught, 0.36 false alarms a day):* a better story, but the exams already showed it
  does not hold on a changed plant.
- *Plan on the 22.04 exam alone:* it is the better of the two, so choosing it would be cherry-picking.
- *Count minutes saved per alert as income:* more false alarms would then raise the return.
- *Monte Carlo over the ranges:* needs probability shapes nobody has evidence for. A tornado chart and break-even
  points show the same drivers without that.
- *A spreadsheet:* easy to share, hard to review and to check in CI.

**Consequences:** the base case is negative, so the ask is a pilot, not a purchase. Any PR that changes one of the
three cited eval reports must also run `just business`. Faults are assumed to be caught as often as staged attacks,
which no eval supports yet; the pilot's replay against an outage log is what would test it.

**Verification:** `just check-business`: a hand-worked example, the direction of every range, break-even points that
zero the net, pilot targets that make the fleet pay, and a changed eval report that makes all three files stale.
