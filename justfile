# One entry point for humans, agents and CI. Recipes skip components that don't exist yet.
set shell := ["bash", "-euo", "pipefail", "-c"]

# List the recipes.
default:
    @just --list

# Install every component's dependencies (skips components that do not exist yet).
setup:
    [ -d ingest ] && (cd ingest && cargo fetch) || true
    [ -d serve/infer ] && (cd serve/infer && cargo fetch) || true
    uv sync --all-packages
    [ -d serve/alerts ] && (cd serve/alerts && go mod download) || true
    [ -d dashboard ] && (cd dashboard && pnpm install --frozen-lockfile) || true

# Generated dashboard code (never edited by hand): design tokens to CSS and TS, the API contract to types.
gen:
    python3 -I scripts/gen_tokens.py
    cd dashboard && pnpm run gen:api && pnpm run gen:explanation

# Format every component in place.
fmt:
    for d in ingest serve/infer; do [ -d $d ] && (cd $d && cargo fmt) || true; done
    for d in contracts/python model evals copilot business; do [ -d $d ] && (cd $d && uv run ruff format .) || true; done
    [ -d serve/alerts ] && (cd serve/alerts && gofmt -w .) || true
    [ -d dashboard ] && (cd dashboard && pnpm exec biome format --write .) || true

# The gate: format, lint, types, tests and hygiene for every component that exists. CI runs exactly this.
check: check-contracts check-ingest check-model check-evals check-infer check-alerts check-copilot check-business check-frontend check-dashboard check-hygiene

