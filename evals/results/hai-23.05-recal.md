# Recalibration study `hai-23.05-recal-20261220T012743Z`

**23.05 recalibrated (not the exam).** Protocol [ADR 0012](../../docs/adr/0012-per-site-recalibration-study.md). The ADR 0009 exam result stands as reported; this study asks whether re-choosing the alarm line per site recovers it.

HAI 23.05 * git `c9e2c05` * base parameters sha256 `45030e1a923a` * files 320401 s apart.

Each fold calibrates on one file and is scored on the other. *Pooled* is cross-fitted: both evaluation files together, each scored by the rule its partner file chose. Small-n points are one draw each (the first n attacks in time).

## Learning curve: PCA (pre-declared headline)

| Point | Attacks used A / B | Fold A (test1 → test2) F1 (caught, FA/d) | Fold B (test2 → test1) | **Pooled eTaPR F1** [95% CI] | Caught | FA/day [95% CI] | Median TTD s | Rule A / rule B |
|---|---|---|---|---|---|---|---|---|
| n=0 exam rule | 0 / 0 | 0.220 (8/38, 2.34/d) | 0.223 (5/14, 1.69/d) | **0.221 [0.094, 0.340]** | 13/52 | 2.22 [0.86, 3.83] | 70 [30, 121] | pca > 0.79xanchor / pca > 0.79xanchor |
| n=0 site anchor | 0 / 0 | 0.242 (7/38, 1.56/d) | 0.093 (2/14, 0.00/d) | **0.205 [0.085, 0.312]** | 9/52 | 1.27 [0.00, 2.77] | 31 [25, 80] | pca > 1.00xanchor / pca > 1.00xanchor (over the FA budget on calibration data) |
| n=0 FA feedback | 0 / 0 | 0.240 (7/38, 1.56/d) | 0.087 (1/14, 0.00/d) | **0.202 [0.085, 0.308]** | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | pca > 1.04xanchor / pca > 1.12xanchor |
| n=1 | 1 / 1 | 0.000 (0/38, 0.00/d) | 0.000 (0/14, 0.00/d) | **0.000 [0.000, 0.000]** | 0/52 | 0.00 [0.00, 0.00] | - | pca > 8.00xanchor / pca > 8.00xanchor |
| n=2 | 2 / 2 | 0.240 (7/38, 1.56/d) | 0.082 (1/14, 0.00/d) | **0.201 [0.085, 0.306]** | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | pca > 1.04xanchor / pca > 1.20xanchor |
| n=3 | 3 / 3 | 0.240 (7/38, 1.56/d) | 0.082 (1/14, 0.00/d) | **0.201 [0.085, 0.306]** | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | pca > 1.04xanchor / pca > 1.20xanchor |
| n=5 | 5 / 5 | 0.240 (7/38, 1.56/d) | 0.082 (1/14, 0.00/d) | **0.201 [0.085, 0.306]** | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | pca > 1.04xanchor / pca > 1.20xanchor |
| n=8 | 8 / 8 | 0.240 (7/38, 1.56/d) | 0.082 (1/14, 0.00/d) | **0.201 [0.085, 0.306]** | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | pca > 1.04xanchor / pca > 1.20xanchor |
| n=12 | 12 / 12 | 0.240 (7/38, 1.56/d) | 0.082 (1/14, 0.00/d) | **0.201 [0.085, 0.306]** | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | pca > 1.04xanchor / pca > 1.20xanchor |
| n=all | 14 / 38 | 0.240 (7/38, 1.56/d) | 0.087 (1/14, 0.00/d) | **0.202 [0.085, 0.308]** | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | pca > 1.04xanchor / pca > 1.12xanchor |

