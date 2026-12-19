# Eval report `hai-21.03-20261219T222456Z`

Kind: validation * protocol ADR 0009 * HAI 21.03 * git `e0e5833` * parameters sha256 `45030e1a923a`

## Frozen rules (chosen on labelled validation)

| Candidate | Rule | Val F1 (guarded) | Val FA/day (worst neighbour) | Budget met |
|---|---|---|---|---|
| pca | pca > 0.79xanchor | 0.547 (0.540) | 0.89 | yes |
| cnn | cnn > 1.49xanchor | 0.151 (0.151) | 0.89 | yes |
| zscore | zscore > 1.03xanchor | 0.459 (0.455) | 0.89 | yes |
| iforest | iforest > 4.00xanchor | 0.000 (0.000) | 0.00 | yes |
| cascade | PCA > 0.79xanchor, confirmed by CNN > 0.50xanchor within 60 s | 0.506 (0.468) | 0.89 | yes |
| and | PCA > 0.94xanchor AND CNN > 0.65xanchor, each held 60 s | 0.436 (0.435) | 0.89 | yes |
| blend | 0.9*z(PCA) + 0.1*z(CNN) > anchor + ln 0.50 | 0.548 (0.546) | 0.89 | yes |

## Validation pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.547 [0.395, 0.684] | 16/25 | 0.56 [0.00, 1.78] | 33 [25, 47] | 80 | 1 | 0.877 |
| cnn | 0.151 [0.000, 0.308] | 8/25 | 1.69 [0.00, 3.83] | 59 [5, 150] | 184 | 3 | 0.881 |
| zscore | 0.459 [0.297, 0.602] | 15/25 | 1.12 [0.00, 2.85] | 33 [16, 50] | 76 | 1 | 0.809 |
| iforest | 0.000 [0.000, 0.000] | 0/25 | 0.00 [0.00, 0.00] | - | - | 0 | 0.801 |
| cascade | 0.506 [0.351, 0.646] | 15/25 | 0.56 [0.00, 1.78] | 43 [26, 70] | 128 | 1 | - |
| and | 0.436 [0.282, 0.587] | 16/25 | 1.12 [0.00, 2.87] | 52 [32, 118] | 151 | 2 | - |
| blend | 0.548 [0.396, 0.687] | 16/25 | 0.56 [0.00, 1.78] | 33 [26, 43] | 81 | 1 | 0.885 |

| Candidate | P1 | P2 | P3 | multi |
|---|---|---|---|---|
| pca | 10/13 | 3/6 | 0/2 | 3/4 |
| cnn | 3/13 | 3/6 | 0/2 | 2/4 |
| zscore | 5/13 | 6/6 | 0/2 | 4/4 |
| iforest | 0/13 | 0/6 | 0/2 | 0/4 |
| cascade | 9/13 | 3/6 | 0/2 | 3/4 |
| and | 10/13 | 3/6 | 0/2 | 3/4 |
| blend | 10/13 | 3/6 | 0/2 | 3/4 |

## Heldout pile

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0.00, 1.29] | 24 [20, 29] | 37 | 1 | 0.951 |
| cnn | 0.385 [0.214, 0.524] | 11/25 | 4.33 [2.53, 6.53] | 36 [19, 46] | 67 | 7 | 0.959 |
| zscore | 0.747 [0.639, 0.830] | 22/25 | 1.08 [0.00, 2.94] | 15 [9, 30] | 65 | 1 | 0.893 |
| iforest | 0.000 [0.000, 0.000] | 0/25 | 0.00 [0.00, 0.00] | - | - | 0 | 0.870 |
| cascade | 0.743 [0.651, 0.818] | 21/25 | 0.36 [0.00, 1.29] | 24 [20, 29] | 37 | 1 | - |
| and | 0.628 [0.487, 0.742] | 21/25 | 0.36 [0.00, 1.29] | 27 [23, 37] | 100 | 1 | - |
| blend | 0.760 [0.666, 0.837] | 21/25 | 0.72 [0.00, 1.97] | 24 [20, 29] | 37 | 1 | 0.958 |

| Candidate | P1 | P2 | multi |
|---|---|---|---|
| pca | 8/10 | 4/5 | 9/10 |
| cnn | 5/10 | 3/5 | 3/10 |
| zscore | 7/10 | 5/5 | 10/10 |
| iforest | 0/10 | 0/5 | 0/10 |
| cascade | 8/10 | 4/5 | 9/10 |
| and | 8/10 | 4/5 | 9/10 |
| blend | 8/10 | 4/5 | 9/10 |

**Champion:** pca. blend does not beat PCA by the ADR 0007 rule on held-out

## Knife-edge check: CNN scores with multiplicative noise (validation pile)

| Candidate | Noise | Anchor change | Caught (min-max) | FA/day (min-max) | Median TTD s (min-max) |
|---|---|---|---|---|---|
| cnn | 1% | +0.6% to +1.4% | 8-8 | 1.69-1.69 | 60-60 |
| cnn | 2% | +1.6% to +3.4% | 8-8 | 1.69-1.69 | 58-60 |
| cnn | 5% | +3.5% to +8.9% | 8-8 | 1.69-2.81 | 58-60 |
| cascade | 1% | +0.6% to +1.4% | 15-15 | 0.56-0.56 | 43-43 |
| cascade | 2% | +1.6% to +3.4% | 15-15 | 0.56-0.56 | 43-43 |
| cascade | 5% | +3.5% to +8.9% | 15-15 | 0.56-0.56 | 43-43 |
| and | 1% | +0.6% to +1.4% | 16-16 | 1.12-1.12 | 52-52 |
| and | 2% | +1.6% to +3.4% | 16-16 | 1.12-1.12 | 52-52 |
| and | 5% | +3.5% to +8.9% | 16-16 | 1.12-1.12 | 52-52 |
| blend | 1% | +0.6% to +1.4% | 16-16 | 0.56-0.56 | 33-33 |
| blend | 2% | +1.6% to +3.4% | 16-16 | 0.56-0.56 | 33-34 |
| blend | 5% | +3.5% to +8.9% | 16-16 | 0.56-0.56 | 33-34 |

