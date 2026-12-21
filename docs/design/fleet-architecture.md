# Fleet architecture: from one testbed to hundreds of plants

**Status:** Proposed design, adopted as direction by [ADR 0014](../adr/0014-fleet-architecture.md) (2026-12-20).
Nothing here is built yet unless §10 says it exists. Each new contract or service named below gets its own ADR
when it is built.

## The short version

Ship **one detector design** to every plant, and give each plant a small, signed, versioned **site bundle**: its
fitted model, its alarm line, its tag map and its alarm settings. Detection runs **at the plant**, on one small
box, and keeps working with no network. Only **incidents and health summaries go up**; raw sensor data stays on
site. A central **fleet layer** fits bundles, gates them on an evaluation, records who approved them, and watches
every site for drift. Onboarding a new plant is a **playbook** (map tags, learn normal in shadow mode, calibrate to
a false-alarm budget, canary, go live), not an engineering project.

Scaling to 500 plants then means 500 bundles and 500 edge boxes running the same binary, not 500 models.

## 1. Why: the 21.03 → 23.05 result

Phase 3 froze a PCA detector on HAI 21.03 and ran it once on HAI 23.05 as a final exam
([scorecard](../phase3-scorecard.md)):

| | Attacks caught | False alarms/day | eTaPR F1 | Run |
|---|---|---|---|---|
| 21.03 held-out | 21 / 25 | 0.36 | 0.743 | `hai-21.03-20261219T222456Z` |
| 23.05 final exam | 13 / 52 | 2.22 | 0.221 | `hai-23.05-exam-20261219T230608Z` |

It is the same physical testbed, but not the same plant as the detector sees it. From our own run records,
only **59 tags are shared** between the two releases: 23.05 adds 27 and drops 20 (turbine vibration channels
were replaced, boiler block tags removed, seven DCS controller outputs added). The maintainers also made the
attacks **about four times harder to detect** from 22.04 on, and normal training data fell from 352 h to 249 h.
The full analysis, with sources, is in
[`docs/why-21.03-and-23.05-differ.md`](../why-21.03-and-23.05-differ.md).

That is what a real fleet looks like: every plant has a different tag list, different operating points, and its
instrumentation changes over time. Three lessons drive this design:

1. **A model frozen on one site will not transfer as is.** Each site needs its own calibration, and a recalibration
   whenever its instrumentation or control logic changes. Phase 4 already serves a per-site champion (ADR 0011,
   item 9); ADR 0012 measured what moving the alarm line per site recovers: fewer false
   alarms, but fewer attacks caught too (at best 9 of 52, against 13 in the exam).
2. **Recalibration is needed but not sufficient.** On 23.05 the raw scores separate attack from normal less well
   (AUROC 0.64–0.77 in the exam report), so a better line alone cannot close the gap. A better detector
   would plug into the same bundle format; the layered one (ADR 0013, 0015) did not beat PCA.
3. **Tag lists drift.** Anything that is shared across sites (plant-type templates, physics pairs, the copilot's
   knowledge of what a tag means) must go through a mapping to a canonical asset model, not raw tag names.

## 2. Goals and non-goals

