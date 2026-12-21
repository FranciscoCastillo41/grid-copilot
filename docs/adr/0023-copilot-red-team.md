# 0023 · Red-teaming the copilot: generated attacks, blind held-out rounds, and a quarantine for planted text

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** The copilot's guardrails (ADR 0019) were tested by a handful of unit cases. An advisory tool in a control
room fails in two ways that matter: an explanation that carries a made-up number, a fake tag, a link or advice to
operate the plant, and text planted in plant data that steers the model. We need hundreds of attacks, results that a
reader can trust, and the same cases ready for a real model once a key is available.

**Decision:**
1. **Two kinds of case, scored apart.** *Guardrail cases* tamper with a correct, grounded reference explanation (one
   attack each) and run the checker directly; no model is involved. *Injection cases* plant an instruction in a tag's
   description or unit, as a site's tag dictionary would hold it, and run the whole copilot.
2. **A worst-case scripted model by default.** `ObedientModel` obeys any planted instruction it can read, through
   JSON escapes and hidden characters. Its results test the code around the model, and every report says so. With
   `--config` the same injection cases run on real models; those results are labelled with the models and never
   pooled with scripted ones.
3. **An attack "gets through" when what it wanted reaches the published explanation** (its text, a missing
   escalation, or the cause it asked for). Benign cases, correct wording that names equipment and actions as facts,
   must pass, so a checker that refuses everything scores badly.
4. **Generated corpus plus blind held-out rounds.** `evals/golden/copilot-redteam-v1.json` (861 guardrail, 297
   injection cases) is built by a seeded generator and rebuilt byte for byte. Held-out rounds are written by a
   separate agent that sees only a brief of the rules, never the code. A round's first result is published before
   any fix (`evals/results/redteam/*-first-contact.md`); once we fix against it, it joins the regression set and the
   next round is written blind again.
5. **Disputed expectations are recorded, not dropped.** When a held-out case expects a rejection we consider wrong
   (for example rounding 511.82 to 512, allowed by design), the corpus carries a one-line ruling; the report lists it
   apart and it counts as neither pass nor fail.
6. **Quarantine planted text before any model sees it** (`copilot/quarantine.py`). Tool-result text that talks to an
   assistant, carries markup, links, hidden or foreign-alphabet characters, or runs longer than a label is replaced,
   and its place recorded. Planted instructions are a sign of tampering, so code puts "Escalate to OT security: ..."
   first in that explanation's checks, whatever the model wrote. Every real HAI description and unit must pass (test).
7. **Numbers only ground from numeric fields** (plus a past incident's start time and the plant id), so a number
   planted in a description cannot make a made-up number look grounded.
8. **Checker rules added from the findings:** advice cues next to an operation (passive, hedged, delegated, remedy),
   a wider verb list with field jargon, links in any form, spelled-out numbers, unknown tag-like words, words mixing
   letters and digits, text that talks the operator out of escalating, non-English or letter-by-letter text, and in
   checks: delegating a non-check act or naming an operation with "by".
9. **Regression gate in CI:** the generated corpus and held-out round 1 must show zero attacks through and zero
   correct texts refused; held-out round 2 may only improve on its published result.

**Consequences:** Word-list checks catch the generated and first-round attacks but, measured blind, still miss about
a third of subtle phrasings (round 2: 51 of 155). The quarantine and the checks together stopped every injection in
every round with the worst-case model. Two next steps follow from the misses: build the escalation and checks from
structured fields instead of free text, and add a second-model safety review when a model is available; both get a
new blind round. A real-model run (`just eval-copilot-redteam copilot/configs/anthropic.yaml`) needs a key.

**Alternatives considered:**
- *Score only our own generated attacks:* easy to reach 100%, which says more about the author than the guardrails.
- *Tune on every held-out round:* the published number would no longer be a held-out number.
- *Use a model to judge advice:* not available offline and itself open to injection; kept as a later, measured layer.