## All candidates, n=all, cross-fitted

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.202 [0.085, 0.308] | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | 79 | 3 | 0.758 |
| cnn | 0.025 [0.000, 0.074] | 2/52 | 0.32 [0.00, 1.07] | 27 [24, 30] | 29 | 0 | 0.728 |
| zscore | 0.142 [0.045, 0.243] | 9/52 | 0.95 [0.00, 1.97] | 73 [28, 111] | 125 | 0 | 0.671 |
| iforest | 0.000 [0.000, 0.000] | 0/52 | 0.00 [0.00, 0.00] | - | - | 0 | 0.635 |
| cascade | 0.089 [0.000, 0.173] | 9/52 | 0.95 [0.32, 2.53] | 10 [0, 75] | 78 | 1 | - |
| and | 0.111 [0.022, 0.214] | 6/52 | 0.95 [0.00, 2.17] | 53 [17, 90] | 90 | 1 | - |
| blend | 0.173 [0.061, 0.277] | 11/52 | 2.53 [0.95, 4.57] | 71 [30, 96] | 111 | 4 | 0.784 |

## All candidates, n=0 FA feedback, cross-fitted

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.202 [0.085, 0.308] | 8/52 | 1.27 [0.00, 2.77] | 32 [25, 75] | 79 | 3 | 0.758 |
| cnn | 0.092 [0.022, 0.176] | 6/52 | 2.22 [0.89, 3.88] | 54 [17, 90] | 90 | 3 | 0.728 |
| zscore | 0.142 [0.045, 0.243] | 9/52 | 0.95 [0.00, 1.97] | 73 [28, 111] | 125 | 0 | 0.671 |
| iforest | 0.000 [0.000, 0.000] | 52/52 | 0.00 [0.00, 0.00] | 0 [0, 0] | 0 | 0 | 0.635 |
| cascade | 0.094 [0.000, 0.200] | 8/52 | 1.27 [0.31, 2.47] | 56 [24, 91] | 102 | 2 | - |
| and | 0.156 [0.047, 0.263] | 8/52 | 1.27 [0.32, 2.53] | 53 [24, 87] | 88 | 1 | - |
| blend | 0.187 [0.064, 0.293] | 8/52 | 1.27 [0.00, 2.77] | 30 [24, 75] | 81 | 3 | 0.767 |

## All candidates, n=0 site anchor, cross-fitted

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.205 [0.085, 0.312] | 9/52 | 1.27 [0.00, 2.77] | 31 [25, 80] | 107 | 3 | 0.758 |
| cnn | 0.088 [0.020, 0.168] | 5/52 | 2.22 [0.67, 4.24] | 39 [24, 79] | 65 | 3 | 0.728 |
| zscore | 0.142 [0.045, 0.244] | 9/52 | 0.95 [0.00, 1.97] | 73 [28, 111] | 125 | 0 | 0.671 |
| iforest | 0.000 [0.000, 0.000] | 1/52 | 0.32 [0.00, 1.10] | 61 [61, 61] | 61 | 1 | 0.635 |
| cascade | 0.103 [0.022, 0.197] | 4/52 | 0.32 [0.00, 1.06] | 38 [25, 110] | 91 | 1 | - |
| and | 0.057 [0.000, 0.138] | 4/52 | 0.00 [0.00, 0.00] | 38 [25, 79] | 69 | 0 | - |
| blend | 0.204 [0.085, 0.309] | 9/52 | 1.27 [0.00, 2.77] | 31 [24, 94] | 118 | 3 | 0.767 |

## All candidates, n=0 exam rule, cross-fitted

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.221 [0.094, 0.340] | 13/52 | 2.22 [0.86, 3.83] | 70 [30, 121] | 188 | 4 | 0.758 |
| cnn | 0.050 [0.000, 0.124] | 4/52 | 0.95 [0.00, 2.17] | 39 [24, 123] | 101 | 1 | 0.728 |
| zscore | 0.142 [0.045, 0.243] | 9/52 | 0.95 [0.00, 1.97] | 73 [28, 111] | 125 | 0 | 0.671 |
| iforest | 0.000 [0.000, 0.000] | 0/52 | 0.00 [0.00, 0.00] | - | - | 0 | 0.635 |
| cascade | 0.092 [0.000, 0.197] | 5/52 | 1.27 [0.31, 2.47] | 30 [10, 129] | 107 | 2 | - |
| and | 0.066 [0.000, 0.159] | 4/52 | 0.32 [0.00, 0.90] | 28 [10, 75] | 62 | 0 | - |
| blend | 0.221 [0.101, 0.331] | 13/52 | 2.53 [0.93, 4.54] | 70 [30, 98] | 185 | 5 | 0.767 |

