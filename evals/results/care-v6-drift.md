# Did drift cause the healthy-turbine alarms? `care-v6-drift-20261222T043731Z`

Git `6186e6c5d2172efdb096efcfb03fd7e408cbe3f4`, dirty: False. Exploratory: farms B and C, whose
labels `care-v6-20261222T035849Z` had already spent. Data: CARE to Compare v6 (Gück et al., CC BY-SA 4.0).

AUC is the chance that a faulty window outranks a healthy one, at no particular alarm line (0.5 is
a coin flip).

| Variant | AUC (95% CI) | Minus static (95% CI) | AUC by farm | Faults alarmed | Healthy alarmed | Healthy flagged over half the time |
|---|---|---|---|---|---|---|
| As scored in ADR 0026 | 0.64 [0.49, 0.80] | +0.00 [+0.00, +0.00] | B 0.91, C 0.61 | 27/33 | 27/40 | 9/40 |
| Each sensor's offset corrected, learned from the 14 days of rows before the window | 0.64 [0.49, 0.80] | +0.00 [-0.02, +0.03] | B 0.91, C 0.61 | 24/33 | 22/40 | 7/40 |
| Model fitted on the first half of the training year only (older, less data, fewer seasons) | 0.55 [0.39, 0.71] | -0.09 [-0.17, -0.01] | B 0.80, C 0.51 | 18/33 | 16/40 | 6/40 |
