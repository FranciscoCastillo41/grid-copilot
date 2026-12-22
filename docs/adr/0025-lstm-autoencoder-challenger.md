# 0025 · LSTM autoencoder challenger, pre-registered on 21.03

**Status:** Accepted (2026-12-21)

Written and committed before any result of the model it describes was computed. The git history of this file is
the proof: every commit that adds an LSTM autoencoder result comes after it.

**Context:** PCA is the champion (held-out 21.03 eTaPR F1 0.743, 21/25 attacks, 0.36 false alarms/day, median 24 s).
The CNN forecaster, the layered votes (ADR 0013, 0015) and the graph forecaster (ADR 0016) did not beat it, but this
project never tried the most common deep model for this data: an LSTM autoencoder. A public project,
[pqtrng/cps-anomaly-pipeline](https://github.com/pqtrng/cps-anomaly-pipeline), reports 25/25 attacks at a median of
4 s with one on the same held-out files (test1, test3, test5). It scores with a looser alarm line and a looser
definition of "caught", and does not publish false alarms per day, so its numbers and ours cannot be compared as
printed. Until we run that model type under our rules, "the simple model holds up" has an obvious gap.

This is our own implementation of the model type, not a reproduction of that project: its code is not used here and
its trained weights are not public.

**Decision:**

1. **Model `lstm_ae` (`model/src/grid_model/models/lstm_ae.py`), a causal sequence autoencoder.** An LSTM reads the
   last 60 s of every varying tag, up to and including the scored second; its final state is squeezed through a
   linear bottleneck; a second LSTM, fed the bottleneck at every step, and a linear layer rebuild the 60 s. Attacks
   should be rebuilt badly because only normal operation was seen in training.
   *Training* is the CNN's (ADR 0006): MSE, Adam lr 1e-3, batch 256, every 10th window, at most 20 epochs, early
   stopping on train-tail loss (patience 3), seed 7, 4 threads, deterministic algorithms.
2. **Four versions, all declared here** (two sizes by two scores), so the model gets a fair chance and the number of
   tries is on record:
   - *Size:* small (hidden 64, bottleneck 16, 57k parameters) and large (hidden 128, bottleneck 32, 190k).
   - *Score:* `worst_tag`, the worst tag's error on the newest second in units of its train-tail spread (as the CNN
     and PCA); `window_mean`, the mean over the window's seconds and tags of the squared error in the same units
     (the textbook autoencoder score, with a lighter tail than a maximum but one-tag attacks diluted).
3. **Same piles and rule as ADR 0009.** Fit on 21.03 train1–3, train tail = last 15%, purge 60 s; anchor at the stable
   1 false alarm/day line on the train tail; `k` for each version chosen on validation (test2 + test4) by the ADR 0009
   rule on the ADR 0013 grid (64 log-spaced `k` in [0.25, 8.0]). The version that is best on validation by the same
   key is the **declared challenger**. Only the declared one can win; the other three are reported beside it.
4. **Champion comparison on held-out 21.03, fourth look.** PCA copied verbatim from `evals/frozen/hai-21.03.json`,
   ADR 0007 rule, paired bootstrap. A win is claimed in prose only when a paired CI excludes zero. ADR 0013, 0015 and
   0016 each read this pile for another detector, so it can rank, not confirm.
5. **The looser scoring, reported and never selected on.** The same fitted detectors are also scored in the style of
   the public project: line = 99.5th percentile of the detector's score over attack-free validation seconds (no attack
   in the last 60 s), an attack counts as caught if any alarm falls inside it or within 59 s after it (its 60 s window
   still overlaps the attack), and delay runs from the attack's start. Beside it we print our strict false alarms per
   day at that line, which is the number the project leaves out. It answers "what does 25/25 cost?" for our models,
   not for theirs.
6. **Seed study, on validation only.** The declared version is retrained with seeds 7–11 and scored at its frozen `k`,
   so one lucky or unlucky seed cannot carry the conclusion. Held-out is not read again.
7. **HAI 20.07 stays unread.** If the declared challenger clearly beats PCA here, spending 20.07 is Francisco's
   decision. 22.04 and 23.05 are spent and are not used.

**Amendments, all before any detection result** (the first run was stopped during its first training, with only four
epochs of reconstruction loss seen and no validation or held-out file scored):
- *Up to 40 epochs, not 20:* the train-tail loss was still falling steadily, and a challenger stopped early is not a
  fair test. Early stopping is unchanged.
- *`window_mean` is the square root of the mean squared error,* so one step of `k` means the same change in error size
  for both scores on the shared grid.
