# 0028 · Control-loop detector challenger, pre-registered on 21.03

**Status:** Accepted (2026-12-22)

Written and committed before any score of the model it describes was computed on a labelled file. The git history of
this file is the proof: every commit that adds a result comes after it.

**Amended before any result (2026-12-22).** Code review ran while the first run was still fitting. I stopped that run
during its fifth and last fit, before it opened a labelled file; it wrote nothing. Four changes, each from training data or
the manual: errors are centred on their train-tail mean; the idle valve PCV02 is left out; the level controller sees
FCV03D; the temperature loop is split into its two nested loops.

**Context:** PCA is the champion (held-out 21.03 eTaPR F1 0.743, 21/25 attacks, 0.36 false alarms/day) but fell to
28/58 attacks on 22.04 and 13/52 on 23.05. It learns how all sensors move together. A 2026 preprint,
[LoopRes](https://www.researchsquare.com/article/rs-11601690/v1), instead models each documented control loop and reports
71.2% and 45.8% of attacks caught on those two releases, against 43.1% and 34.6% for PCA, with every detector's line set
on test data to alarm on 0.1% of normal seconds. Our lagged physics pairs (ADR 0013) and the graph (ADR 0016) also
used plant structure and lost to PCA, but neither modelled the controller: what the setpoint and the reading should
make it command. This is our own implementation of the idea, not a reproduction.

**Decision:**

1. **Model `loop` (`model/src/grid_model/models/loop.py`).** Two models per loop. The *controller* model predicts the commands and
   valve positions from the last 60 s of setpoint and measured variable and their current values. The *plant* model
   predicts the measured variable from the last 60 s of commands, positions and feed-forward signals and their current
   values. Score = the worst predicted signal's error, minus its train-tail mean and in units of its train-tail
   spread, smoothed over 10 s as for every other detector.
2. **Six loops,** with roles from the HAI manual's control-loop chapter and tag table: pressure, level, flow and
   temperature on the boiler, turbine speed, and water-treatment level. The list is in the configs. The seventh, cooling, has no
   tags in 21.03. Temperature is a cascade in the manual, so it is modelled as two: temperature to flow setpoint, and flow
   setpoint to valves with FT02 as the measured flow. The level controller is told the outflow command FCV03D, as in
   the manual. `P2_HILout` and `P2_CO_rpm` are not in the manual; their roles are inferred from training data.
   Tags outside the loops are not watched, so attacks there will be missed. That includes the pressure valve PCV02: its
   command is constant in training, and its position gauge shifts by over 40 standard deviations between training files, so
   without own history it alone set the score.
3. **Four versions, all declared here:** two forms by two inputs.
   - *Form:* `linear`, ridge regression with penalty 1e-4 per row on normalised tags, fitted on every training second;
     `neural`, two hidden layers of 128, Adam 1e-3, batch 512, at most 10 epochs, patience 2 on train-tail loss, every
     5th second, seed 7.
   - *Inputs:* `own_history`, where a prediction also sees the past 60 s of the signal it predicts, as LoopRes does; and
     `no_own_history`. With its own past, a false reading that lasts becomes the new normal within a minute and
     only the start of the attack shows. Without it the prediction is rougher and the error lasts.
4. **Same piles and rule as ADR 0009 and 0025.** Fit on train1–3, train tail = last 15%, purge 60 s, anchor at 1 false
   alarm/day on the tail, `k` from 64 log-spaced values in [0.25, 8.0] on validation (test2 + test4). The version best on
   validation is the **declared challenger**; only it can win, and the other three are reported beside it.
5. **Comparison on held-out 21.03, fifth look.** PCA copied verbatim from `evals/frozen/hai-21.03.json`, ADR 0007 rule, paired
   bootstrap. A win is claimed in prose only when a paired interval excludes zero. Four earlier detectors read this
   pile, so it can rank, not confirm.
6. **A second scoring close to LoopRes,** reported and never selected on: line = 99.9th percentile of normal validation seconds,
   caught = an alarm from the attack's start to 59 s after its end. Ours sets the line on validation, theirs on test.
7. **If a neural version is declared,** it is retrained with seeds 8 and 9 and scored on validation at its frozen `k`.
8. **HAI 20.07 stays unread.** If the challenger clearly beats PCA, spending it is Francisco's decision. 22.04 and 23.05 are
   spent. LoopRes's published results on them shaped this design, so a later score there would not be a clean test.

**What was seen first:** training files (value ranges and correlations of the loop tags, to tell which turbine tag is the
controller's output) and the manual. Its attack tables were visible while searching for the loop chapter. They name
B4002 as a temperature setpoint; the tag table says the same, and it is included for that reason.

**Result** (run `hai-21.03-loop-20261222T164654Z`, git `22149c0`, clean tree, parameters sha256 `59ff94f9…`;
[`report`](../../evals/results/hai-21.03-loop.md)): **PCA stays champion.** The linear version without own history was
declared on validation (F1 0.599 vs PCA 0.547, line 1.23 × anchor).

| Held-out 21.03, fifth look | eTaPR F1 | Caught | False alarms/day | Median delay | Parameters |
|---|---|---|---|---|---|
| PCA | 0.743 [0.651, 0.818] | 21/25 | 0.36 | 24 s | 1,767 |
| Linear loops, no own history (declared) | 0.677 [0.530, 0.797] | 21/25 | 0.72 | 18 s | 3,743 |

- *No clear difference from PCA:* paired F1 difference −0.066 [−0.207, +0.051]. The validation lead (+0.052) was not clear
  either and did not carry over.
- *None of the other three beats PCA:* F1 0.599, 0.629 and 0.637. Linear with own history is clearly lower
  (−0.143 [−0.285, −0.031]).
- *Neural is not better than linear* in any clear way, so there is no case here for a bigger loop model.
- *Under the looser scoring* the declared version catches 21/25 and PCA 24/25, but PCA raises 6.50 false alarms a day
  there against 1.08. The two lines are not equally strict in alarms, so this ranks neither.
- *What it does not show:* LoopRes reports its gain on 22.04 and 23.05, where PCA falls apart. 21.03 is the release where
  PCA already does well, so this result neither confirms nor refutes theirs.

A linear version was declared, so the seed study in item 7 does not apply. HAI 20.07 stays unread.

**Alternatives considered:**
- *Copy LoopRes exactly:* it does not cover 21.03, and its two extra tags do not exist there.
- *Learn the loops from data:* its broken-pairing test lost 15 to 21 points, so the documented roles matter.
- *Vote with PCA:* only worth designing if the two catch different attacks; the report shows that.

**Consequences:** each site must list its loops and keep the list current. The alarm can name the loop, which helps the
copilot, but serving is not part of this ADR. The linear form is a matrix product and could be served without ONNX.

**Verification:** unit tests on a simulated tank: a future row cannot change an earlier score; the warm-up is exactly
60 s; a false reading raises the score; without its own past it stays visible; missing tags drop a setpoint or skip the
loop. The run test asserts held-out labels are read only after the frozen file exists.
