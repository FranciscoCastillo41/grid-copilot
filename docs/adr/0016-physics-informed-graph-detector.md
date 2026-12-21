# 0016 · Physics-informed graph detector, pre-registered on 21.03, final exam on HAI 20.07

**Status:** Accepted (2026-12-21)

Written and committed before any result of the model it describes was computed. The git history of this file is
the proof: every commit that adds a `graph` result comes after it.

**Context:** PCA is the champion (held-out 21.03 eTaPR F1 0.743 at 0.36 false alarms/day). The 1D-CNN ranks seconds
well (AUROC 0.915) but raises about ten times PCA's false alarms (ADR 0006): every tag sees every other tag, so it
learns brittle shortcuts and normal process bumps surprise it. Two published ideas address exactly that:

- *Physics-informed features:* give the model the relationships engineers already know (command vs response, a
  mass balance) as inputs, so it does not have to discover them from normal data alone (Karniadakis et al.,
  "Physics-informed machine learning", [Nat. Rev. Phys. 2021](https://doi.org/10.1038/s42254-021-00314-5)).
- *Graph networks shaped like the plant:* a sensor may only exchange information with sensors it is physically
  connected to. GDN learns such a graph from data and localises the sensor that deviates (Deng & Hooi,
  [AAAI '21](https://arxiv.org/abs/2106.06947)); here the graph is given, not learned, because the HAI authors
  publish the boiler's piping graph (`graph/boiler/phy_boiler.json` in
  [icsdataset/hai](https://github.com/icsdataset/hai/tree/master/graph), CC BY-SA 4.0: 41 devices, 67 links).
- Kim et al. ([AAAI '22](https://arxiv.org/abs/2109.05257)) warn that many deep-model gains vanish without point
  adjustment. This project scores with eTaPR and false alarms/day, so a graph model has to win on those or lose.

Test data: HAI 21.03 held-out has been read twice (ADR 0013, ADR 0015); 23.05 is spent (ADR 0009); the 22.04 exam
for the layered detector (ADR 0013 item 6) is being run while this ADR is written, and its results will be known
before this model is frozen. So 22.04 cannot be a clean test for this model either. **HAI 20.07** (the
bug-fixed HAI 1.0, released for HAICon 2020) has never been read by this project: plain gzip CSVs in git (no LFS,
fetchable anywhere), `;`-delimited (the ingest already handles it, ADR 0002), 59 tags, two train and two test
files, and per-process labels (`attack_P1..P3`). Only its header line was read, to check tag names.

**Decision:**

1. **Model `graph` (`model/src/grid_model/models/graph.py`), a causal one-second-ahead forecaster on a fixed graph.**
   - *Observed nodes:* every varying tag, plus one **physics node** per relation: the residual (target minus
     prediction) of a lagged linear model fitted on fit data, reusing `physics.LagModels` (ADR 0013). Relations: the
     12 pairs of ADR 0013 with its lags {0, 1, 2, 3, 5, 10, 20, 30} s (valve position ← demand, converted flow ← raw
     flow, flow ← valve), except that each flow is paired with the valve the published graph puts on its line:
     `FT01 ← PCV01Z`, `FT02 ← FCV01Z`, `FT03 ← FCV03Z` (ADR 0013 paired them by number; the graph shows FT01 after
     PCV01 and FT02 after FCV01; `model/configs/physics.yaml` is not changed). Plus one **mass balance** of the
     return water tank TK03 (inlet flow FT01, outlet flow FT03, level LIT01, per the published graph): `P1_LIT01 ← P1_LIT01, P1_FT01, P1_FT03` at lags
     {1, 2, 3, 5, 10, 20, 30} s (no lag 0, so the level is predicted from its past and the flows, a discrete
     "level change = in − out"). Relations with a missing or constant tag are skipped and recorded.
   - *Hidden nodes* (learned state, no input): one per device of the published boiler graph, and one hub per
     process (P1 boiler, P2 turbine, P3 water treatment, P4 HIL, plus `other` for tags without a `Pn_` prefix).
   - *Edges (undirected, plus self-loops):* tag ↔ its device (a declared map, e.g. `FCV01: [P1_FCV01D, P1_FCV01Z]`);
     device ↔ device for each published link; physics node ↔ each tag of its relation; tag and physics node ↔ its
     process hub;
     P1, P2, P3 and `other` hubs ↔ the P4 hub (HAI's HIL model is what couples the processes). P2, P3 and P4 have no
     published graph, so their tags meet only through their hub. The device map and links live in the config.
   - *Network:* each observed node's last 60 s (its own series only) go through a shared MLP (60 → 32 → 32, ReLU),
     plus a learned 32-d node embedding; hidden nodes start from their embedding alone. Three rounds of single-head
     dot-product attention restricted to the edges (masked softmax), each `h ← LayerNorm(h + ReLU(W·attn(h)))`.
     A linear head gives each tag's change from its last value (as the CNN: persistence prior).
     About 20k parameters. Only linear, matmul, softmax, LayerNorm and masking ops, all of which export to ONNX.
   - *Training (as ADR 0006's CNN):* MSE over the tags' forecasts, Adam lr 1e-3, batch 256, every 10th window, at most
     20 epochs, early stopping on train-tail loss (patience 3), seed 7, 4 threads, deterministic algorithms.
   - *Score:* the worst observed node's evidence in units of its spread on the train tail: a tag's forecast error
     (as the CNN), and a physics node's own residual, which should be 0. A physics node is an input to the graph
     but is not forecast: a one-second forecast would copy a sustained break after its first second.
     *Localisation:* the same per-node ratio, max within each process (physics nodes belong to P1); the process
     with the largest smoothed value is "where" the alarm is.
   All hyperparameters above are fixed here, not tuned.
2. **Same piles and rule as ADR 0009 / 0013.** Fit on 21.03 train1–3 (train tail = last 15%, purge 60 s), anchor at
   the stable 1 false alarm/day line on the train tail, one multiplier `k` chosen on validation (test2 + test4) by
   the ADR 0009 rule (max guarded eTaPR F1, ≤ 1 false alarm/day on all attack-free validation time, ties to fewer
   false alarms then larger `k`), on the ADR 0013 grid (64 log-spaced `k` in [0.25, 8.0]).
3. **Champion comparison on held-out 21.03, third look.** PCA copied verbatim from `evals/frozen/hai-21.03.json`.
   ADR 0007 rule, paired bootstrap of the F1 and false-alarm differences (graph − PCA), 2000 resamples. A win is
   claimed in prose only when a paired CI excludes zero. The report labels the pile "held-out (third look)": it can
   rank, not confirm. Frozen record: `evals/frozen/hai-21.03-graph.json` (the `frozen.json` schema).
4. **Localisation is reported, never selected on:** for each caught event, whether the top process at its first
   alarm second is one of the event's labelled processes, beside the hit rate of always naming the most-attacked
   process (the chance line).
5. **Final exam on HAI 20.07, once** (`just graph-exam`): fetch 20.07 (plain git), ingest, retrain `pca` and `graph`
   on 20.07 train1–2 with the 21.03 hyperparameters and seed, recompute anchors on the 20.07 train tail, apply the
   frozen `k`s, write a lock, read the labels of test1–2 once (ADR 0009 item 7 guards: params hash, same
   hyperparameters, clean tree, lock in `evals/results/`). Tags absent in 20.07 (e.g. `P1_PP01AD`) drop out of the
   graph and the relations by the same skip rule; no setting changes. It runs only after Francisco says go, since it
   spends the last clean HAI release. The headline is the frozen champion with `graph` beside PCA, whatever the result.
6. **22.04 is not used** to develop or choose anything here. A later 22.04 run of the frozen model may be reported
   only as "post-exam: 22.04 results were seen for another model", never as a clean test.

**Amendments** (each listed so the record stays honest):
- *Before any result* (commit `ec51267`, 4 minutes after this ADR was first committed, before the first training
  run started): flows paired with the valve on their line per the published graph rather than by number; physics
  nodes scored on their own residual instead of being forecast (a synthetic unit test showed a one-second forecast
  copies a stuck valve after its first second); loss over the tags; parameter count about 20k.
- *Reach of the graph, stated before any result* (code review, no change to the model): every P1 tag is joined to
  the P1 hub, so any two boiler tags are two hops apart; inside P1 the published piping adds detail, but it is not
  the only route. With 3 rounds, a P2, P3 or `other` tag (4 hops: tag → hub → P4 hub → hub → tag) never reaches a
  P1 tag's forecast; only the P4 tags (3 hops) reach the other processes. So the processes are close to
  independent forecasters that share the P4 coupling, not one coupled plant.

- *Run:* `hai-21.03-graph-20261221T163735Z`, git `8fe2730` (clean), parameters sha256 `5188da1d…`, frozen
  2026-12-21 16:55:49 UTC. 115 nodes (69 observed: 57 tags and 12 physics checks; `P1_PCV02Z ← P1_PCV02D` skipped,
  its demand is constant), 167 edges, 19,585 parameters, 20 epochs (about 1 min each on a 4-core cloud CPU).
  No development pass: the run was the first real-data result, with every choice made by the rule above.
- *22.04 contact:* while this run was training, the coordinator relayed the layered 22.04 exam result (PCA F1
  0.499, gated vote 0.381; the physics-pair checks alarmed almost nonstop on 22.04 test files). Nothing in this
  model, its configs or its choice was changed after that message, and 22.04 remains unused here (item 6). The same
  risk applies to this model's physics nodes on any new plant; the 20.07 exam would show it.

**Result** (held-out 21.03, third look; `evals/results/hai-21.03-graph.md`): the graph detector does **not** beat
PCA. Chosen line 2.66 × anchor. eTaPR F1 0.216 [0.065, 0.372] vs PCA 0.743 [0.651, 0.818]; paired difference
−0.526 [−0.668, −0.381]. 14/25 events caught vs 21/25, 1.08 vs 0.36 false alarms/day (paired difference +0.72
[−0.52, +2.47], no clear difference). It ranks seconds as well as PCA (AUROC 0.949 vs 0.951) and is precise when it
alarms (point precision 0.87), but its normal-time score has heavy tails (the max over 69 nodes), so the
false-alarm budget puts its line high and recall falls (eTaPR recall 0.14 vs 0.65). Validation told the same story
(F1 0.228 vs 0.547). Localisation: every caught event pointed at a labelled process (10/10 validation, 14/14
held-out), against 9/10 and 12/14 for always naming P1, the most-attacked process: right, but little better than
the chance line on these piles. **PCA stays champion.** The 20.07 exam plan is committed
(`evals/configs/hai-20.07-graph-exam.yaml`, pinned to the hash above) and has not been run.

**Alternatives considered:**
- *Physics loss (penalise forecasts that break the balance):* needs the balance's true coefficients; HAI publishes
  none, and fitted ones are already the physics nodes. Adds a loss weight to tune on 25 events.
- *Grey-box (physics model + learned correction):* the most trusted design in plants, but needs a first-principles
  boiler model HAI does not publish.
- *Learn the graph (GDN):* more freedom, the opposite of the goal (no non-physical links), and the published graph
  exists.
- *Dense graph within each process:* simpler, but P1 is the one process with a real map; hubs keep P2–P4 honest
  about what we do not know.
- *Final exam on 22.04 after the layered exam:* its results are known before this model is frozen; 20.07 is clean.

**Consequences:** One new detector kind, evaluation-only: Phase 4 serves only a PCA champion and refuses any other
(`ErrUnsupportedRule`). ONNX export and its parity test are added if and when `graph` becomes champion, together with
the `onnx`/`onnxruntime` dev dependencies they need (asked for then); nothing unused ships now. 20.07 is an earlier
testbed configuration (HAI 1.0, fewer tags), so an exam there measures transfer to an older plant, not the same
plant; that is stated in its report. The boiler device map is written by hand from tag names and device ids.

**Verification:** unit tests on synthetic data: the graph mask has exactly the declared edges (no turbine tag
reaches a boiler tag except through hubs); causality (scores at t do not change when the future changes);
a broken physical relation raises the score of its physics node; a one-process fault is localised to that process;
same-seed determinism. The evals pipeline test asserts held-out labels are read only after the frozen file exists,
and that the PCA reference equals the committed champion.