## In-sample ceiling (calibrate and score on the same file; an upper bound, not a result)

### test1

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.091 [0.000, 0.251] | 1/14 | 0.00 [0.00, 0.00] | 83 [83, 83] | 83 | 0 | 0.935 |
| cnn | 0.000 [0.000, 0.000] | 0/14 | 0.00 [0.00, 0.00] | - | - | 0 | 0.754 |
| zscore | 0.237 [0.000, 0.425] | 3/14 | 0.00 [0.00, 0.00] | 36 [27, 180] | 151 | 0 | 0.744 |
| iforest | 0.000 [0.000, 0.000] | 0/14 | 0.00 [0.00, 0.00] | - | - | 0 | 0.769 |
| cascade | 0.199 [0.000, 0.427] | 2/14 | 0.00 [0.00, 0.00] | 50 [29, 72] | 68 | 0 | - |
| and | 0.197 [0.000, 0.424] | 2/14 | 0.00 [0.00, 0.00] | 34 [30, 38] | 37 | 0 | - |
| blend | 0.142 [0.000, 0.317] | 5/14 | 1.69 [0.00, 5.34] | 62 [28, 194] | 167 | 0 | 0.946 |

### test2

| Candidate | eTaPR F1 [95% CI] | Events caught | False alarms/day [95% CI] | Median TTD s [95% CI] | p90 TTD s | Post-attack FAs | AUROC |
|---|---|---|---|---|---|---|---|
| pca | 0.239 [0.102, 0.379] | 7/38 | 1.17 [0.00, 3.22] | 31 [18, 78] | 91 | 3 | 0.696 |
| cnn | 0.095 [0.000, 0.203] | 4/38 | 1.56 [0.35, 3.31] | 38 [24, 121] | 98 | 2 | 0.718 |
| zscore | 0.138 [0.032, 0.254] | 5/38 | 1.17 [0.00, 2.72] | 75 [25, 112] | 103 | 1 | 0.650 |
| iforest | 0.000 [0.000, 0.000] | 0/38 | 0.00 [0.00, 0.00] | - | - | 0 | 0.619 |
| cascade | 0.228 [0.096, 0.362] | 7/38 | 0.78 [0.00, 2.10] | 33 [20, 113] | 125 | 2 | - |
| and | 0.195 [0.046, 0.334] | 7/38 | 0.39 [0.00, 1.36] | 33 [20, 113] | 125 | 1 | - |
| blend | 0.242 [0.106, 0.381] | 7/38 | 1.17 [0.00, 3.22] | 30 [18, 74] | 78 | 3 | 0.704 |

## Shift diagnosis (after scoring; nothing here was used to choose)

**Tags.** 79 in the frozen version, 86 in this one, 59 shared. Added: P1_PIT01_HH, P1_PP04, P1_PP04D, P1_PP04SP, P1_SOL01D, P1_SOL03D, P1_TIT03, P2_ATSW_Lamp, P2_AutoSD, P2_MASW, P2_MASW_Lamp, P2_ManualSD, P2_SCO, P2_SCST, P2_VIBTR01, P2_VIBTR02, P2_VIBTR03, P2_VIBTR04, P3_LH01, P3_LL01, x1001_05_SETPOINT_OUT, x1001_15_ASSIGN_OUT, x1002_07_SETPOINT_OUT, x1002_08_SETPOINT_OUT, x1003_10_SETPOINT_OUT, x1003_18_SETPOINT_OUT, x1003_24_SUM_OUT. Removed: P1_B2004, P1_B2016, P1_B3004, P1_B3005, P1_B4002, P1_B4005, P1_B400B, P1_B4022, P2_ASD, P2_CO_rpm, P2_HILout, P2_MSD, P2_SIT02, P2_VXT02, P2_VXT03, P2_VYT02, P2_VYT03, P3_LH, P3_LL, P4_HT_LD. Constant on this version's train data (dropped by every detector): 20 (frozen version: 22).

**Does each detector's own 1 FA/day line still hold on test normal time?** False alarms/day at k = 1:

