# Status

Current phase: 1 (data pipeline), first PR in review.
Dataset: HAI 21.03 (ADR 0002). Ingest works end to end on all 8 files (4.35 s for all of 21.03 on 4 cores); 45 tests pass.

Open items (Phase 1 DoD), see the roadmap in `ingest/README.md`:
- Forward-fill policy, out-of-range checks (needs contract ranges)
- Throughput: ~373k rows/s on 4 cores, ~450k/core parse; target ≥1M rows/s/core (`ingest/BENCHMARKS.md`)
- `hai-replay`
- `sensor_frame.v1` contract + Python consumer test: in review (ADR 0008)
- ADRs 0002–0005 are Proposed: accept or amend (0008 accepted)

| Phase | Gate | Date |
|---|---|---|
| 1 Data pipeline | in progress | |
| 2 Mini model | not started | |
| 3 Evals | not started | |
| 4 Serving | not started | |
| Dashboard | not started | |
| 5 Agents | not started | |
| 6 Business case | not started | |
