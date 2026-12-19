# `sensor_frame.v1` (contract version 1.0.0)

Clean HAI sensor data, one directory per split. Producer: `ingest/` (Rust). Consumers: `model/`, `evals/`,
`serve/infer`. Decision record: `docs/adr/0008-sensor-frame-v1-contract.md`.

| File | What it is |
|---|---|
| `manifest.schema.json` | JSON Schema (2020-12) of `manifest.json` |
| `columns.json` | Arrow/Parquet schema rules of the two data files, machine-readable |
| `../fixtures/sensor_frame/21.03/` | Golden fixture: `train1` and `test1`, 600 s each, exactly as `ingest/` writes them |
| `../python/` | Reference consumer (`sensor_frame` package) and the consumer test |

## Layout

```
<root>/<dataset_version>/<split>/
  manifest.json                    provenance, hashes, policy, issue counts
  features/part-NNNNN.parquet      timestamp + one Float64 column per sensor tag
  labels/part-NNNNN.parquet        timestamp + attack, attack_P1.. as Int8 (only if the split has labels)
```

`split` is `train<N>` (normal operation) or `test<N>` (attacks labelled). `dataset_version` is the HAI release,
e.g. `21.03`.

## Columns

| File | Column | Arrow type | Nullable |
|---|---|---|---|
| both | `timestamp` (first) | `Timestamp(Millisecond, "UTC")` | no |
| features | every tag, in `manifest.tags` order | `Float64` | yes (unparseable or non-finite input, counted in `issues`) |
| labels | every label, in `manifest.labels` order | `Int8`, values 0/1 | yes |

- Timestamps are strictly increasing. Steps are normally 1 s; gaps are kept and counted (`issues.gaps`), and steps
  that are not a whole number of seconds are kept and counted (`issues.off_grid_steps`). The consumer recounts
  them and refuses a split whose count differs from its manifest.
- Feature and label files of a split have the same timestamps, row for row.
- The embedded Arrow schema carries `schema_version = sensor_frame.v1`.

## Rules that keep evaluation honest

1. **Labels never sit next to features.** They are written to a separate file. No feature column may be named
   `attack*`, `label`, `time` or `timestamp` (case ignored), checked by the producer test, the JSON Schema and
   the consumer at load time. A model that only calls `features()` cannot see the answer. These checks are
   name-based: they stop accidental leaks under HAI's label names, not a label deliberately renamed to look like
   a tag.
2. **No manifest, no data.** Consumers refuse a split without `manifest.json`, with a different
   `schema_version` major or `dataset_version`, with any output whose size or sha256 differs, or with a Parquet
   file the manifest does not list, or an output path outside `features/` and `labels/` of its own split (so a
   `train` manifest cannot point at `../test1/`). A run can record the manifest hash and prove which bytes it saw.
3. **Splits by time, never random.** `time_holdout` takes validation as the latest rows of a train series and
   drops the fit rows in the `purge_s` seconds before it (required argument; set it to the model's window
   length), so no fit window and no validation window share a second. `assert_disjoint` refuses frames that
   share a second.
4. **Test data informs nothing.** Thresholds, early stopping, model and fusion choices are made on validation
   data. Test splits are read for scoring once, after those choices are frozen. Note that in HAI 21.03 the test
   files are *earlier* in calendar time than the train files, so the guard here is "test is never used to
   choose", not "test comes last".

## Changing it

The JSON Schema is strict (`additionalProperties: false`): a 1.0.0 validator rejects a 1.1.0 manifest with a new
field. That is deliberate, so a field cannot ship before the schema names it. Readers stay compatible across
minor versions because the Python consumer ignores unknown fields; strict validation is for the producer side
and the fixture.

Additive optional field: minor bump. Anything else: major bump (`sensor_frame.v2`). Either way: an ADR, the
`version` in both JSON files and `CONTRACT_VERSION` in the Python package, regenerated fixtures
(`UPDATE_GOLDEN=1 cargo nextest run -p hai-ingest --test contract`), and every consumer updated in the same PR.