| Detector | Train tail | test1 | test2 | AUROC test1 | AUROC test2 |
|---|---|---|---|---|---|
| pca | 0.64 | 0.00 | 1.56 | 0.935 | 0.696 |
| cnn | 0.64 | 0.00 | 2.72 | 0.754 | 0.718 |
| zscore | 0.64 | 0.00 | 1.17 | 0.744 | 0.650 |
| iforest | 0.64 | 0.00 | 0.39 | 0.769 | 0.619 |

**Most shifted tags** (pca inputs): mean on test normal time minus mean on the train tail, in train-fit standard deviations.

| Tag | Shift (sd) |
|---|---|
| P4_ST_PS | -1.41 |
| P1_FCV03D | -1.06 |
| P1_FCV03Z | -1.05 |
| x1003_18_SETPOINT_OUT | +0.92 |
| x1003_24_SUM_OUT | +0.84 |
| P1_FT03 | -0.72 |
| x1002_08_SETPOINT_OUT | -0.69 |
| P1_FT03Z | -0.69 |
| P2_AutoSD | -0.64 |
| P1_PP04SP | +0.63 |

**Attack mix** (headline rule, cross-fitted). Process is *inferred* from the attack's most deviating tag (23.05 labels carry no per-process columns).

| Group | Caught / attacks |
|---|---|
| HIL | 0/1 |
| P1 | 5/36 |
| P2 | 3/5 |
| P3 | 0/4 |
| P4 | 0/6 |

| Group | Caught / attacks |
|---|---|
| 1-5 min | 7/44 |
| < 1 min | 0/1 |
| >= 5 min | 1/7 |

<details><summary>Every attack</summary>

