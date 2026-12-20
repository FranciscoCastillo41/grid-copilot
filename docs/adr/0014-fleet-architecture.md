# 0014 · Fleet architecture: one detector design, per-site signed bundles, edge detection, central registry

**Status:** Accepted (2026-12-20, accepted as proposed under the project's standing rule)

Numbered 0014: 0011 is the Phase 4 alert service (PR 10), 0012 the per-site recalibration study (PR 9) and 0013
the layered detector. The full design, with diagrams, is in
[`docs/design/fleet-architecture.md`](../design/fleet-architecture.md).

**Context:** The Phase 3 final exam (run `hai-23.05-exam-20261219T230608Z`) showed that a detector frozen on one
release of the HAI testbed does not transfer to the next: eTaPR F1 fell from 0.743 on held-out 21.03 to 0.221 on
23.05 (13 of 52 attacks caught, 2.22 false alarms/day). Only 59 tags are shared between the two releases (23.05
adds 27 and drops 20), the attacks were made stealthier, and there is less normal training data. A real fleet has
the same problem at every site and over time at each site. Phase 4 (ADR 0011) already serves a per-site champion
pinned by hash, and ADR 0012 measures how much per-site calibration recovers. What is missing is the system
around them: how a site's model is built, approved, shipped, watched and rolled back across hundreds of plants.

**Decision:**

1. **One detector design, many site bundles.** Every site runs the same code. Site differences are data: a
   versioned, signed **site bundle** (scorer artifact, alarm params, tag map, incident engine settings,
   provenance) addressed by one manifest hash. Plant-type templates give a new site its starting bundle.
2. **Detection at the edge.** One box (or one historian-tap VM) per site runs collector → Rust ingest → Go alert
   service. The alarm path never depends on the fleet layer or the WAN.
3. **One-way telemetry, controlled model delivery.** Incidents, operator verdicts, health and drift statistics go
   up over an outbound-only conduit (firewall or data diode). Raw sensor data stays at the site. Bundles come down
   only through a controlled inbound path and are checked (signature, per-file hashes, site id) before activation.
4. **A central fleet layer** holds the model registry (append-only, with eval run ids and approvals), the
   calibration pipeline with an eval gate, the drift monitor, the fleet dashboard and the Phase 5 copilot (read
   only, model-agnostic).
5. **Onboarding is a playbook:** map tags to a canonical asset model, learn normal for 2–4 weeks in shadow mode,
   calibrate to a false-alarm budget without attack labels, then shadow → canary → live with two human approvals
   per promotion.
6. **No automatic model changes at a live site.** Drift opens a recalibration proposal; the eval gate and a human
   decide. Rollback to the last good bundle is one step and is logged like any bundle change.
7. **This ADR sets direction only.** It changes no contract. The proposed contracts (`site_bundle.v1`,
   `tag_map.v1`, `fleet_uplink.v1`, a verdict field in `alerts_api.v1` 1.1) each get their own ADR, version and
   consumer tests when built, in the order in §11 of the design.

**Alternatives considered:**
- *One global model for all plants:* simplest to operate, but the 21.03 → 23.05 result is the counterexample: the
  same testbed with a changed tag list and new attacks lost about 70% of its eTaPR F1.
- *A bespoke model per plant:* fits each plant best, but every site becomes a project, cost per site never falls,
  and nothing learned at one site helps another.
- *Centralise raw data and detect in the cloud:* one place to run everything, but alarms then depend on the WAN,
  about 59 MB per site per day must leave the plant, and it fights NERC CIP perimeter rules and data diodes.
- *Automatic continuous retraining:* adapts fastest, but a slow stealthy attack can be learned as normal, and an
  unapproved model change is not acceptable to an auditor or an operator.

**Consequences:** Per-site cost is dominated by onboarding and operator time, so both are designed to shrink:
onboarding becomes a playbook and every site runs to a false-alarm budget. Every alarm is traceable to a signed,
approved bundle and its eval run. What gets harder: we now own a registry, a signing key and a canonical asset
model, each of which must be maintained; bundle delivery through a diode is a manual step at the strictest sites;
and a tag map must be built and reviewed for every site.

**Verification:**
- Phase 4 load test already shows the edge has headroom: 1,000 plants at 1 Hz with p99 sensor-to-visible 8.87 ms
  against a 2 s budget (`serve/BENCHMARKS.md`, PR 10; to be re-run on the Mac).
- ADR 0012's label-free (n = 0) points show whether a false-alarm-budget calibration recovers useful detection on
  23.05; if it does not, step 5 needs labelled incidents before go-live, and this ADR is revisited.
- When the bundle loader lands: a test that every incident event carries a bundle id resolvable to an eval run,
  a tampered-bundle test (bad signature or hash is refused and the last good bundle keeps serving), and a rollback
  test (retires the open incident as `model_changed`).
- At pilot: false alarms per site per day against budget, and onboarding time per site, tracked on the fleet
  dashboard.
