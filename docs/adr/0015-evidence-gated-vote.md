# 0015 · Evidence-gated vote: alarms end when the evidence ends (addendum to ADR 0013)

**Status:** Accepted (2026-12-20)

Written and committed before any result of the rule it adds. The git history of this file is the proof.

**Context:** ADR 0013's vote (≥ 3 of 5 layers above 0.71 × anchor, each firing held 120 s) caught 23 of 25 held-out
21.03 attacks against PCA's 21, sooner (median 22 s), but its eTaPR F1 fell to 0.476 against 0.743 (paired
difference −0.267 [−0.460, −0.081]; run `hai-21.03-layered-20261220T005004Z`). Its eTaPR precision fell from 0.86 to
0.47 while point recall rose from 0.48 to 0.76: the alarm stays on for up to 120 s after the last layer stopped
firing, so it runs past the end of an attack, and eTaPR counts the tail against it. The hold is there for
coincidence (layers rarely cross their lines in the same second), not to extend the alarm. HAI 22.04, the one
untouched release, should test the corrected design, not one known to be flawed.

**Decision:**

1. **New rule, `layered_gated`:** the alarm is on at second *t* while at least `m` layers have fired within
   `[t − W, t]` (as ADR 0013) **and at least one layer is above its line at *t***. The hold still lets layers that
   fire a few seconds apart agree, but the alarm ends the second the last layer drops below its line. Causal: uses
   seconds ≤ *t* only. Same layers, anchors and shared `k` as ADR 0013; nothing in the layers changes.
2. **Selection on 21.03 validation only (test2 + test4), as before:** the run calibrates both `layered` (ADR 0013,
   reproduced) and `layered_gated` on the ADR 0013 grid (`m` ∈ {1, 2, 3}, `W` ∈ {0, 30, 60, 120} s, 64 `k` in
   [0.25, 8.0]) with the ADR 0009 rule (max guarded eTaPR F1, ≤ 1 false alarm/day, ties to fewer false alarms then
   larger `k`). The **declared vote** is whichever of the two is better on validation by that same key; only it is
   compared with PCA for the champion. 21.03 held-out, 22.04 and 23.05 are not read during development.
3. **Held-out 21.03 is a second look**, labelled "held-out (second look)" in the report and scorecard: ADR 0013's
   run already read it once. It still decides the champion by ADR 0007's rule, against the PCA champion copied
   verbatim, with the paired bootstrap, and a win is claimed only when the paired F1 CI excludes zero.
4. **Freeze, then the 22.04 exam.** The run writes `evals/frozen/hai-21.03-layered-v2.json`; the 22.04 exam plan and
   the 23.05 post-exam plan are re-pointed to it and its hash. `evals/frozen/hai-21.03-layered.json` stays as the
   record of ADR 0013 and is never examined. The exam itself waits for the recalibration study (ADR 0012) to be
   read, as agreed; this ADR does not run it.

**Alternatives considered:**
- *Shrink the hold grid (W ∈ {0, 10, 30})*: shortens the tail but loses coincidence between layers that fire tens of
  seconds apart (the CNN and drift layers lag PCA); gating removes the tail at any W.
- *Trim alarms after the fact (end-of-alarm lookahead)*: needs future seconds; not causal.
- *Drop the drift layer from the vote*: its long lag is part of the tail, but removing a layer after seeing held-out
  results is selection on held-out. It stays; gating already ends alarms that only drift sustains once drift drops.

**Consequences:** One more rule kind; the ADR 0013 frozen file and its hash (`eaafae90…`) are unchanged because the
new behaviour is a new kind, not a new field. Phase 4 serves only a PCA champion, as before. If the gated vote still
does not beat PCA on the second look, PCA stays champion and the 22.04 exam reports both beside it.

**Verification:** hand-worked masks (the alarm ends with the last firing layer; it never starts before the vote
holds), a property test that `layered_gated` alarms are a subset of `layered` alarms at the same parameters and
that both are causal, and the pipeline test that held-out labels are read only after the new frozen file is written.

**Amendments after the run** (none changes a choice; each is listed so the record stays honest):
- *Development pass:* train + validation only, from the cached validation scores of the ADR 0013 dev pass
  (`evals/results/dev/hai-21.03-layered-v2-dev.log`). It showed the gated vote above the held vote on validation
  (0.497 vs 0.473) and still below PCA (0.547). Nothing was changed after it.
- *Where the idea came from:* the gate was prompted by the ADR 0013 held-out diagnostics (precision 0.86 → 0.47).
  The same tail shows on validation (ADR 0013 vote eTaPR precision 0.57 vs PCA 0.83), which is where the gate was
  chosen, but held-out 21.03 can only rank it, not confirm it. Only HAI 22.04 can.
- *Tie between the two votes:* `best_fusion` keeps the first on an exact tie, i.e. the ADR 0013 vote. There was none.
- *Run:* `hai-21.03-layered-v2-20261220T013048Z`, git `df5e35a` (clean), parameters sha256 `a0508526…`. Declared
  vote: `layered_gated` (≥ 2 of 5 layers within 30 s at 1.17 × anchor, one firing now).