| File | Start (UTC) | Duration s | Caught | Delay s | Most deviating tag (sd) |
|---|---|---|---|---|---|
| test1 | 2022-08-12T07:25:04+00:00 | 238 | no | - | P1_PCV02D (22.6) |
| test1 | 2022-08-12T08:35:01+00:00 | 199 | yes | 88 | P1_PCV01Z (4.2) |
| test1 | 2022-08-12T09:32:17+00:00 | 157 | no | - | P1_PCV02D (13.7) |
| test1 | 2022-08-12T10:21:04+00:00 | 165 | no | - | P1_PCV02D (24.6) |
| test1 | 2022-08-12T11:43:01+00:00 | 162 | no | - | P2_SCST (1.2) |
| test1 | 2022-08-12T12:36:01+00:00 | 198 | no | - | P1_PCV01D (2.1) |
| test1 | 2022-08-12T13:47:01+00:00 | 605 | no | - | P1_PCV01D (5.8) |
| test1 | 2022-08-12T14:35:15+00:00 | 97 | no | - | P2_SCST (1.8) |
| test1 | 2022-08-12T15:25:04+00:00 | 131 | no | - | P1_PIT02 (0.9) |
| test1 | 2022-08-12T16:34:09+00:00 | 56 | no | - | P1_PIT02 (1.7) |
| test1 | 2022-08-12T17:21:04+00:00 | 132 | no | - | P1_PP04D (1.2) |
| test1 | 2022-08-12T18:26:03+00:00 | 79 | no | - | P4_ST_PO (1.6) |
| test1 | 2022-08-12T19:43:02+00:00 | 134 | no | - | P1_FT01 (5.0) |
| test1 | 2022-08-12T20:40:08+00:00 | 628 | no | - | P1_FT03 (2.5) |
| test2 | 2022-08-16T16:27:06+00:00 | 133 | no | - | P1_PCV02D (2.8) |
| test2 | 2022-08-16T18:37:02+00:00 | 132 | yes | 75 | P1_PCV02D (117.2) |
| test2 | 2022-08-16T19:21:03+00:00 | 69 | no | - | P1_PCV01D (0.9) |
| test2 | 2022-08-16T20:46:02+00:00 | 123 | no | - | P4_ST_PO (1.8) |
| test2 | 2022-08-16T21:21:05+00:00 | 86 | yes | 6 | P1_LCV01D (2.4) |
| test2 | 2022-08-16T23:36:01+00:00 | 197 | yes | 74 | P1_PCV01Z (6.4) |
| test2 | 2022-08-17T00:42:04+00:00 | 615 | no | - | P1_PP04 (1.0) |
| test2 | 2022-08-17T01:36:02+00:00 | 134 | no | - | P1_PIT02 (1.9) |
| test2 | 2022-08-17T02:35:05+00:00 | 86 | no | - | P4_ST_PT01 (1.3) |
| test2 | 2022-08-17T03:25:05+00:00 | 89 | no | - | P1_FT01 (1.9) |
| test2 | 2022-08-17T04:47:05+00:00 | 205 | no | - | P1_PCV01D (1.2) |
| test2 | 2022-08-17T05:25:04+00:00 | 128 | no | - | P4_LD (2.1) |
| test2 | 2022-08-17T06:13:01+00:00 | 540 | no | - | P1_TIT01 (1.3) |
| test2 | 2022-08-17T08:34:04+00:00 | 62 | no | - | P1_PP04D (1.7) |
| test2 | 2022-08-17T09:16:04+00:00 | 148 | no | - | P1_FCV02D (1.0) |
| test2 | 2022-08-17T10:40:03+00:00 | 96 | no | - | P3_LIT01 (0.8) |
| test2 | 2022-08-17T11:12:03+00:00 | 506 | no | - | P1_PIT02 (2.3) |
| test2 | 2022-08-17T13:41:01+00:00 | 215 | no | - | P1_TIT02 (1.1) |
| test2 | 2022-08-17T14:38:04+00:00 | 132 | no | - | P1_TIT02 (1.0) |
| test2 | 2022-08-18T04:48:03+00:00 | 132 | no | - | P3_PIT01 (1.2) |
| test2 | 2022-08-18T05:58:52+00:00 | 83 | no | - | P3_LCP01D (1.2) |
| test2 | 2022-08-18T07:20:20+00:00 | 212 | no | - | P4_ST_PO (1.6) |
| test2 | 2022-08-18T08:38:10+00:00 | 80 | no | - | P3_PIT01 (2.2) |
| test2 | 2022-08-18T09:45:06+00:00 | 108 | yes | 30 | P2_SCO (4.1) |
| test2 | 2022-08-18T10:21:01+00:00 | 61 | yes | 25 | P2_VT01 (127.1) |
| test2 | 2022-08-18T11:32:09+00:00 | 119 | no | - | P1_LCV01D (1.1) |
| test2 | 2022-08-18T12:41:02+00:00 | 133 | no | - | P1_PCV02D (3.7) |
| test2 | 2022-08-18T14:15:01+00:00 | 156 | no | - | P1_FCV02Z (1.4) |
| test2 | 2022-08-18T16:23:04+00:00 | 116 | no | - | P1_PIT02 (1.2) |
| test2 | 2022-08-18T17:43:01+00:00 | 155 | no | - | P1_PCV02D (33.2) |
| test2 | 2022-08-18T19:34:01+00:00 | 96 | no | - | P1_PIT02 (1.3) |
| test2 | 2022-08-18T20:14:02+00:00 | 154 | yes | 32 | P2_SCO (2.9) |
| test2 | 2022-08-18T21:46:01+00:00 | 2052 | yes | 31 | P1_PCV02D (56.8) |
| test2 | 2022-08-18T23:24:01+00:00 | 530 | no | - | P1_PIT02 (2.1) |
| test2 | 2022-08-19T00:27:33+00:00 | 87 | no | - | x1003_18_SETPOINT_OUT (0.9) |
| test2 | 2022-08-19T01:34:00+00:00 | 120 | no | - | P1_TIT01 (0.6) |
| test2 | 2022-08-19T05:18:00+00:00 | 190 | no | - | P1_TIT02 (0.8) |
| test2 | 2022-08-19T05:51:00+00:00 | 123 | no | - | P4_HT_PO (1.2) |

</details>

## Per-site parameters (Phase 4)

Same schema as `frozen.json` plus `site_id`, `anchors`, `base_params_sha256` and `calibration`:

- fold A: `evals/sites/hai-23.05-test1.json`
- fold B: `evals/sites/hai-23.05-test2.json`
