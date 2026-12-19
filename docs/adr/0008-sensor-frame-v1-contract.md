# 0008 · `sensor_frame.v1` contract: spec files, shared golden fixture, Python reference consumer

**Status:** Accepted (2026-12-19)

**Context:** Ingest (Phase 1) already writes `sensor_frame.v1`, but the contract existed only as Rust code and
prose. Phase 2 (`model/`, PR 3) reads it with its own loader, so the two sides could drift with nothing to
catch it. The standard asks for a JSON Schema doc, golden fixtures tested by producer and consumer, and a
Python consumer test. The contract is also where label leakage is stopped: HAI test files carry the attack
labels, and a model that sees them, or a threshold tuned on test data, produces numbers that mean nothing.
(Numbered 0008 because PR 3 holds 0006 and 0007.)

**Decision:**
1. **Spec files** in `contracts/sensor_frame/`: `manifest.schema.json` (JSON Schema 2020-12, strict:
   `additionalProperties: false`, so a new field must be added to the schema as a minor bump before it
   ships) and `columns.json` (Arrow types, nullability, label values, forbidden feature names). Contract
   version 1.0.0; the data keeps `schema_version = "sensor_frame.v1"` (major only).
2. **One golden fixture, two tests.** `contracts/fixtures/sensor_frame/21.03/{train1,test1}` is ingest's
   output on the committed 600 s HAI slices. The Rust producer test regenerates it and requires byte
   equality plus schema conformance to `columns.json`; the Python consumer test validates it against the
   JSON Schema and loads it. Both sides test identical bytes, so neither can drift alone.
3. **Reference consumer** `contracts/python` (package `sensor_frame`): verified loading (manifest required,
   versions, sizes and sha256, no unlisted files, output paths confined to the split's own `features/` and
   `labels/`, exact columns and types, strictly increasing timestamps, off-grid step count equal to the
   manifest's), features and labels behind separate calls, `time_holdout` (with a required `purge_s` gap)
   and `assert_disjoint`.
4. **Leakage rules are part of the contract:** labels live in a separate file; no feature is named
   `attack*`, `label`, `time` or `timestamp` (enforced by producer test, JSON Schema and loader, even when
   the manifest and hashes are consistent). These are name checks: they stop accidental leaks under HAI's
   label names, not a label deliberately renamed to look like a tag. Splits are by time with a purge gap;
   test splits inform no choice.
5. **Dependencies (new project, `contracts/python`):** runtime `polars` and `pydantic`, both already used by
   `model/`. Dev: `jsonschema`, so the JSON Schema is executed rather than just documented (hand-checking
   2020-12 keywords like `prefixItems` and `$ref` would be an untested reimplementation); plus `pytest`,
   `hypothesis`, `ruff`, `pyright` as in `model/`. No new Rust dependency: the producer test reads
   `columns.json` with the existing `serde_json`.
6. **Parquet fixtures are committed** (~280 KB, `.gitignore` exception for `contracts/fixtures/**`), derived
   from data already in the repo, CC BY-SA 4.0 noted.

**Alternatives considered:**
- *Only a Markdown spec:* nothing executable, so drift is found by a failed training run, not a test.
- *Consumer test inside `model/`:* ties the contract to one consumer; `evals/` and `serve/infer` would each
  need their own copy. A shared package that `model/` can depend on by path is one loader for all.
- *Check the Arrow `schema_version` metadata in Python:* polars does not expose embedded Arrow metadata and
  `pyarrow` is a heavy dependency for one string; the manifest's `schema_version` is checked instead, and
  the Rust test checks the Parquet metadata.
- *Encode a "validation" role in the manifest:* which data is validation is a modelling choice (Phase 3
  decides whether one labelled test file becomes validation, ADR 0006), not a property of a split on disk.

**Consequences:** Any byte change to ingest output now fails the producer test until the fixture is
regenerated, which is the intent: an output change is a contract change. The strict JSON Schema means a
minor (additive) bump still makes old *validators* reject new manifests; old *readers* (pydantic,
`extra="ignore"`) keep working. Manifest provenance is `producer` only (no git SHA or run time); adding
those is a minor bump, and the producer test would then have to exclude them from the byte comparison. `model/`'s loader duplicates
`sensor_frame.load`; once PR 3 merges it should depend on `contracts/python` by path and delete its copy.
`just check` now runs the contract tests (`check-contracts`).

**Verification:** `just check-contracts` (54 Python tests: JSON Schema on the fixture and on leaky manifests,
refusals for missing manifest, tampered bytes, unlisted or duplicated files, paths into another split,
wrong versions, leaked label columns, naive, null, duplicate, backwards or uncounted off-grid timestamps;
time-holdout property test with purge) and `cargo nextest run -p hai-ingest --test
contract` (3 tests). A mutation check: editing one byte of a golden manifest makes the producer test fail.
