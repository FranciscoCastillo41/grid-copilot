# 0027 · Siblings, temperatures and relearning on ten years of turbines: test plan

**Status:** Accepted, pre-registered (2026-12-22). Frozen before any Hill of Towie reading was opened.

Only the dataset's README, field and alarm lists, retrofit dates, turbine positions, table sizes and the files' header lines had
been read. The code was dry-run on a made-up farm of the same size. The first version of this file
(`ea8c5de`) made relearning the headline. A review of its design and the published evidence below changed that, still
before any data was opened.

**Context:** on real turbines (ADR 0026) the detector alarmed before 27/33 faults and on 27/40 healthy windows. We
suspected drift from the training year. On the same spent farms ([report](../../evals/results/care-v6-drift.md),
exploratory, made after the labels were seen) correcting each sensor's offset from the rows before the window silenced
some healthy turbines and lost some faults, with no clear change in how well the two are told apart. Published work points the
same way: on [five wind farms](https://wes.copernicus.org/preprints/wes-2022-120/wes-2022-120-manuscript-version3.pdf)
retraining after a bearing replacement showed no clear gain, while subtracting the farm's median removed season and
weather, and a linear model of each temperature improved on that. So relearning is a supporting part here, and the
question is whether **siblings** and **temperature models** separate sick turbines from healthy ones.

**Data:** [Hill of Towie v2](https://zenodo.org/records/20204946) (RES for TRIG, CC BY 4.0): 21 turbines of one model at
one site, 10-minute rows, 2016 to April 2026, an alarm log, and downtime per turbine to August 2024. No fault labels.

**Decision:**

1. **Turbines.** T03, T06, T09, T12, T15, T18 and T21 are development. The other 14 are held out and scored once, after
   the parameters are frozen. All share a site and weather, so a good result holds for this farm, not for any farm.
2. **Inputs.** The `_mean` fields in the publisher's field list, less 14 that some files lack (`ABSENT` in `hot_data.py`), only rows where the turbine ran the full 10 minutes
   (`wtc_ScInOper_timeon` = 600). Readings outside physical limits are failed sensors (temperatures −40 to 250 °C; wind,
   power, speed and pitch limits are in `hot_data.py`). A score is the worst signal's error in spreads, averaged over 10
   rows. The alarm is ADR 0026's counter (72 net rows over the line), now **capped at 72**: uncapped, an alarm takes as
   long again to clear as it lasted, which over years hides whether relearning helps. It holds its count while there is
   no score, and clears after 7 days without one or once the turbine has not been ready to run for 24 h (missing rows
   count as not ready): someone has been at the machine.
3. **Arms.** Each adds one thing to the one before, so a difference has one cause:
   - *A, static PCA:* ADR 0026's detector, fitted on 2016.
   - *B, static temperatures:* a ridge regression per component temperature from the operating signals (wind, power, speeds,
     pitch, ambient; each now, averaged over the last hour and six hours, and squared; penalty 1e-4 per row). Only
     temperatures are scored.
   - *C, B + siblings:* minus the median residual, in °C, of its 6 nearest siblings in the same group (development or
     held out). Under 3 running: no score.
   - *D, C + naive relearning:* refitted monthly on the last 12 months.
   - *E, C + guarded relearning:* item 4.
   Each fit takes its error spread and alarm anchor from every fifth 10-day block of its training period, which it does not
   fit on, so that every season is in them.
4. **Guarded relearning, each month:** (a) candidate rows are the 12 months ending 60 days ago; (b) compare the newest
   30 days of them with the *reference* model, which is the 2016 fit until a person accepts another; (c) if no
   temperature's mean residual is over the budget `B`, refit; the reference does **not** move, so small steps add up
   against it; (d) otherwise keep the old model and raise one *review notice*. The simulated person takes 30 days, then
   accepts, and the reference moves. They accept during an injected fault too, but the notice counts as catching it. Rows
   in alarm are not excluded, because that would lock a drifted machine out of relearning for good.
5. **False alarms, defined.** Healthy time is running time outside the 60 days before and 14 days after any stop of 24 h
   or more, whatever its cause, up to August 2024. The measure is the **share of healthy time in alarm**, over the time that arm could score (how
   much is reported); alarm starts and
   notices per turbine per 30 days are reported beside it. Counting starts alone would score a permanent alarm as one.
6. **Freezing.** `k` per arm, and `B` from {1, 2, 3} spreads, are chosen on development turbines **in 2017 only**: the
   lowest `B` with at most one notice per turbine that year (else 3), and the lowest `k`, of 64 log-spaced values in [0.25, 16],
   whose alarm share is at most 1%, itself and both grid neighbours (else 16). That share leaves out the turbine most in
   alarm, so one sick turbine cannot set the line. An arm with no line within budget supports no claim. December's
   healthy time depends on whether a stop follows by February 2018; no 2018 reading is used. Later years never touch it, so ageing stays
   visible.
7. **Real stops.** At least 24 h of downtime, joining gaps under 6 h, not when 5 or more turbines are down in the same
   hour, and not when the longest alarm in it has a code from this list: 20, 25, 102, 1005, 3130, 8000, 8210, 8230, 8234, 8235,
   8236, 10105 (every code the publisher describes; none is a component fault). The 60 days before are its run-up. Each is
   matched to a 60-day block of healthy time on another turbine over the same dates. Planned service cannot be told from
   repair, so this is weaker evidence than item 8. A run-up that overlaps an earlier long stop, or the 14 days after it, is
   left out.
8. **Slow faults we add.** Per held-out turbine, 8 copies: gearbox bearing, generator bearing, main bearing and gear oil
   temperature, each climbing in a line by 5 or 10 °C over 180 days, from a start date drawn with seed 7 in 2018 to 2021
   (T13: early enough to end before its own retrofit in September 2021, after which T13 is left out entirely). The
   refits run on the copy; siblings stay as they were. Caught: the copy is in alarm, or has a notice naming that sensor, at
   a time before the ramp ends when the untouched turbine has no alarm within 30 days and no notice within 62 (notices come monthly, so one step early
   or late is the same notice). Catches by alarm alone are reported too. An arm that is always in alarm
   therefore catches nothing.
9. **Rehearsal.** Once the lines are committed, the exam's whole path runs on the development turbines, later years
   included, to find crashes. After it only crashes are fixed; no line, rule or arm changes.
10. **Claims** on the held-out turbines, 2018 to June 2022, before the blade retrofit. Intervals are 95%, 2000 resamples
   of turbines crossed with calendar quarters, seed 7, because turbines share weather.
   - *Primary:* C catches more injected faults than B, and the interval of its alarm share minus B's stays below 1 point.
   - *Secondary, no correction for several claims:* B against A on the same two measures; A's alarm share in January 2020
     to June 2022 is above its 2018 share (age hurts); E's alarm share is below C's (relearning helps); E catches more
     than D (the guard matters); C's run-ups alarmed minus matched healthy blocks alarmed is above 0.
   A claim whose interval includes 0 is not made. The retrofit period is described, not claimed. All of it is published.

**Result** (run `hot-v2-20261222T175206Z`, git `e4bd06b`, clean tree; [`report`](../../evals/results/hot-v2.md)):
**the primary claim holds. Subtracting the siblings makes a temperature model usable for years; nothing here shows it
warns of real stops.**

| 14 held-out turbines, 2018 to June 2022 | Healthy time in alarm | Added faults caught | Alarmed before real stops | Alarmed on healthy twins |
|---|---|---|---|---|
| A: static PCA | 55.8% [39.0%, 72.2%] | 17/112 | 45/48 | 42/48 |
| B: static temperature models | 39.4% [28.0%, 51.9%] | 6/112 | 46/48 | 48/48 |
| C: B, minus siblings | 2.7% [1.0%, 6.1%] | 55/112 | 18/48 | 20/48 |
| D: C, relearned monthly | 1.2% [0.6%, 2.2%] | 39/112 | 21/48 | 16/48 |
| E: C, relearned behind the guard | 1.5% [0.4%, 4.1%] | 49/112 | 14/48 | 12/48 |

- *Primary, holds:* C catches 44 points more added faults than B [+28, +61] with 37 points less healthy time in alarm
  [−49, −25]. The two halves are linked: B is in alarm so often that few of its catches can count (item 8).
- *A model fitted once goes stale:* PCA's share of healthy time in alarm rose 74 points [+64, +85] from 2018 to
  2020–2022.
- *Not shown:* that temperature models alone beat PCA at catching (−10 points [−32, +6]), that guarded relearning lowers C's
  alarms (−1.2 points [−3.3, +0.3]), or that the guard catches more than naive relearning (+9 points [−7, +24]).
- *Real stops, no signal:* C alarms before 18 of 48 real stops and on 20 of 48 healthy twins (−4 points [−40, +36]). The interval is
  wide and planned service is mixed in, so this neither shows nor rules out early warning.
- *The catches are of ramps we added,* to one temperature at a time. C catches 38/56 at 10 °C but 17/56 at 5 °C, a median of
  112 days into a 180-day ramp.
- *One farm.* The lines were chosen on seven other turbines of the same model on the same hill.

After the freeze and before any reading was scored, two file-format facts were fixed: 14 described fields do not exist, and midnight
is written as a bare date. The held-out turbines are now spent.

**Alternatives considered:**
- *Relearning as the headline:* the first version; see Context.
- *Kelmarsh:* 6 turbines, too few to split and still have siblings. *Petrobras 3W:* short well records, no ageing.
- *A bigger model:* CNN, graph and LSTM did not beat PCA here (ADR 0009, 0016, 0025).

**Consequences:** siblings need several like machines, so this cannot help HAI, which is one plant. Nothing here is
served and no contract changes. The held-out turbines are spent after one run. Electrical and control faults may stay
invisible in 10-minute averages.

**Verification:** tests on synthetic turbines: a future row cannot change an earlier score; farm-wide drift cancels
between siblings and one turbine's does not; naive relearning absorbs a slow ramp that guarded reports; stop, healthy-time
and matching rules agree with hand-worked logs.
