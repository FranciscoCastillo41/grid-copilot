# Siblings, temperatures and relearning on real turbines: `hot-v2-20261222T175206Z`

Git `e4bd06bd004c53c3c644775c978948839999416b`, dirty: False. ADR 0027.
Data: Hill of Towie v2 (RES for TRIG, CC BY 4.0).
14 turbines (T01, T02, T04, T05, T07, T08, T10, T11, T13, T14, T16, T17, T19, T20), 2018-01-01 to 2022-06-30: 28 turbine-years of healthy running time.

**The primary claim holds.**

| Arm | Line `k` | Healthy time in alarm (95% CI) | Healthy time scored | Alarm starts / 30 days | Notices / 30 days | Added faults caught (95% CI) | By alarm alone | 5 °C | 10 °C | Median days to catch | Real run-ups alarmed | Healthy twins alarmed |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A: Static PCA on every sensor (ADR 0026) | 1.07 | 55.8% [39.0%, 72.2%] | 100% | 2.63 | 0.00 | 17/112 (15% [0%, 37%]) | 17/112 | 7/56 | 10/56 | 62 | 45/48 | 42/48 |
| B: Static temperature models | 1.14 | 39.4% [28.0%, 51.9%] | 100% | 4.03 | 0.00 | 6/112 (5% [0%, 14%]) | 6/112 | 2/56 | 4/56 | 96 | 46/48 | 48/48 |
| C: B, minus the siblings' median | 1.39 | 2.7% [1.0%, 6.1%] | 97% | 0.55 | 0.00 | 55/112 (49% [34%, 66%]) | 55/112 | 17/56 | 38/56 | 112 | 18/48 | 20/48 |
| D: C, relearned monthly | 1.22 | 1.2% [0.6%, 2.2%] | 97% | 0.36 | 0.00 | 39/112 (35% [21%, 50%]) | 39/112 | 12/56 | 27/56 | 114 | 21/48 | 16/48 |
| E: C, relearned monthly behind the guard | 1.30 | 1.5% [0.4%, 4.1%] | 97% | 0.29 | 0.15 | 49/112 (44% [30%, 56%]) | 46/112 | 17/56 | 32/56 | 107 | 14/48 | 12/48 |

Lines chosen by `hot-v2-develop-20261222T174653Z` on T03, T06, T09, T12, T15, T18, T21 in 2017.
Over the 1% budget there: none. Guard budget: 2 spreads.

| Claim | Value | 95% CI | Holds |
|---|---|---|---|
| C catches more added faults than B | +0.438 | [+0.280, +0.607] | yes |
| C's alarm share is at most 1 point above B's | -0.367 | [-0.492, -0.249] | yes |
| B catches more added faults than A | -0.098 | [-0.324, +0.059] | no |
| B's alarm share is at most 1 point above A's | -0.163 | [-0.332, -0.003] | yes |
| A's alarm share grew after 2018 | +0.743 | [+0.644, +0.849] | yes |
| E's alarm share is below C's | -0.012 | [-0.033, +0.003] | no |
| E catches more added faults than D, by alarm or notice | +0.089 | [-0.069, +0.242] | no |
| C alarms before real stops more than on healthy twins | -0.042 | [-0.402, +0.357] | no |
