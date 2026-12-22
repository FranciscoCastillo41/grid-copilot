# 0026 · Test on real wind turbines: CARE to Compare, pre-registered

**Status:** Accepted (2026-12-22, accepted as proposed under the project's standing rule)

Written and committed before the dataset was downloaded. The git history of this file is the proof: every commit that
adds a result comes after it.

**Context:** every result so far is on HAI, a testbed with staged attacks. The roadmap asks whether the detector finds
real faults on real machines, with the answer published either way.
[CARE to Compare](https://zenodo.org/records/15846963) (v6, CC BY-SA 4.0;
[paper](https://arxiv.org/abs/2404.10320)) has 95 datasets from 36 turbines at three wind farms. Each holds about a
year of one turbine's training data and 4 to 98 days of prediction data, at one row per 10 minutes. 45 end in a fault
with a labelled run-up; 50 are normal, with a labelled window of the same kind. HAI is one row per second, and its
attacks last minutes; these faults develop over days. The recipe cannot carry over untouched, and choosing how to change
it after seeing the scores would prove nothing.

**Decision:**

1. **Piles, by whole wind farm.** Farm A (22 datasets) is development: its labels may be looked at, and the one free
   parameter is chosen there. Farms B and C (73 datasets, 31 turbines) are held out. Their `event_info.csv` files, which
   hold the labels, are read only after the frozen parameters are on disk, and once.
2. **One model per dataset,** as the paper does: fitted on that dataset's own training rows, never on its prediction rows.
   The detector is the champion as it stands: PCA at 99% variance, score = worst tag's rebuild error in units of its
   normal spread, smoothed over the last 10 rows. Z-score and Isolation Forest run beside it as baselines.
   **PCA is the headline whatever the others score.**
3. **Inputs.** 10-minute averages only. Counters are dropped; angles become sine and cosine. Only rows whose turbine
   status is normal (0 or 2, the paper's definition) are used, in training and in scoring: a stopped turbine is not a
   fault warning, and the status is known live. Tags with over 1% missing values in training are dropped, then rows
   with any missing value. Farms B and C arrive with missing values already written as 0; they are left as delivered.
   The last 15% of training rows is the tail for the error spread and the anchor, after a one-day purge.
4. **Two alarm rules, both reported.**
   - *As shipped:* HAI's rule with rows in place of seconds. An alarm is any run above `k × anchor`, with the anchor at 1
     false alarm a day on the tail and each detector's `k` as frozen on HAI 21.03 (PCA 0.794). Nothing is tuned.
   - *Retimed (headline):* a row is flagged when it is above `k × anchor`. A counter goes up one per flagged row and
     down one per unflagged row, never below 0. The alarm starts when it reaches 72, half a day of net evidence and the
     dataset's own published rule, and clears when it is back at 0.
   - The retimed `k` is chosen on farm A from 64 log-spaced values in [0.5, 8]: highest CARE score subject to at most 1
     false alarm per turbine per 30 days, judged by the worst of the value and its two grid neighbours, ties to the
     larger `k`. If no value meets the budget, the one with the fewest false alarms, and the report says so.
5. **What is reported on B and C,** pooled and per farm:
   - *Faults caught:* an alarm is on at some row inside the labelled window, which ends when the fault starts. Alarms
     already on when the window opened are counted separately, because the paper says labelled starts may be late.
   - *The same number on the normal datasets' windows.* An alarm that is often on catches faults by luck. The answer to
     the question is the **gap** between the two shares, and "it finds real faults" is claimed only if the 95% interval
     of PCA's retimed gap excludes 0.
   - *False alarms per turbine per 30 days* of normal-status time, outside labelled fault windows and before the fault.
   - *Warning time:* from the first alarm row inside the window to the fault, median over the caught.
   - *CARE score* with its four parts, for comparison with the paper (about 0.66 for its tuned autoencoder). Two known
     differences: earliness is taken over normal-status rows, and the paper's models were tuned per farm on all three.
   - Intervals: 95% percentile bootstrap, 2000 resamples of whole **turbines**, seed 7, because one turbine has several
     datasets and they are not independent.
6. **eTaPR is not used.** It scores how well alarm seconds line up with attack seconds. Here the labelled window is a
   run-up whose start is uncertain, and only the warning before the fault has value.
7. **No contract change.** `sensor_frame.v1` means a 1 Hz grid. The evaluation reads the published archive directly,
   checked against its MD5, and nothing here is served. Serving 10-minute data would need a contract version.
8. **If the result is poor it is published as it is.** Any later improvement is a new ADR, and B and C are then spent.

**Amendments after a code review, before any file of the dataset was opened:**
- *An alarm that starts before a fault window and runs into it counts twice:* as caught (already on) and as a false
  alarm. Otherwise an alarm stuck on for weeks would score as a free catch. Already-on is reported for normal windows too.
- *A dataset with no usable prediction rows* counts as a missed fault or as a normal window without an alarm, and is left
  out of CARE accuracy. The number of rows left out is reported per dataset.
- *CARE coverage counts flags after the fault as wrong,* as the authors' own package does; our false-alarm rate does not.
- *The held-out scores are saved and hashed before the labels are read.* If reading the labels or writing the report
  fails, the report may be redone on exactly those scores and lines (`--report-only`); the lock refuses any others.
- *Known risk, left as it is:* a sensor that shifts during the training tail widens PCA's error spread and can hide
  later faults on that turbine. Each dataset's anchor is in the report so this can be seen.

**Amendment after opening farm A, before any score was computed and before any farm B or C label was read:**
- *Farm A's status column gives the answer away, so it is not used on farm A's prediction rows.* It was written from the
  fault log: in 11 of its 12 fault windows every row carries an abnormal status (in the last, 44%), and in all 10 normal
  windows none does. Item 3 as written would have left almost nothing to score there; using the status as a signal would
  have caught every fault without a detector. It still cleans farm A's training rows. Farms B and C keep item 3, because
  their status comes from the turbines. So `k` is chosen with stopped rows counted and applied where they are not.
- *Farm A has 12 faults and 10 normal datasets,* not the paper's 11 and 11: v6 relabelled one.
- Farm A was then scored once as a dry run of the code. Nothing in the design changed after it.

**Result** (run `care-v6-20261222T035849Z`, git `709b893`, clean tree; [report](../../evals/results/care-v6.md)):
**we cannot claim it finds real faults.** It alarmed before most of them, and nearly as often on healthy turbines.

| Farms B and C, 73 datasets, 31 turbines | PCA, retimed (headline) | PCA, as shipped |
|---|---|---|
| Faults with an alarm in the run-up | 27/33 (3 already on) | 33/33 (14 already on) |
| Healthy windows with an alarm | 27/40 (3 already on) | 40/40 (12 already on) |
| Gap between the shares, 95% interval | +0.14 [-0.08, +0.37] | 0.00 |
| False alarms per turbine per 30 days | 1.66 [1.20, 2.14] | 52.4 |
| Median warning, when caught | 16.8 days | 19.0 days |
| CARE score | 0.62 [0.54, 0.69] | 0.36 |

- *The interval includes 0,* so by the rule set in advance the claim fails. The baselines do no better: gaps of +0.06
  (z-score) and -0.04 (Isolation Forest).
- *The line did not transfer.* On farm A the chosen `k` gave no false alarms in 199 turbine-days. On B and C the same
  line gave 1.66 a month, over the budget of 1. This is the HAI 22.04 and 23.05 finding again, on real machines.
- *The unchanged HAI rule is unusable here:* about 1.7 false alarms per turbine per day.
- *The CARE score flatters it.* 0.62 is near the paper's 0.66 for its tuned autoencoder, yet the gap shows how little of
  that is telling sick turbines from healthy ones. Quote both or neither.

Seen after the labels, so ideas and not evidence:
- 9 of the 40 healthy datasets are flagged on more than half their rows. The turbine had moved away from its training
  year, and a model fitted once calls that a fault for good.
- Farm B alone shows a gap of +0.44 [+0.11, +0.78] (6/6 faults, 5/9 healthy). It has 6 faults, and their windows are
  longer (median 36 days against 13), which gives a random alarm more time to land. Farm C, with 27 faults, shows +0.07.
- Many of farm C's labels are electrical or pitch-control faults, such as a failed communication card, that averages over
  10 minutes may never show.

**Alternatives considered:**
- *Kelmarsh:* one site over many years, but no fault labels; deriving them ourselves would mean marking our own exam.
- *Petrobras 3W:* 1 Hz like HAI, but oil wells with short instances, so no year of normal data per machine to learn from.
- *Choose `k` on all three farms, as the paper did:* a better score, and no evidence that it works on a farm it has not seen.
- *Interpolate to 1 Hz so nothing changes:* invents 599 of every 600 rows.
- *Alarm on every row above the line only:* simplest, and kept as the "as shipped" row, but a 10-minute blip on one of
  many turbines is not something an operator can act on.

**Consequences:** farm A has about 11 faults, so `k` rests on few events. Farm A's status codes were derived from a fault
log and B and C's come from the turbines, so the farms differ in more than their machines. The archive is 5.5 GB; it is
read in place, not unpacked, and never committed.

**Verification:** tests on a synthetic archive in the same layout: prediction rows cannot change the fit; held-out label files
cannot be read before the frozen file exists; counter, false alarms, warning time and CARE parts match hand-worked cases.
