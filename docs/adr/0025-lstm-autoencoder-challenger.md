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