**Goals**
- One product: the same code at every site; per-site differences are data (a bundle), never a fork.
- Every alarm traceable to a signed, approved bundle, its evaluation run and its training data window.
- Edge keeps detecting and alerting with the fleet layer or the WAN down.
- Onboarding a site is repeatable by a field engineer with the playbook, and calibration needs no attack labels.
- Keep the cost per site falling as sites are added (the [cost model](#7-scaling-numbers) shows people and
  hardware dominate, so the levers are fewer false alarms and less per-site engineering).

**Non-goals**
- Control. The system is advisory only: no code path writes to, or sends commands to, a control system.
- Centralising raw plant data. Raw data stays at the plant; the fleet gets summaries.
- Fully automatic model updates. A human approves every bundle that reaches a live site.
- One global model for every plant (see ADR 0014, alternatives).

## 3. Architecture

```mermaid
flowchart LR
  subgraph SITE["Plant (one per site)"]
    direction TB
    subgraph OT["OT network: Purdue levels 0-2"]
      PLC["PLC / DCS"] --> HIST["Historian or OPC UA server"]
    end
    subgraph EDGE["Edge box: level 3 / site DMZ"]
      direction TB
      COL["Collector<br/>read-only subscription"] --> ING["Rust ingest<br/>validate, sensor_frame.v1"]
      ING --> ALR["Go alert service<br/>score, incident engine,<br/>SQLite log, outbox"]
      BUN[("Active site bundle<br/>+ last good bundle")] -.->|"loaded, hash checked"| ALR
      ALR --> LOCAL["Local console, pager,<br/>ticket webhooks"]
      ALR --> AGT["Uplink agent<br/>incidents, health, drift stats"]
      VER["Bundle verifier<br/>signature + hashes"] --> BUN
    end
    HIST --> COL
  end

  subgraph FLEET["Fleet layer: utility data center or cloud"]
    direction TB
    RCV["Uplink receiver"] --> FDB[("Fleet store<br/>incidents, verdicts,<br/>health, drift")]
    FDB --> DRIFT["Drift monitor"]
    DRIFT --> CAL["Calibration pipeline<br/>fit, choose line, eval gate"]
    CAL --> REG[("Model registry<br/>bundles, hashes,<br/>approvals, eval runs")]
    APPR["Human approval<br/>model owner + site owner"] --> REG
    FDB --> DASH["Fleet dashboard"]
    FDB --> COP["Phase 5 copilot<br/>read-only, cross-site"]
    TPL[("Plant-type templates<br/>+ canonical asset model")] --> CAL
  end

  AGT ==>|"outbound only<br/>(firewall or data diode)"| RCV
  REG -.->|"signed bundle, controlled<br/>inbound transfer"| VER
```

Three planes, kept separate on purpose:

- **Alarm plane (edge only).** Collector → ingest → alert service → local routes. Nothing in it depends on the
  fleet layer, so a WAN cut or a fleet outage never delays or drops an alarm.
- **Telemetry plane (edge → fleet, one way).** Incidents, operator verdicts, health and drift statistics. Small,
  append-only, replayable from the edge log.
- **Model plane (fleet → edge, rare and controlled).** Signed bundles, installed only after a human approval and a
  signature check at the edge.

### 3.1 The site bundle

The bundle is the unit of deployment, approval and rollback. It generalises what the alert service already does:
today a plant's config pins a scorer artifact and a frozen-params file, each by its own sha256 (ADR 0011, item 9).
A bundle puts every site-specific file behind **one manifest hash** and adds provenance.

| File | Today | In the bundle |
|---|---|---|
| Scorer artifact | `pca_scorer.v1` JSON, sha256-pinned | Same; later an ONNX `model_artifact.v1` for neural layers |
| Alarm rule and line | frozen params (`evals/frozen/*.json`, per-site `evals/sites/*.json`) | Same schema |
| Tag map | none | `tag_map.v1`: site tag → canonical asset id, unit, expected range |
| Incident engine settings | alert service config | debounce, hysteresis, merge gap, maintenance windows |
| Provenance | run ids in the params file | data window, template and parent bundle, eval run id, approvers, signature |

A proposed manifest (`site_bundle.v1`, its own ADR and contract when built):

```json
{
  "contract": "site_bundle.v1",
  "bundle_id": "plant-0042/2027-02-14T09:00Z",
  "site_id": "plant-0042",
  "plant_template": "combined-cycle/v3",
  "parent_bundle": "plant-0042/2027-01-03T08:10Z",
  "files": {
    "scorer": {"path": "pca_scorer.json", "sha256": "…"},
    "params": {"path": "params.json", "sha256": "…"},
    "tag_map": {"path": "tag_map.json", "sha256": "…"},
    "engine": {"path": "engine.json", "sha256": "…"}
  },
  "fit_window": {"start": "2027-01-10T00:00Z", "end": "2027-02-07T00:00Z", "rows": 2419200},
  "eval": {"run_id": "plant-0042-gate-20270214T0812Z", "passed": true},
  "approvals": [{"role": "model_owner", "by": "…", "at": "…"}, {"role": "site_owner", "by": "…", "at": "…"}],
  "signature": {"alg": "ed25519", "key_id": "fleet-2027-01", "sig": "…"}
}
```

The alert service stamps the bundle id on every incident event, next to the artifact and params hashes it already
stamps. Changing a plant's bundle already retires its open incident with reason `model_changed`, so no incident
ever spans two bundles.

### 3.2 Plant-type templates

A template is a starting bundle for a kind of plant (gas turbine, combined cycle, coal boiler, water treatment):
which canonical asset ids to expect, which physics pairs apply (ADR 0013's command → response and redundant-sensor
pairs, written in canonical ids), default engine settings, and a prior for the alarm line. A new site starts from
its template and is fitted on its own normal data. Templates are versioned in the registry like bundles.

### 3.3 Edge box

One small industrial PC per site (or, at sites with a central historian, one VM that taps the historian; the cost
model shows that saves 37–64% at fleet scale). It runs:

- **Collector** (proposed): a read-only OPC UA subscription or historian query that emits 1 Hz rows. It holds a
  read-only account; it has no write client.
- **Rust ingest** (exists, batch today): validation, gap and duplicate checks, `sensor_frame.v1` rows. A streaming
  mode (`hai-replay` on the [roadmap](../ROADMAP.md)) is the step from files to a live feed.
- **Go alert service** (exists): scoring, incident engine, SQLite audit log, outbox routing, `alerts_api.v1`.
  One binary, no runtime, 17 MB.
- **Uplink agent** (proposed): tails the alert service's event log and its own health counters, batches them and
  sends them outbound. It keeps a cursor, so after an outage it resumes where it left off; the log is the buffer.
- **Bundle verifier** (proposed): checks the signature and every file hash before a bundle becomes active, keeps
  the last good bundle for rollback, and refuses a bundle for another site id.

### 3.4 Fleet layer

- **Model registry:** content-addressed bundle store plus a catalog (bundle, site, template, eval run, approvals,
  state: candidate, shadow, canary, live, retired). Append-only: a bundle is never edited, only superseded.
- **Calibration pipeline:** the ADR 0012 code turned into a service. Input: a site's learning-period data window
  (pulled once, under the site's data agreement, or fitted at the edge and only the bundle sent up; see §6),
  its template, and any confirmed verdicts. Output: a candidate bundle and an eval report.
- **Eval gate:** the Phase 3 harness run on the candidate. It blocks a bundle that breaks the false-alarm budget
  on the site's normal time, that sits on a knife edge (ADR 0009's ±1 grid-step guard), or that does worse than the
  live bundle on any confirmed incidents.
- **Drift monitor:** reads uplinked statistics and opens a *recalibration proposal* when a site leaves its
  envelope (§5).
- **Fleet dashboard:** sites by state, false alarms per site per day against budget, open incidents, drift flags,
  which bundle each site runs.
- **Phase 5 copilot:** reads incidents through `alerts_api.v1` with a `read` token, never `ack`. Across sites it
  can answer "has this pattern happened at other plants of this type?", which the canonical tag map makes possible.
  It stays model-agnostic, so it can run on an on-prem open model where the utility requires that.

## 4. Contracts and data flows

Contracts are the only way components talk (`contracts/README.md`). Existing ones are unchanged by this design.

| Contract | Status | Producer → consumer | Flows on |
|---|---|---|---|
| `sensor_frame.v1` | merged (ADR 0008) | ingest → alert service, model, evals | edge, in process / Parquet |
| `pca_scorer.v1` | merged (ADR 0011) | `model/` exporter → alert service | inside the bundle |
| `alert.v1` | merged (ADR 0011, 0018) | alert service → webhooks, SSE, uplink | edge → local routes, edge → fleet |
| `alerts_api.v1` | merged (OpenAPI 3.1; verdicts since 1.1, ADR 0018) | alert service → dashboard, copilot | edge API; fleet API is the same shape |
| frozen / site params | merged (`evals/frozen/`, `evals/sites/`) | evals → alert service | inside the bundle |
| `site_bundle.v1` | proposed | calibration pipeline → registry → edge verifier | model plane |
| `tag_map.v1` | proposed | onboarding tool → bundle; read by templates and copilot | inside the bundle |
| `fleet_uplink.v1` | proposed | uplink agent → uplink receiver | telemetry plane |

`fleet_uplink.v1` carries three record types, all small: incident events (the `alert.v1` events already in the
log, with evidence trimmed to the top tags), **health** (per minute: frames in, gaps, shed frames, NaN tags,
store lag, bundle id) and **drift** (per hour: score quantiles, seconds above `k = 1` of the site anchor, mean
shift of the top residual tags, tag-schema hash). No raw sensor rows.

### Flow: a second of data to an operator page

```mermaid
sequenceDiagram
  participant H as Historian / OPC UA
  participant I as Ingest
  participant A as Alert service
  participant R as Local routes
  participant U as Uplink agent
  participant F as Fleet
  H->>I: 1 Hz values (read-only)
  I->>A: sensor_frame.v1 row
  A->>A: score with the active bundle, step incident engine
  A->>A: commit event + outbox + checkpoint (one transaction)
  A->>R: page / ticket with Idempotency-Key
  A-->>U: event visible in log
  U-->>F: fleet_uplink.v1 batch (when the link is up)
```

### Flow: a new bundle reaches a site

```mermaid
sequenceDiagram
  participant D as Drift monitor or onboarding
  participant C as Calibration pipeline
  participant G as Eval gate
  participant P as Approvers
  participant RG as Registry
  participant V as Edge verifier
  participant A as Alert service
  D->>C: proposal (site, reason, data window)
  C->>G: candidate bundle
  G-->>C: eval report (pass / fail, run id)
  C->>RG: candidate + report
  P->>RG: approve for shadow, later canary, later live
  RG->>V: signed bundle (controlled transfer)
  V->>V: check signature, hashes, site id
  V->>A: activate, old incident retired as model_changed
```

## 5. Site onboarding and life after go-live

```mermaid
stateDiagram-v2
  [*] --> TagMapping
  TagMapping --> Learning: tag map reviewed
  Learning --> Calibrated: 2-4 weeks of normal data
  Calibrated --> Shadow: eval gate passed, approved
  Shadow --> Canary: within false-alarm budget, approved
  Canary --> Live: within budget, approved
  Live --> Shadow: recalibration proposal approved
  Canary --> Shadow: over budget, rollback
  Live --> Live: rollback to last good bundle
```

1. **Map tags.** Each site tag is mapped to a canonical asset id (process, equipment, measured quantity, unit),
   aligned with an ISA-95 style asset hierarchy. Tags that do not map are kept as site-only inputs to the site's
   own model, but cannot be used by templates or cross-site comparison. This is the step that turns "59 of 86 tags
   shared" from a model break into a mapping table.
2. **Learn normal (shadow, 2–4 weeks).** The edge box collects and scores with the template's bundle, logging
   incidents with routing off. The window must cover the plant's normal operating modes (load changes, start-ups
   where possible). Maintenance windows and known upsets are marked and excluded.
