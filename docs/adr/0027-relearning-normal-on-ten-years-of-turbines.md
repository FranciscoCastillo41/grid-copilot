# 0027 · Relearning normal as a machine ages: ten years of turbines, pre-registered

**Status:** Proposed (2026-12-22)

Committed before any value of the Hill of Towie data was opened. Only its README, field list, table sizes and retrofit
dates had been read. Every commit that adds a result comes after this one.

**Context:** on real turbines (ADR 0026) the detector alarmed before 27/33 faults and on 27/40 healthy windows. The first
suspect was drift away from the training year. We measured that on the same spent farms
([report](../../evals/results/care-v6-drift.md), exploratory, made after the labels were seen). Removing each sensor's
drift perfectly, which no live system could do, ends most alarms that stay on for weeks and does not help to tell faulty
from healthy. So **relearning is maintenance, not a cure**: it may keep false alarms steady over the years, and
something else has to separate a sick machine from a healthy one. The candidate is the machine's neighbours: they see the
same weather and age alongside it, so what they all do is not a fault. CARE has one year per dataset and hides its dates,
so it can test neither.

**Data:** [Hill of Towie v2](https://zenodo.org/records/20204946) (RES for TRIG, CC BY 4.0): 21 turbines of one model at
one site, 10-minute rows, 2016 to April 2026, an alarm log, and downtime per turbine to August 2024. It has **no fault
labels**, so item 6 fixes ours in advance.

**Decision:**

1. **Turbines.** T03, T06, T09, T12, T15, T18 and T21 are development. The other 14 are held out, scored once after the
   parameters are frozen. All 21 share a site and weather, so a good result holds for this farm, not for any farm.
2. **Inputs.** The `_mean` fields named in the publisher's field list; angles become sine and cosine. Only rows where the
   turbine ran the full 10 minutes are used, which is known live. The missing-value rules of ADR 0026 apply.
3. **Five arms,** all PCA at 99% variance with ADR 0026's score, smoothing and up/down counter:
   - *static:* fitted once on 2016. Never changed.
   - *naive:* refitted on the 1st of each month on the last 12 months, whatever they hold.
   - *guarded:* as naive, with three limits. Rows newer than 60 days are not learned yet. Rows from 14 days before an
     alarm until it clears are never learned. And each tag has a **learning budget**: if its mean residual over the
     newest 30 admitted days, under the last accepted reference, is over `B` spreads, the refit waits and a *review
     notice* goes to a person. After a notice the refit is accepted and becomes the reference.
   - *static + siblings* and *guarded + siblings:* the residual minus the median residual of the other turbines in the
     same pile at the same time (at least 3 of them running).
   - **Headline: guarded + siblings.** The others show which part does the work.
   A notice interrupts a person, so it counts as an alarm everywhere below, for good and for bad.
4. **Freezing.** Per arm, `k` from ADR 0026's grid and, for guarded arms, `B` from {1, 2, 3}: most injected faults caught
   (item 7) on development turbines at no more than 1 false alarm per turbine per 30 days, with that ADR's neighbour guard.
5. **Period.** 2017 to June 2022 is the main result. From July 2022 the blades were retrofitted, a real change to the
   machine, so that period is reported apart: the retrofit should raise notices, not weeks of alarm.
6. **Real stops.** A stop is at least 24 h of downtime, joining gaps under 6 h. It does not count when 5 or more turbines
   are down together (grid, storm) or when the longest alarm during it is one the publisher lists as weather, icing, cable
   untwisting or lubrication. The 60 days before a stop are its run-up. Healthy windows are 60-day blocks with no stop
   inside or within 60 days after. The log cannot tell a repair from planned service, so this result is weaker evidence
   than item 7.
7. **Slow faults we add ourselves.** On copies of healthy stretches a sensor climbs in a straight line by 10 °C over 30,
   90, 180 or 365 days: gearbox bearing, generator bearing, main bearing or gear oil temperature. Caught means an alarm or
   notice before the ramp ends, starting when the untouched copy has none. This is a simple stand-in for a real fault.
8. **Claims, each decided by a 95% interval** (2000 resamples of whole turbines, seed 7) on the held-out turbines:
   - *Age hurts:* static false alarms per 30 days in 2020–2022 minus those in 2017 is above 0.
   - *Relearning holds:* the headline's false alarms minus static's, 2018 to June 2022, is below 0.
   - *It does not learn a slow fault as normal:* the headline's share of 180- and 365-day ramps caught, minus naive's, is
     above 0.
   - *It finds real trouble:* share of run-ups alarmed minus share of healthy windows alarmed is above 0.
   A claim whose interval includes 0 is not made. All four are published either way.

**Alternatives considered:**
- *Relearning only:* the first plan. The drift measurement says it cannot fix the healthy-turbine alarms.
- *Kelmarsh:* 6 turbines, too few to split and still have siblings. *Petrobras 3W:* short well records, no ageing.
- *Refuse any refit while a tag is drifting, with no notice:* nobody learns why the model went stale.
- *Learn only rows the detector calls normal:* a slow fault is called normal until it is large, so this alone fails.

**Consequences:** a relearning site needs a person to answer notices; their number is part of the result. The
siblings idea needs several like machines, so it cannot apply to HAI, which is one plant. Nothing here is served, and no
contract changes. Hill of Towie's held-out turbines are spent after one run.

**Verification:** tests on synthetic turbines: a refit never sees rows newer than its quarantine or inside an alarm; a
future row cannot change an earlier score; farm-wide drift cancels between siblings and one turbine's does not; naive
absorbs a slow ramp that guarded reports; stop rules match hand-worked logs.
