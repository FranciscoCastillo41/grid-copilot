# Layered detector scorecard (ADR 0013)

Protocol: [ADR 0013](adr/0013-layered-detector.md), committed (`7fd2f44`) before any layered result. Same piles
and choice rule as [ADR 0009](adr/0009-phase3-evaluation-protocol.md): every rule chosen on HAI 21.03 validation
(test2 + test4, 25 attacks), frozen (parameters sha256 `eaafae90…`), then scored once on held-out (test1 + test3 +
test5, 25 attacks). The PCA reference is the committed champion, copied verbatim. Intervals are 95% bootstrap CIs
over attack events (2000 resamples); "minus PCA" columns are **paired** (same resamples for both rules).

Run `hai-21.03-layered-20261220T005004Z`, git `76ae5b5`, report
[`evals/results/hai-21.03-layered.md`](../evals/results/hai-21.03-layered.md).

Held-out 21.03 is **not a clean test**: Phase 2 scored it in aggregate, and the ADR 0009 per-process held-out
results and the 23.05 exam were known when the layers were designed. Nothing was tuned on it, and it decides only
the champion. The clean test is HAI 22.04 (below).

## Held-out 21.03

| Candidate (frozen rule) | eTaPR F1 | Caught | FA/day | Median TTD | F1 minus PCA (paired) |
|---|---|---|---|---|---|
| **PCA** > 0.79 × anchor (champion) | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0, 1.29] | 24 s | – |
| Subsystem PCA > 0.84 × anchor | 0.748 [0.657, 0.822] | 21/25 | 0.72 [0, 2.09] | 24 s | +0.006 [−0.010, +0.033] |
| Physics checks > 2.52 × anchor | 0.209 [0.054, 0.355] | 7/25 | 0.72 [0, 2.04] | 29 s | −0.534 [−0.698, −0.365] |
| Slow drift > 4.13 × anchor | 0.000 | 7/25 | 0.00 [0, 1.47] | 65 s | −0.743 [−0.818, −0.651] |
| **Layered**: ≥ 3 of 5 layers > 0.71 × anchor, held 120 s | 0.476 [0.292, 0.643] | **23/25** | 1.08 [0, 2.96] | **22 s** | **−0.267 [−0.460, −0.081]** |

**Champion: PCA.** By the ADR 0007 rule the vote does not replace it.

## What this says

- **The vote catches more and sooner, but scores worse.** It catches 23 of 25 attacks (PCA 21), every multi-process
  attack, and has a 22 s median detection time. Its unheld vote statistic (3rd-largest layer score / anchor) has
  AUROC 0.964 against PCA's 0.951; the held alarm itself has no AUROC. But its eTaPR precision falls from
  0.86 to 0.47 (point recall rises 0.48 to 0.76, point precision falls 0.84 to 0.54). The likely cause is the
  120 s hold, which stretches alarms past the end of an attack, and eTaPR counts those tails against it. The paired F1 difference excludes zero, so this is a real loss, not noise.
- **Subsystem PCA ties PCA** (+0.006, CI spans zero) with one more false alarm (2 vs 1; no clear difference). On validation it caught one more
  P2 attack than PCA (4 of 6 vs 3) and one of the two P3-only attacks, which no ADR 0009 detector caught. That is the
  dilution blind spot it was built for, but 25 events cannot separate it from PCA.
- **The physics checks are precise but narrow**: few false alarms, 7 of 25 attacks. They watch 11 valve and flow
  relationships in the boiler (P1) only (P1_PCV02D is constant in 21.03, so 1 of 12 pairs is skipped). An attack
  that moves a setpoint makes the loop respond consistently, which a command-vs-response check cannot see; that
  is our reading, not something we measured per attack.
- **The drift layer does what it was built for and nothing else**: a 15-minute trailing mean reacts minutes after
  short attacks start (median 65 s, alarms that run long after the attack), so eTaPR scores it zero. HAI 21.03 has
  no slow-drift attacks; it is kept for the 22.04 exam, which the authors describe as stealthier.
- This mirrors the published ensemble result (Wolsing et al. 2023): simple votes over mixed detectors are noisy,
  and the gains in the literature came from weights tuned on the test data, which this protocol forbids.

## Runs on the Mac (one command each)