- *Looser scoring (item 5):* the line leaves out 68 s after an attack, not 59, because scores are also averaged over
  10 s. The table adds the share of normal time in alarm and the attacks that began with the alarm already on: a line
  so low that one alarm never ends would otherwise look free.
- *Seed study (item 6):* seeds 7–9, not 7–11, to pay for the longer training.
- *Held-out history:* besides the three later looks, Phase 2 scored this pile in aggregate and ADR 0009 confirmed PCA
  as champion on it, so the pile leans towards PCA if it leans at all.

**Amendments after the run** (none changes a frozen choice):
- *Number:* this ADR was 0023 when the run was made; its number, and the label in the frozen file and report, were
  changed to 0025 because 0023 and 0024 were taken. The parameters hash is unchanged.
- *Seed study:* seeds 8 and 9 were trained; seed 7 is the main run's own validation row, not trained again.
- *Looser scoring is ours, not the public project's exact rule.* Ours takes the 99.5th percentile over single seconds.
  For `window_mean`, already an error over the whole window, that is close to theirs. For PCA and `worst_tag` it is a
  lower line than a percentile over 60 s window maxima, so it alarms more: an earlier check that used window maxima
  gave PCA 24/25, median 13 s and 3.6 false alarms/day. Quote that one, not our 27/day, when comparing PCA with that project.

**Result** (run `hai-21.03-lstm-20261221T215442Z`, git `d024dd4`, clean tree, parameters sha256 `c27d193f…`;
[`report`](../../evals/results/hai-21.03-lstm.md)): **PCA stays champion.** The large `window_mean` version was
declared on validation (F1 0.556 vs PCA 0.547, line 1.38 × anchor).

| Held-out 21.03, fourth look | eTaPR F1 | Caught | False alarms/day | Median delay | Parameters |
|---|---|---|---|---|---|
| PCA | 0.743 [0.651, 0.818] | 21/25 | 0.36 | 24 s | 1,767 |
| LSTM autoencoder (declared) | 0.700 [0.557, 0.819] | 22/25 | 0.36 | 24 s | 190,169 |

- *No clear difference in this run:* paired F1 difference −0.042 [−0.199, +0.094]. It is the closest a neural
  challenger has come. It catches one more attack (all of P2 and every multi-process attack, one fewer in P1) and ranks seconds
  better (AUROC 0.978 vs 0.951).
- *It does not survive a change of seed* ([`seeds`](../../evals/results/hai-21.03-lstm-seeds.json)). Same data,
  same frozen `k`, validation pile:

  | Seed | eTaPR F1 | Caught | False alarms/day |
  |---|---|---|---|
  | 7 (main run, fixed in advance) | 0.556 | 18/25 | 0.56 |
  | 8 | 0.430 | 18/25 | 16.9 |
  | 9 | 0.125 | 19/25 | 156 |

  `k` was chosen with seed 7 on this same pile, which favours seed 7, and re-choosing `k` per seed might recover part of
  the loss. But the recipe that has to transfer is "retrain, recompute the anchor, apply the frozen `k`", and that
  recipe fails here. PCA has no such luck in it: retrained on the same data it gives the same detector.
- *The looser scoring does not reproduce 25/25 at 4 s:* our declared version gets 24/25 at a median of 22 s, with 0.72
  false alarms/day. Different preprocessing and training could explain the gap; that project's weights are not public.

20.07 stays unread: nothing here clearly beats PCA. The two size-by-score runs of one size share the same weights, as
they should with one seed; the large network ran all 40 epochs with its loss still falling slightly.

**Alternatives considered:**
- *Run the public project's code:* measures its recipe, but mixes its preprocessing with ours, and this repo ships only
  code it can defend line by line.
- *A wide hyperparameter search:* 25 validation attacks cannot rank dozens of configurations; the winner would be noise.
- *Adopt the looser scoring as our headline:* a line that alarms several times a day is what makes operators switch a
  detector off (ADR 0009's budget is 1/day).
- *A bidirectional or centred window:* uses the future, so it could not run live.

**Consequences:** One more evaluation-only detector kind and up to two hours of CPU training. Phase 4 serves only
PCA; if this model won, serving it would need ONNX export and its own ADR. A loss closes the "you never tried an
LSTM" gap; it says nothing about how the public project's own weights would do under our rules.

**Verification:** unit tests on synthetic data: scores at t do not change when the future changes; the warm-up is
exactly window − 1 seconds; a broken relation raises both scores; same seed, same scores; the looser scoring on a
hand-worked case. The run test asserts held-out labels are read only after the frozen file exists and that the PCA
reference equals the committed champion.
