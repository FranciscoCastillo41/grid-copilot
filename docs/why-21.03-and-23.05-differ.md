# Why the detector worked on HAI 21.03 and not on 23.05

Plain-English notes on the shift behind the Phase 3 exam result: eTaPR F1 0.743 on held-out 21.03, 0.221 on 23.05
(runs `hai-21.03-20261219T222456Z` and `hai-23.05-exam-20261219T230608Z`). This note covers diagnosis and
calibration only. Does re-fitting the alarm line fix it? **No.** In the ADR 0012 study (run `hai-23.05-recal-20261220T012743Z`), the
best re-fitted line caught 9 of 52 attacks at 1.27 false alarms a day (F1 0.205), against 13 of 52 at 2.22 (F1 0.221)
for the exam's line.

## Short answer

It is the same physical testbed: a boiler (P1), a turbine (P2), water treatment (P3) and a hardware-in-the-loop
power-grid simulator (P4). But it is **not the same plant as the detector sees it**. Between versions the
operators changed the instrumentation and control logic, cut the normal training data, and, most of all,
deliberately made the attacks harder to see. An anomaly detector learns "what normal looks like for *these*
sensors under *these* operating conditions", so each of these changes moves the ground under it.

## What changed, with evidence

**1. The sensor list changed much more than "79 vs 86" suggests.** Comparing the tag lists in our own run records
(`evals/results/hai-21.03-validation.json` against `evals/results/hai-23.05-exam.json`):

- Only **59 tags are shared**. 23.05 **adds 27** and **drops 20**.
- Boiler: the internal block tags `P1_B2004 … P1_B4022` (8 tags) are gone. A new pump (`P1_PP04`, with its demand
  and setpoint), a third temperature sensor (`P1_TIT03`) and a high-high pressure switch (`P1_PIT01_HH`) are new.
- Turbine: the X/Y vibration pairs (`P2_VXT02/03`, `P2_VYT02/03`) are replaced by four new vibration channels
  (`P2_VIBTR01–04`). `P2_SIT02`, `P2_CO_rpm` and `P2_HILout` are gone, and new switch and lamp tags (`P2_MASW`,
  `P2_SCO`, `P2_SCST`, …) appear.
- Seven DCS controller outputs (`x1001_05_SETPOINT_OUT … x1003_24_SUM_OUT`) are new. These are values inside the
  control logic, not field sensors.
- After dropping tags that never move in training, PCA sees 57 inputs on 21.03 and 66 on 23.05. Because the
  detectors are retrained on 23.05, the new tags don't *break* the model. They do mean that the 21.03 choices
  ("alarm at 0.79 × the normal-data line") were tuned for a different set of signals.

The HAI maintainers' own table lists 78 data points for 21.03 and 86 for 22.04 and 23.05, and adds a separate
HAIEnd 23.05 release with 225 points from the boiler DCS's internal control logic
([icsdataset/hai README](https://github.com/icsdataset/hai)). Our 21.03 run record has 79 tag columns; we
have not traced the one-column difference from the README's count.

**2. The attacks were redesigned to be stealthier.** The maintainers say that from 22.04 the attacks are "more
sophisticated", about **four times harder to detect** than in 21.03 ([HAI README](https://github.com/icsdataset/hai);
[DeepWiki summary](https://deepwiki.com/icsdataset/hai)). The 21.03 design paper describes attacks on the four
variables of each control loop (setpoint, measured value, control output, control parameter). It includes
setpoint changes hidden from the operator's screen and sensor replay that holds a reading at an earlier value
([Shin et al., CSET '21](https://cset21.isi.edu/papers/cset21-1.pdf)). A stealthier attack keeps every individual
sensor inside its normal range and moves the process slowly, which is exactly what a "how far from normal" score
is worst at. It also explains why misses dominate on 23.05: 13 of 52 caught, against 21 of 25 on held-out 21.03.

**3. Per-process labels were removed.** From 22.04 the label files have no per-process columns
([HAI README](https://github.com/icsdataset/hai)). We therefore can't say from labels alone whether 23.05 misses
cluster in the boiler or the turbine. The ADR 0012 diagnosis infers each attack's process from its most deviating
tag and marks that as inferred.

**4. Less normal data, different operating conditions.** 23.05 has 249 h of normal training data against 352 h for
21.03 ([HAI README](https://github.com/icsdataset/hai)). Our own fit used 761,880 rows on 23.05 against 783,303 on
21.03. The CNN's 1-false-alarm-per-day line on the training tail more than doubled (44.3 to 100.2), while PCA's
barely moved (23.76 to 23.86). Normal behaviour itself is noisier for the CNN on 23.05, so any line copied from
21.03 lands in a different place.

**5. It's not only the alarm line.** On 23.05 the raw scores separate attack seconds from normal seconds less well
(AUROC 0.64–0.77 across detectors, exam report), so better ranking matters as well as a better line. If the score
can't tell attack from normal, no threshold choice fixes that. The ADR 0012 in-sample ceiling measures how much a
perfect per-site line could recover.

## What other researchers found

- **Our result is in the normal range for 23.05.** A 2026 study of evaluation protocols on HAI 23.05
  ([Martínez Giracca & López Pires, *Computers* 15(11):850](https://www.mdpi.com/2073-431x/15/11/850)) reports
  that no detector they tested met one false alarm a day on the 23.05 test data. TranAD, their best
  semi-supervised detector, scored point-wise F1 0.364. Tuning the threshold on the test data plus point-adjustment
  roughly doubled that, and random scores beat every detector under point-adjustment. Published HAI scores span
  under 0.3 to over 0.95, mostly because of evaluation choices. This is why we report eTaPR with a frozen threshold.
- **Shift is the main suspect there too.** Radovanovic et al. (2026) evaluated LSTM, VAE, graph-attention and
  Kalman-filter detectors on HAI 23.05. They measured F1 of about 0.50–0.53, against about 0.77–0.80 on their
  synthetic validation, and attribute the drop mainly to distribution shift
  ([*MAKE* 8(9):276](https://www.mdpi.com/2504-4990/8/9/276)). A follow-up splits this "reality gap" into
  cross-regime, operating-point and temporal shift. In their SWaT case study, re-fitting the global threshold per
  site helped, while fixing the one drifted sensor alone did not
  ([*MAKE* 8(10):306](https://www.mdpi.com/2504-4990/8/10/306)). That is the same question ADR 0012 tests on 23.05.
- **For scale:** on the earlier HAICon 2020 contest data, the winning team scored 0.938 on a lenient eTaPR
  setting (δ = 180 s, a 3-minute grace window), against 0.842 for the organisers' baseline
  ([Shin et al., CSET '21](https://cset21.isi.edu/papers/cset21-1.pdf)). Those numbers are not comparable to ours,
  which use δ = 0.

## What this means for the product

A site needs its own calibration, and probably its own retraining whenever instrumentation or control logic changes.
But a better line is not enough on its own: even the best PCA line picked with 23.05's own labels reached only F1 0.091
on test1 and 0.239 on test2 (the in-sample ceiling in [the ADR 0012 report](../evals/results/hai-23.05-recal.md)).
Stealthier attacks need a better detector. The layered votes (ADR 0013, 0015) and the graph detector (ADR 0016) have
not beaten PCA so far.