| Command | What | Status |
|---|---|---|
| `just layered-exam` | **Clean final exam on HAI 22.04** (never read): fetch from Kaggle, verify against upstream SHA-256, ingest, retrain, apply the frozen file (now ADR 0015's v2), read labels once | **done 2026-12-21**, see below |
| `just layered-post-exam` | Frozen layered detector on HAI 23.05, labelled **post-exam, not a clean test** | not run |

## ADR 0015: the alarm-hold fix (held-out 21.03, **second look**)

The vote's alarms ran past attack ends, so [ADR 0015](adr/0015-evidence-gated-vote.md) (committed before this run)
added an evidence gate: the vote still lets layers that fire up to W s apart agree, but the alarm ends the second
the last layer drops below its line. Re-selected on validation only; the gated vote scored higher on the ADR 0009 selection key (guarded F1 0.493 vs
0.460) and was declared.
Held-out 21.03 was read here for the second time by the layered work (it was already not a clean test, see
above), and the gate was prompted by what the first look showed, so this pile can rank the gate but not confirm
it; only 22.04 can. Run `hai-21.03-layered-v2-20261220T013048Z`,
git `df5e35a`, report [`evals/results/hai-21.03-layered-v2.md`](../evals/results/hai-21.03-layered-v2.md).

| Candidate (frozen rule) | eTaPR F1 | eTaPR precision | Caught | FA/day | Median TTD | F1 minus PCA (paired) |
|---|---|---|---|---|---|---|
| **PCA** (champion) | 0.743 [0.651, 0.818] | 0.86 | 21/25 | 0.36 | 24 s | – |
| Held vote (ADR 0013) | 0.476 [0.292, 0.643] | 0.47 | 23/25 | 1.08 | 22 s | −0.267 [−0.460, −0.081] |
| **Gated vote**: ≥ 2 of 5 within 30 s > 1.17 × anchor, one firing now | 0.638 [0.489, 0.750] | 0.72 | 20/25 | 0.36 | 28 s | **−0.105 [−0.229, −0.006]** |

- **The gate shortens the tails:** eTaPR precision 0.47 → 0.72 and F1 0.48 → 0.64, at PCA's false alarm rate
  (0.36/day). These are point estimates; the two votes were not paired-tested against each other and their F1
  intervals overlap.
- **It still does not beat PCA.** The paired F1 difference (−0.105) excludes zero, narrowly, and the gated vote
  catches one attack fewer. **PCA stays champion.** On 21.03, no vote of these layers shows a clear gain over PCA
  on the headline metric.
- **Frozen for 22.04:** `evals/frozen/hai-21.03-layered-v2.json` (sha256 `a0508526…`). The 22.04 exam and the 23.05
  post-exam plans now point at it; the ADR 0013 frozen file stays as the record and is never examined. 22.04 is still
  untouched; it waits for the recalibration study's results.

## Final exam: HAI 22.04 (clean, run once)

Run `hai-22.04-layered-exam-20261221T160724Z` on the Mac, git `b076592` (clean), frozen v2 parameters sha256
`a0508526…`, labels read once at 16:46:00 UTC (lock `evals/results/hai-22.04-layered-exam-22.04-a05085266c78.lock`).
All 10 files matched upstream's Git LFS SHA-256. 22.04 test1–4: 58 attacks, 4.0 normal days, no per-process labels.
Report: [`evals/results/hai-22.04-layered-exam.md`](../evals/results/hai-22.04-layered-exam.md).

| Candidate (frozen on 21.03) | eTaPR F1 | Caught | FA/day | Median TTD | F1 minus PCA (paired) |
|---|---|---|---|---|---|
| **PCA** (champion) | **0.499** [0.382, 0.605] | 28/58 | 1.98 [0.51, 3.86] | 28 s | – |
| Subsystem PCA | 0.509 [0.390, 0.611] | 30/58 | 3.22 [1.13, 5.79] | 28 s | +0.010 [−0.038, +0.066] |
| Gated vote (ADR 0015, declared) | 0.381 [0.264, 0.495] | 29/58 | 1.73 [0.75, 3.36] | 28 s | −0.119 [−0.243, +0.007] |
| Held vote (ADR 0013) | 0.304 [0.190, 0.420] | 30/58 | 2.47 [0.83, 4.43] | 30 s | −0.196 [−0.335, −0.056] |
| Physics checks | 0.010 | 41/58 | 0.49 | 0 s | −0.490 [−0.599, −0.379] |
| Slow drift | 0.000 | 2/58 | 0.00 | 224 s | −0.499 [−0.605, −0.382] |

**The physics row's 0.49 false alarms a day is not a quiet detector** (added 2026-12-22): it was in alarm for about 73% of
normal time. Alarms that long touch an attack, so they count as catches and not as false alarms. The same share is 0.04% for PCA and at
most 1.9% for the other rows (from point precision and recall in the report, and the attack lengths in
[`hai-checks-develop.json`](../evals/results/hai-checks-develop.json)).

**PCA stays champion.** What the clean test says:

- **The frozen 21.03 recipe transfers to 22.04 better than to 23.05**: PCA F1 0.499 here against 0.221 on the 23.05
  exam (0.743 on 21.03 held-out). It still roughly halves, at about 2 false alarms/day.
- **The gated vote is not clearly worse than PCA** (CI just reaches zero) and has a similar false-alarm rate, but
  it is not better either. The held vote is clearly worse. The ADR 0015 fix helped in the same direction as on 21.03.
- **Subsystem PCA ties PCA again** (+0.010), now on 58 attacks, with more false alarms.
- **The physics layer broke on 22.04**: point precision 0.03, point recall 0.62 and only 2 false-alarm events mean
  it alarmed almost continuously through the test files. A relationship learned on 22.04 train (this time all 12
  pairs, including `P1_PCV02Z ← P1_PCV02D`, which is constant in 21.03) does not hold in 22.04 test. Physics
  residuals need per-site checks before they can vote; that is the next thing to look at, not something to tune on
  this pile.
- Every number here is single-shot: 22.04 is now spent for this design, like 23.05 is for ADR 0009.
