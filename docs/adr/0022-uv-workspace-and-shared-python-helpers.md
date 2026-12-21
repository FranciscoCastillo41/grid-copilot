# 0022 · One uv workspace for the Python packages, and what they do not share

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** `contracts/python`, `model`, `evals`, `copilot` and `business` were five separate uv projects, each with
its own `uv.lock` and `.venv`. Francisco asked whether sharing more would cut code and improve performance. Measured
on 2026-12-21 at `36f9373`:
- **Code is barely duplicated.** pylint's `duplicate-code` over 8,495 source lines found no block of 4 or more lines
  copied between two packages. `evals` already imports `model`, `copilot` and `sensor_frame`. What is copied sits
  inside `evals` (run setup, report header, a confidence-interval formatter), inside `model` (the early-stopping
  training loop of the CNN and the graph detector), or is a one-line hash or git helper.
- **Lockfiles are duplicated.** Five files, 4,517 lines, 217 package entries for 83 distinct packages. One package
  had already drifted (`types-pyyaml`, a dev-only stub).

**Decision:**
1. A root `pyproject.toml` declares a uv workspace with the five packages as members: one `uv.lock`, one `.venv` and
   one `.python-version` (3.12, as before; `business` had none).
   `just setup` runs `uv sync --all-packages`. Commands inside a package (`cd evals && uv run ...`) do not change.
2. The merged lock was seeded from `evals/uv.lock`, so every runtime package keeps its exact version.
3. Ruff's line length, target and rule set live in the root file; members `extend` it and keep only their exceptions.
   `business` therefore gains the NPY and PD rules, which it already passes.
4. pyright and pytest settings stay in each package: strictness differs on purpose (`business` has no exceptions).
5. Helpers copied inside `evals` and `model` are merged where the result stays identical: one training loop
   (`models/training.py`), one eval `Run`, one git state, one file hash, one interval formatter.
6. No `common/` package. Nothing is shared by enough packages to fill one, and `copilot` and `business` must not
   start to depend on `model` (torch) for a one-line hash.

**Alternatives considered:**
- *Keep five lockfiles:* each upgrade is done up to five times, and `model` and `evals` can train and score with
  different library versions without anyone noticing.
- *A shared `grid_common` package:* see item 6; it adds coupling between phases that talk through contracts.
- *Merge all packages into one:* ends the per-phase dependency boundary and pulls torch into the copilot.

**Consequences:** upgrades are one `uv lock`. Members can no longer hold conflicting versions, and two branches that
both change Python dependencies now conflict in one file. The shared `.venv` can import packages a member never
declared: `deptry` (ADR 0017) still catches that in `src/`, but an undeclared import in `tests/` now passes. Set up with
`just setup`; a bare `uv sync` inside a member removes the other members' packages from the shared `.venv`. Nothing runs faster: detectors, evals and the copilot execute the
same code. Old `*/.venv` folders are unused and can be deleted.

**Verification:** every one of the 217 old lock entries has the same version in the new lock except `types-pyyaml`
in `copilot` (6.0.12.20261220 to 6.0.12.20261217, dev only). The files in `evals/frozen/` are untouched, and
`evals validate configs/hai-21.03.yaml` gives the same report before and after (compared in the PR).
