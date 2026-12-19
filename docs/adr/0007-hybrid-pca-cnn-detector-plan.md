# 0007 · Plan a hybrid PCA + 1D-CNN detector, fused on labelled validation only

**Status:** Accepted (2026-12-19)

**Context:** ADR 0006's first results show the two strongest detectors fail in different ways. PCA has the
fewest false alarms at the frozen threshold (37/50 attacks, 0.44/day) but is linear and looks at one second
at a time. The 1D-CNN ranks seconds best overall (AUROC 0.915) and is the fastest to detect (median 21 s),
but at its threshold raises 4.4 false alarms/day. The CNN also gives a forecast error per tag, which is the
natural input for the Phase 5 explanation ("P1_LIT01 read 12% below what the last minute predicts").
Operators lose trust faster from false alarms than from a few seconds of latency.

**Decision:** Phase 3 builds and evaluates a hybrid detector, after the labelled validation set it needs
exists. Candidates, all on the same smoothed per-second scores:

1. **Cascade (primary):** PCA is the always-on tripwire. When it alarms, the CNN confirms or dismisses the
   alarm (confirm if the CNN score exceeds its own confirm threshold within a window around the PCA alarm),
   and its per-tag residuals become the alarm's explanation payload.
2. **AND rule:** alarm only when both detectors exceed their thresholds within a coincidence window.
3. **Weighted blend:** alarm on `w · z(PCA) + (1 − w) · z(CNN)`, each score standardised on validation.

Every fusion choice (rule, thresholds, windows, `w`) is selected on the **labelled validation set only**,
by the Phase 3 threshold rule (max eTaPR F1 subject to the false-alarm budget), and frozen before the test
run. Test results are reported once, with bootstrap CIs, against PCA alone. The hybrid replaces PCA as
champion only if its CI does not overlap PCA's on the headline metric, or it matches PCA with fewer false
alarms/day.

**Alternatives considered:**
- *Tune the CNN alone until it beats PCA:* possible (more data, leave-one-out cross-sensor model), but
  throws away PCA's low false-alarm rate, which is the operator-facing win.
- *OR rule (alarm if either fires):* maximises recall but adds both detectors' false alarms; the opposite of
  what operators need.
- *Learned stacker (e.g. logistic regression on both scores):* more flexible, but with ~a dozen labelled
  validation events it would overfit; revisit if a bigger labelled set (HAI 22.04/23.05) is used.

**Consequences:** Phase 3 must first decide (its own ADR) which labelled data becomes validation, which
shrinks the test set. Serving (Phase 4) must run two models; the cascade keeps the CNN off the hot path
except when PCA alarms. Explanations get per-tag residuals from the CNN even when PCA raised the alarm.

**Verification:** Phase 3 report comparing PCA, CNN, cascade, AND and blend: eTaPR F1, event recall,
false alarms/day and time to detect, with 95% bootstrap CIs, all fusion parameters traceable to the
validation run id.
