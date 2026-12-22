# 0027 · Siblings, temperatures and relearning on ten years of turbines: test plan

**Status:** Proposed, draft (2026-12-22). To be frozen before any Hill of Towie value is opened.

Only the dataset's README, field list, table sizes and retrofit dates have been read. The first version of this file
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
2. **Inputs.** The `_mean` fields in the publisher's field list, only rows where the turbine ran the full 10 minutes.
   The alarm counter resets after a stop of 24 h or more: someone has been at the machine.
3. **Arms.** Each adds one thing to the one before, so a difference has one cause:
   - *A, static PCA:* ADR 0026's detector, fitted on 2016.
   - *B, static temperatures:* a ridge regression per component temperature from the operating signals (wind, power, speeds,
     pitch, ambient). Only temperatures are scored.
   - *C, B + siblings:* minus the median residual, in °C, of 6 siblings fixed in advance. Under 3 running: no score.
   - *D, C + naive relearning:* refitted monthly on the last 12 months.
   - *E, C + guarded relearning:* item 4.
   Each fit takes its error spread and alarm anchor from blocks spread over its whole training period, not its last
   stretch, so that every season is in them.
4. **Guarded relearning, each month:** (a) candidate rows are the 12 months ending 60 days ago; (b) compare the newest
   30 days of them with the *reference* model, which is the 2016 fit until a person accepts another; (c) if no
   temperature's mean residual is over the budget `B`, refit; the reference does **not** move, so small steps add up
   against it; (d) otherwise keep the old model and raise one *review notice*. The simulated person takes 30 days, then
   accepts, and the reference moves. They accept during an injected fault too, but the notice counts as catching it. Rows
   in alarm are not excluded, because that would lock a drifted machine out of relearning for good.
5. **False alarms, defined.** Healthy time is running time outside the 60 days before and 14 days after any stop of 24 h
   or more, whatever its cause, up to August 2024. The measure is the **share of healthy time in alarm**; alarm starts and
   notices per turbine per 30 days are reported beside it. Counting starts alone would score a permanent alarm as one.
6. **Freezing.** `k` per arm, and `B` from {1, 2, 3} spreads, are chosen on development turbines **in 2017 only**: the
   lowest `k` whose alarm share is at most 1%, itself and both grid neighbours. Later years never touch it, so ageing stays
   visible.
7. **Real stops.** At least 24 h of downtime, joining gaps under 6 h, not when 5 or more turbines are down in the same
   hour, and not when the longest alarm in it has a code from this list: 20, 25, 102, 1005, 3130, 8000, 8210, 8230, 8234, 8235,
   8236, 10105 (every code the publisher describes; none is a component fault). The 60 days before are its run-up. Each is
   matched to a 60-day block of healthy time on another turbine over the same dates. Planned service cannot be told from
   repair, so this is weaker evidence than item 8.
8. **Slow faults we add.** Per held-out turbine, 8 copies: gearbox bearing, generator bearing, main bearing and gear oil
   temperature, each climbing in a line by 5 or 10 °C over 180 days, from a start date drawn with seed 7 in 2018 to 2021. The
   refits run on the copy; siblings stay as they were. Caught: the copy is in alarm, or has a notice naming that sensor, at
   a time before the ramp ends when the untouched turbine has neither within 30 days.
9. **Claims** on the held-out turbines, 2018 to June 2022, before the blade retrofit. Intervals are 95%, 2000 resamples
   of turbines crossed with calendar quarters, seed 7, because turbines share weather.
   - *Primary:* C catches more injected faults than B, with an alarm share no higher.
   - *Secondary, no correction for several claims:* B against A on the same two measures; A's alarm share in January 2020
     to June 2022 is above its 2018 share (age hurts); E's alarm share is below C's (relearning helps); E catches more
     than D (the guard matters); C's run-ups alarmed minus matched healthy blocks alarmed is above 0.
   A claim whose interval includes 0 is not made. The retrofit period is described, not claimed. All of it is published.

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