# ADR 0017: no dead code, unused dependencies or orphaned scripts. Vulture reads every Python package together
# (evals imports model), with reviewed false positives in scripts/vulture_allowlist.py. Tools are pinned and
# run by uv/cargo without entering any lockfile.
check-hygiene:
    uvx vulture@2.16 $(for d in contracts/python model evals copilot business; do [ -d $d ] && echo $d/src $d/tests; done) ingest/bench scripts --min-confidence 60 --ignore-names model_config --ignore-decorators "@app.command,@pytest.fixture"
    for p in contracts/python:sensor_frame model:grid_model evals:grid_evals copilot:grid_copilot business:grid_business; do d=${p%%:*}; [ -d $d ] || continue; (cd $d && uv run --locked -q --with deptry==0.25.1 deptry . --known-first-party ${p##*:}); done
    command -v cargo-machete >/dev/null || { echo "missing cargo-machete: cargo install cargo-machete@0.9.1 --locked"; exit 1; }
    for d in ingest serve/infer; do [ -d $d ] && (cd $d && cargo machete --with-metadata) || [ ! -d $d ]; done
    python3 -I scripts/check_orphans.py

_rust dir:
    [ -d {{dir}} ] || { echo "skip {{dir}}"; exit 0; }; cd {{dir}} && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo nextest run && cargo deny check

_py dir:
    [ -d {{dir}} ] || { echo "skip {{dir}}"; exit 0; }; cd {{dir}} && uv run ruff format --check . && uv run ruff check . && uv run pyright && uv run pytest -q

check-contracts: (_py "contracts/python")
    [ -d contracts/proto ] && (cd contracts && buf lint) || echo "skip proto"

check-ingest: (_rust "ingest")
check-infer: (_rust "serve/infer")
check-model: (_py "model")
check-evals: (_py "evals")
check-copilot: (_py "copilot")
check-business: (_py "business")

check-alerts:
    # govulncheck reads the built binary: its source mode cannot type-check the go1.27 standard library yet.
    [ -d serve/alerts ] || { echo "skip serve/alerts"; exit 0; }; cd serve/alerts && test -z "$(gofmt -l .)" && go vet ./... && golangci-lint run && go test -race ./... && go build -o "${TMPDIR:-/tmp}/alerts-vulncheck" ./cmd/alerts && govulncheck -mode=binary "${TMPDIR:-/tmp}/alerts-vulncheck"

# ADR 0020: design tokens (contrast, reserved alarm hues, DESIGN.md in sync) and, once dashboard/ exists, its
# dependency allowlist and source rules (tokens only, layers, no type escapes). Standard library only.
check-frontend:
    python3 -I scripts/test_check_frontend.py
    python3 -I scripts/check_frontend.py

# Generated code up to date, lint, types, tests, unused code (knip), bundle budget, then the built console against
# mocked data: visual snapshots (Linux only, so a Mac runs this in the Playwright container), axe, and budgets.
check-dashboard:
    python3 -I scripts/gen_tokens.py --check
    cd dashboard && pnpm run gen:api --check && pnpm run gen:explanation --check
    cd dashboard && pnpm run lint && pnpm exec tsc --noEmit && pnpm exec vitest run && pnpm exec knip
    cd dashboard && pnpm run build && pnpm exec size-limit
    cd dashboard && pnpm run build:mock && pnpm run build:replay && pnpm exec playwright test --trace off

# Benchmarks for every hot-path component; compare with ingest/BENCHMARKS.md and serve/BENCHMARKS.md.
bench: bench-ingest bench-infer bench-alerts
bench-ingest:
    [ -d ingest ] && (cd ingest && cargo bench) || echo "skip"
bench-infer:
    [ -d serve/infer ] && (cd serve/infer && cargo bench) || echo "skip"
bench-alerts:
    [ -d serve/alerts ] && (cd serve/alerts && go test -run '^$' -bench . -benchmem -count=10 ./...) || echo "skip"

# Phase 1: download a HAI release into data/raw/hai (gitignored).
fetch-hai version="21.03":
    scripts/fetch-hai.sh {{version}}

# Phase 1: raw HAI CSVs -> data/processed/hai/<version>/ (Parquet + manifests + validation.md).
ingest version="21.03":
    cd ingest && cargo run --release -q -p hai-cli -- ingest --input ../data/raw/hai/hai-{{version}} --out ../data/processed/hai --dataset-version {{version}}

# Phase 1: Rust vs polars vs pandas on one raw file (prints a markdown table).
bench-compare file="data/raw/hai/hai-21.03/train3.csv.gz" runs="5":
    cd ingest && cargo build --release -q
    uv run ingest/bench/compare.py {{file}} --runs {{runs}}

# Phase 3 suites. smoke (CI): the evals tests on synthetic data, incl. the full validate + exam flow.
# The standard suite on real data is `just eval-validate`.
eval suite="smoke":
    [ "{{suite}}" = smoke ] || { echo "unknown suite {{suite}}: use smoke, or just eval-validate"; exit 1; }
    [ -d evals ] && (cd evals && uv run pytest -q) || echo "skip evals"

# Phase 5 (ADR 0019): the copilot on the 60-incident golden set with a real model (needs its key or endpoint).
# Writes artifacts/evals/copilot-<config>-<time>/ (report, runs.jsonl, a sheet to label 20 cases); exits 1 if the
# gate fails. Extra flag: --judge evals/configs/copilot-judge-anthropic.yaml.
eval-copilot config="copilot/configs/anthropic.yaml" *flags="":
    cd evals && uv run evals copilot {{config}} {{flags}}

# Re-judge a copilot run's stored explanations for the cases you labelled (its filled labels-template.csv).
eval-copilot-calibrate run labels judge="evals/configs/copilot-judge-anthropic.yaml":
    cd evals && uv run evals copilot-calibrate {{run}} {{judge}} {{labels}}

# ADR 0023: attack the copilot. With no flags, the guardrails against a scripted model that obeys every planted
# instruction (no network). Flags: --config copilot/configs/<x>.yaml (real models), --corpus evals/golden/<file>.
eval-copilot-redteam *flags="":
    cd evals && uv run evals copilot-redteam {{flags}}

# Phase 3 (ADR 0009): calibrate on 21.03 validation, freeze, score held-out once, pick the champion.
eval-validate:
    cd evals && uv run evals validate configs/hai-21.03.yaml

# Phase 3 drift study: retrain the CNN with 5 seeds, score on validation only.
eval-seeds:
    cd evals && uv run evals seeds configs/hai-21.03.yaml evals/frozen/hai-21.03.json

# Phase 3 final exam (ADR 0009 item 7), run ONCE on the Mac: fetch + ingest HAI 23.05, retrain, apply the
# committed frozen parameters, read exam labels once. Refuses to run on a dirty tree or a second time.
final-exam:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the exam records the git SHA"; exit 1; }
    scripts/fetch-hai.sh 23.05
    cd ingest && cargo run --release -q -p hai-cli -- ingest --input ../data/raw/hai/hai-23.05 --out ../data/processed/hai --dataset-version 23.05
    cd evals && uv run evals exam configs/hai-23.05-exam.yaml

# ADR 0012 follow-up, NOT the exam: per-site recalibration on HAI 23.05 (two whole-file folds, learning curve over
# labelled attacks, shift diagnosis). Needs 23.05 ingested (as `just final-exam` left it). Writes
# evals/results/hai-23.05-recal.{json,md}, evals/sites/*.json and the scorecard's recal block; commit them together.
eval-recal:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    test -d data/processed/hai/23.05/test1 || { echo "HAI 23.05 is not ingested: run the fetch + ingest steps of 'just final-exam'"; exit 1; }
    cd evals && uv run evals recalibrate configs/hai-23.05-recal.yaml

# Phase 6 (ADR 0021): regenerate the business case from the eval reports, inputs and templates. `check-business`
# fails when the committed documents no longer match.
business:
    cd business && uv run business

# Dashboard with mocked data, no alert service needed: http://localhost:5173
dashboard-mock:
    cd dashboard && pnpm run dev:mock

# Dashboard against a running alert service (`just alerts` in another terminal): http://localhost:5173
dashboard:
    cd dashboard && pnpm run dev

# The public replay (ADR 0023): recorded attacks in the console, no server: http://localhost:4173/grid-copilot/
replay:
    cd dashboard && pnpm run build:replay && pnpm exec vite preview --mode replay --outDir dist-replay/grid-copilot

# Record the replay again from the real detector and alert service. Needs `just fetch-hai`, `just ingest` and
# `just checks-parity` first; writes dashboard/replay/recording.json.
record-replay:
    cd serve/alerts && go build -o ../../bin/alerts ./cmd/alerts
    uv run --locked --all-packages python scripts/record_replay.py

# Dashboard end-to-end: the built console against the real alert service replaying the committed fixtures, on a
# fresh store. Alarm arrives by itself, is acknowledged from the keyboard, and is on screen within a second.
e2e:
    cd serve/alerts && go build -o ../../bin/alerts ./cmd/alerts
    mkdir -p data/alerts
    rm -f data/alerts/e2e.db data/alerts/e2e.db-shm data/alerts/e2e.db-wal
    cd dashboard && pnpm run build && pnpm exec playwright test -c playwright.e2e.config.ts --trace off

# Phase 4: run the alert service (default: committed fixtures, HAI test1 + one synthetic plant) on :8080.
alerts config="serve/alerts/configs/fixture.json":
    cd serve/alerts && go build -o ../../bin/alerts ./cmd/alerts
    mkdir -p data/alerts
    bin/alerts serve -config {{config}}

# Phase 4: export the real HAI PCA champion (fit_pipeline, train splits only) for the alert service, then check
# Go against Python on one split's every second and alarm run. Needs `just fetch-hai` + `just ingest` first.
# Paths are from the repo root. Writes artifacts/serving/ (gitignored); results go in serve/PARITY.md. Serve it
# with `just alerts artifacts/serving/hai-<version>-alerts.json`.
alerts-parity version="21.03" split="test2" config="model/configs/pca.yaml" frozen="evals/frozen/hai-21.03.json":
    cd model && uv run grid-model export-pca ../{{config}} --out ../artifacts/serving/hai-{{version}}-pca.json --frozen ../{{frozen}} --reference {{split}} --alerts-config ../artifacts/serving/hai-{{version}}-alerts.json
    cd serve/alerts && go build -o ../../bin/alerts ./cmd/alerts
    bin/alerts parity -config artifacts/serving/hai-{{version}}-alerts.json -plant hai-{{split}} -reference artifacts/serving/hai-{{version}}-pca.{{split}}_reference.csv

# The same for the control checks (ADR 0030): export one release's checks and compare a test file with Python.
# Needs `just fetch-hai <version>` and `just ingest <version>`.
checks-parity version="21.03" split="test5":
    mkdir -p artifacts/serving
    cd evals && uv run evals checks-export configs/hai-checks.yaml {{version}} ../artifacts/serving/hai-{{version}}-checks.json --reference {{split}} --alerts-config ../artifacts/serving/hai-{{version}}-checks-alerts.json
    cd serve/alerts && go build -o ../../bin/alerts ./cmd/alerts
    bin/alerts parity -config artifacts/serving/hai-{{version}}-checks-alerts.json -plant hai-{{split}} -reference artifacts/serving/hai-{{version}}-checks.{{split}}_reference.csv

# Phase 4: make a random local API token for `docker compose up`. Its sha256 goes into the untracked .env (other
# lines kept); the token itself is printed once and stored nowhere. Run again to rotate it.
alerts-token:
    @token=$(openssl rand -hex 32); hash=$(printf %s "$token" | shasum -a 256 | cut -d' ' -f1); \
      touch .env; grep -v '^ALERTS_TOKEN_SHA256=' .env > .env.tmp || true; \
      echo "ALERTS_TOKEN_SHA256=$hash" >> .env.tmp; mv .env.tmp .env; chmod 600 .env; \
      echo "Bearer token for http://127.0.0.1:8080 (shown once): $token"

# Phase 4: sensor-to-visible latency under load (results go in serve/BENCHMARKS.md).
load-alerts plants="100" speed="1" seconds="30":
    cd serve/alerts && ALERTS_LOAD_PLANTS={{plants}} ALERTS_LOAD_SPEED={{speed}} ALERTS_LOAD_SECONDS={{seconds}} go test -run TestLoad -v -count=1 ./internal/app

# ADR 0013: choose the layered vote on 21.03 validation, freeze, read held-out once, compare with the PCA champion.
# ADR 0015's evidence-gated vote (frozen v2) was made with config=configs/hai-21.03-layered-v2.yaml.
eval-layered config="configs/hai-21.03-layered.yaml":
    cd evals && uv run evals layered {{config}}

# ADR 0013 item 6: the layered final exam on HAI 22.04, run ONCE on the Mac. Fetches 22.04 from the Kaggle mirror
# (checked against upstream's LFS SHA-256), ingests it, retrains every layer, applies the committed frozen
# parameters and reads the 22.04 labels once. Refuses a dirty tree or a second run.
layered-exam:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the exam records the git SHA"; exit 1; }
    scripts/fetch-hai-kaggle.sh
    cd ingest && cargo run --release -q -p hai-cli -- ingest --input ../data/raw/hai-kaggle/hai-22.04 --out ../data/processed/hai --dataset-version 22.04
    cd evals && uv run evals exam configs/hai-22.04-layered-exam.yaml

# ADR 0013 item 7: the frozen layered detector on HAI 23.05. POST-EXAM, not a clean test (23.05 labels were read
# before this design). Needs 23.05 already ingested, as `just final-exam` left it. Runs once.
layered-post-exam:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    test -d data/processed/hai/23.05/test1 || { echo "ingest HAI 23.05 first (see just final-exam)"; exit 1; }
    cd evals && uv run evals exam configs/hai-23.05-layered-post-exam.yaml

# ADR 0016: choose the graph detector's line on 21.03 validation, freeze, read held-out once (third look) vs PCA.
eval-graph:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals graph configs/hai-21.03-graph.yaml

# ADR 0025: four LSTM autoencoder versions; choose on 21.03 validation, freeze, read held-out once (fourth look) vs PCA.
eval-lstm:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals challenger configs/hai-21.03-lstm.yaml

# ADR 0025 item 6: retrain the declared LSTM autoencoder with 3 seeds, scored on validation only.
eval-lstm-seeds:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals challenger-seeds configs/hai-21.03-lstm.yaml evals/frozen/hai-21.03-lstm.json

# ADR 0029: choose the control checks' alarm line on HAI 21.03 and 22.04 and freeze it. Needs both ingested.
eval-checks:
    cd evals && uv run evals checks-develop configs/hai-checks.yaml

# ADR 0029, run ONCE: the frozen control checks on HAI 23.05. `--rehearse` runs the same path on 22.04.
checks-exam *flags="":
    cd evals && uv run evals checks-exam configs/hai-checks.yaml {{flags}}

# ADR 0029: how often the exam's alarms named a tampered loop, once evals/golden/hai-attack-loops.yaml lists 23.05.
checks-naming:
    cd evals && uv run evals checks-naming configs/hai-checks.yaml

# ADR 0028: control-loop challenger on 21.03, chosen on validation, compared once with PCA (held-out, fifth look).
eval-loop:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals challenger configs/hai-21.03-loop.yaml

# ADR 0026: download the real wind turbine data (CARE to Compare v6, 5.5 GB) into data/raw/care (gitignored).
fetch-care:
    scripts/fetch-care.sh

# ADR 0026: real wind turbines, run ONCE. Chooses the alarm line on farm A, freezes it, then reads farms B and C.
# Needs `just fetch-care`. Refuses a dirty tree or a second run.
eval-care:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals care configs/care-v6.yaml

# ADR 0027: did drift cause the healthy-turbine alarms? Exploratory, on the farms `just eval-care` spent (~2 min).
eval-care-drift:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals care-drift configs/care-v6.yaml

# ADR 0027: download Hill of Towie v2, 2016 to 2022 (10 GB, CC BY 4.0), and copy the needed columns to parquet.
fetch-hot:
    scripts/fetch-hot.sh
    cd evals && uv run evals hot-ingest configs/hot-v2.yaml

# ADR 0027: choose the alarm lines on seven turbines in 2017. Refuses once evals/frozen/hot-v2.json exists.
eval-hot-develop:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals hot-develop configs/hot-v2.yaml

# ADR 0027: the exam's whole path on the seven development turbines, to find crashes before the one real run.
eval-hot-rehearsal:
    cd evals && uv run evals hot-exam configs/hot-v2.yaml --rehearse

# ADR 0027: score the other fourteen turbines, run ONCE. Refuses a dirty tree or a second run.
eval-hot:
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the run records the git SHA"; exit 1; }
    cd evals && uv run evals hot-exam configs/hot-v2.yaml

# ADR 0016 item 5: the graph detector's final exam on HAI 20.07 (never read by this project), run ONCE and only
# after Francisco says go. Fetches 20.07 (plain git), ingests it, retrains pca and graph, applies the committed
# frozen parameters, reads exam labels once. Refuses to run on a dirty tree or a second time.
graph-exam:
    test -f evals/configs/hai-20.07-graph-exam.yaml || { echo "no exam plan: run just eval-graph and commit its frozen file first"; exit 1; }
    test -z "$(git status --porcelain --untracked-files=no)" || { echo "commit or stash first: the exam records the git SHA"; exit 1; }
    scripts/fetch-hai.sh 20.07
    cd ingest && cargo run --release -q -p hai-cli -- ingest --input ../data/raw/hai/hai-20.07 --out ../data/processed/hai --dataset-version 20.07
    cd evals && uv run evals exam configs/hai-20.07-graph-exam.yaml