3. **Calibrate without attack labels.** Fit the site's scorer on its normal window, then set the line to a
   **false-alarm budget** (for example 1 a day on held-back normal time), the n = 0 points of ADR 0012: the site
   anchor (`k = 1`) and false-alarm feedback. When the site later has confirmed incidents, the labelled choice rule
   (ADR 0009 item 5) can take over; ADR 0012's learning curve says how many it needs.
4. **Shadow → canary → live, a human approving each step.** Canary routes alarms to one console or one shift and
   to the dashboard, but not the pager. Each promotion needs the measured false-alarm rate over the stage within
   budget and both approvers (model owner and site operations owner).

**After go-live:**

- **Watch drift.** Per site: false alarms per day against budget (from verdicts), fraction of seconds above the
  site anchor (1/day by construction on the fit window, so a rise means the plant moved), the top shifted tags,
  and any missing, new or renamed tag (tag-schema hash differs from the bundle's tag map).
- **Operator verdicts as labels.** An incident takes a verdict: `real`, `false_alarm`, `unsure`
  (`alerts_api.v1` 1.1, ADR 0018). Verdicts flow up with the incident and become the site's label history.
- **Recalibration proposals, never automatic.** The drift monitor opens a proposal with its evidence; the pipeline
  builds a candidate; the eval gate and a human decide. Normal windows used for refitting exclude every second
  near an incident not marked `false_alarm`, so an attack cannot be learned as normal by a refit.
- **One-step rollback.** The edge keeps the last good bundle. Rollback is a bundle change like any other: logged,
  stamped on events, and it retires the open incident as `model_changed`.

## 6. Where fitting happens

Two options, chosen per customer:

- **Fit at the fleet layer** (default where allowed): the learning-period window (a few weeks of 1 Hz values, about
  60 MB a day uncompressed for 86 tags, see §7) is transferred once under the site's data agreement. Simple, and
  the pipeline and eval gate run in one place.
- **Fit at the edge** (where raw data may not leave the site): the same pipeline runs on the edge box, and only
  the candidate bundle and its eval report go up for approval. PCA is cheap to fit on a CPU; a neural layer would
  need a bigger edge box or the first option.

Either way the bundle and its eval report are identical, so the registry and approvals do not care which was used.

## 7. Scaling numbers

**Measured (Phase 4, `serve/BENCHMARKS.md`):** one alert-service process on a 4 vCPU cloud VM, synthetic
plants built on the fixture-fitted PCA. To be re-run on the Mac before they are quoted in `business/`.

| Load | Sensor → alert visible | Memory |
|---|---|---|
| 100 plants at 1 Hz | p50 1.79 ms, p99 4.78 ms | |
| 1,000 plants at 1 Hz, 600 incidents open | p50 1.14 ms, p99 8.87 ms | 25.1 MB Go heap |
| 100 plants at 20× (2,000 frames/s) | p50 0.87 ms, p99 3.32 ms | |
| Scoring one frame (PCA + smoother) | 3.4 µs mean, about 295,000 frames/s per core | |

The budget is 2 s p99. So detection is nowhere near the bottleneck: one edge box per site has three orders of
magnitude of headroom, and a historian-tap deployment can serve on the order of 1,000 plants from one modest VM
(with sensor history for charts turned off, `history_s: 0`; ADR 0024).
What limits scale is people (onboarding, approvals, operator time on alerts) and the edge hardware, not compute.

**Arithmetic, not measured:**
- Raw data per site: 86 tags × 8 bytes × 86,400 s ≈ 59 MB/day uncompressed. For 3,000 sites, about 180 GB/day,
  which is why raw data stays at the edge.
- Uplink per site: a health record a minute and a drift record an hour, a few hundred bytes each, plus incidents:
  on the order of 1 MB/day. For 3,000 sites, a few GB/day, one small database.
- Fleet-layer load is set by calibrations, not by data: even one recalibration per site per quarter is about
  33 a day across 3,000 sites.

**Cost (estimates from the project's at-scale cost model, prices as of 2026-12-19; Phase 6 re-computes the one-plant
and 30-plant cases in `business/`):** about $179k a year for one plant, $1.53M a year for a mid-size fleet of 330 sites
(about $4.6k per site) and $8.2M a year for 3,060 sites (about $2.7k per site). People and edge PCs are 87–96% of
the cost and the LLM is under 1%. Operator time on alerts outweighs the whole system, which is why the design is
built around a false-alarm budget per site.

## 8. Failure modes

| Failure | Effect | Handling | Exists today? |
|---|---|---|---|
| WAN or fleet layer down | No uplink, no new bundles | Alarm plane is edge-only and unaffected; uplink resumes from its log cursor | Alarm plane yes; uplink proposed |
| Historian or collector down | No frames | A gap clears an open incident (`stream_gap`); health record and a local "no data" alert | `stream_gap` yes; no-data alert proposed |
| Tag dropped or renamed | NaN inputs, possible silent blind spot | `hold_on_nan` keeps state; tag-schema hash change raises drift flag and a degraded-mode alert | `hold_on_nan` yes; schema check proposed |
| Bad bundle (over-fit, wrong site) | False alarms or misses | Eval gate, knife-edge guard, canary stage, site id check, one-step rollback | Hash pins yes; rest proposed |
| Tampered or corrupted bundle | Wrong model served | Signature and per-file sha256 checked before activation; service refuses a hash mismatch | Hash refusal yes; signature proposed |
| Signing key compromised | Attacker can sign bundles | Keys in an HSM, two approvers, key rotation with `key_id`, edge trusts a pinned key list | Proposed |
| Attack during the learning period | Attack learned as normal | Template physics pairs and invariants run during shadow; review the learning window; refit only on verdict-cleared windows | Proposed (physics layer: ADR 0013) |
| Slow drift absorbs a stealthy attack | Misses | Recalibration is never automatic; drift layer (ADR 0013) tracks slow residual shifts; proposals show what changed | Proposed |
| Edge crash or power loss | Lost or duplicate alarms | Events, outbox and checkpoint commit in one transaction; deterministic incident ids; chaos-tested | Yes |
| Paging endpoint hangs | Delayed pages | Per-route workers, retry with backoff and idempotency key | Yes |
| Fleet-wide alarm storm (common update, weather) | Operator overload | Per-site grouping and debounce; fleet dashboard groups by cause; maintenance suppression | Per-site yes; fleet grouping proposed |
| Copilot or its model down | No explanation | Alerts still delivered; explanation is advisory with a safe fallback message | Yes (ADR 0019) |
| Clock skew between sites | Misordered fleet timeline | Engine runs on frame timestamps; collector stamps source time; NTP/PTP required at the edge | Frame-time engine yes |

## 9. Security and audit

- **Advisory only, enforced three ways.** By network (the edge box makes only outbound connections; the collector
  account is read-only), by code (no write client to the control system exists; the copilot's tool registry has no
  mutating tool and a test asserts it, per the agents standard) and by API scope (`read` tokens cannot acknowledge).
- **Zones and conduits.** The edge box sits at level 3 or in the site DMZ (IEC 62443 zones and conduits, Purdue
  model). Telemetry leaves through one outbound conduit: a firewall rule or, at sites that require it, a one-way
  data diode. With a diode nothing comes back in over the network, so bundles arrive through the site's controlled
  inbound path (an approved transfer host or removable media under its transient-asset procedure), and the verifier
  checks them the same way.
- **NERC CIP fit** (where the plant's systems are in scope; this is alignment, not a compliance claim): the
  electronic security perimeter and outbound-only design map to CIP-005; installing a bundle is a configuration
  change with a baseline and an approval record (CIP-010); signed bundles and software integrity checks support
  CIP-013 supply-chain controls; raw data staying on site and incident data handled as BES Cyber System
  Information support CIP-011. ([NERC Reliability Standards](https://www.nerc.com/pa/Stand/Pages/ReliabilityStandards.aspx))
- **Audit chain.** Every incident event carries the bundle id, scorer sha256, params sha256 and alarm line (the
  hashes and line already today). The bundle id resolves in the registry to its eval run id, fit data window,
  template, parent bundle and approvers. So for any page an auditor can answer: which model, fitted on which data,
  passing which evaluation, approved by whom, when.
- **Append-only everywhere.** The edge log is append-only (store triggers); the registry never edits a
  bundle; verdicts are new events, not edits.
- **Secrets.** API tokens stored only as sha256 (exists); signing keys in an HSM; no secrets in bundles or logs.

## 10. What exists today and what is proposed

| Piece | State | Where |
|---|---|---|
| `sensor_frame.v1`, Rust ingest (batch), validation, dataset version in every artifact | Exists | `ingest/`, `contracts/`, ADR 0008 |
| PCA, CNN detectors; frozen alarm rule and params hash | Exists | `model/`, `evals/frozen/`, ADR 0006, 0009 |
| Eval harness with eTaPR, bootstrap CIs, knife-edge guard | Exists | `evals/`, ADR 0009 |
| Go alert service: incident engine, SQLite audit log, outbox, `alerts_api.v1`, scoped tokens, operator verdicts | Exists | `serve/alerts/`, ADR 0011, 0018 |
| Per-site champion with hash pins, `model_changed` retire, model per plant in `/readyz` | Exists | ADR 0011 item 9 |
| Load results: 1,000 plants at p99 8.87 ms | Exists | `serve/BENCHMARKS.md` |
| Per-site recalibration study and per-site params files | Exists | `evals/sites/`, ADR 0012 |
| Layered detector (subsystem, physics, drift layers) | Exists, not served: it did not beat PCA | ADR 0013, 0015 |
| Streaming collector and ingest (`hai-replay`, OPC UA) | Proposed | [roadmap](../ROADMAP.md) |
| `site_bundle.v1`, bundle verifier, signing | Proposed | this design |
| `tag_map.v1`, canonical asset model, plant-type templates | Proposed | this design |
| Uplink agent and `fleet_uplink.v1` | Proposed | this design |
| Model registry, calibration pipeline as a service, eval gate | Proposed | this design (pipeline grows from ADR 0012) |
| Drift monitor, recalibration proposals | Proposed | this design |
| Fleet dashboard, cross-site copilot | Proposed | Dashboard and Phase 5 standards |

## 11. Build order

Each step is useful on its own and lands with its own ADR, contract and tests:

1. **`site_bundle.v1` and the edge loader.** Replace the per-file pins in the alert service config with one
   bundle manifest; stamp the bundle id on events. Small, and everything after builds on it.
2. **Calibration CLI.** Turn the ADR 0012 study into `calibrate --site --window` that writes a candidate bundle and
   an eval report. Run it on 23.05 to produce the first two real site bundles.
3. **Shadow mode.** Routing off per plant (operator verdicts already exist, ADR 0018).
4. **Uplink agent and fleet store**, then the **drift monitor**.
5. **Registry with approvals and signing.**
6. **Tag map and templates**, then the **fleet dashboard** and the **cross-site copilot**.

## 12. Open questions

- How short can the learning period be? ADR 0012's n = 0 points answer part of this on 23.05; a real plant's
  operating modes decide the rest.
- What is the right false-alarm budget per site: a fixed 1 a day, or set from the site's staffing and the cost
  model's operator-time figure?
- Should a template's physics pairs block go-live when they cannot be mapped at a site, or only warn?
- When the layered detector needs a neural layer, does the edge box need a bigger CPU, or does `serve/infer`
  (Rust, ONNX) fit the current hardware? The Phase 4 standard's 10 ms p99 per window budget is the test.
