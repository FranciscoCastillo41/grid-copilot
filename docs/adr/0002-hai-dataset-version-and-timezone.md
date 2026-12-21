# 0002 · Start Phase 1 on HAI 21.03, timestamps as KST

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** HAI has four public releases (20.07, 21.03, 22.04, 23.05) in [icsdataset/hai](https://github.com/icsdataset/hai), licensed CC BY-SA 4.0. 20.07 and 21.03 are plain gzip CSVs in git. 22.04 and 23.05 are stored with Git LFS, which needs `git lfs` and LFS bandwidth to fetch. 21.03 has 3 train files (normal operation, ~921k rows) and 5 test files (with attacks, ~402k rows), 1 Hz, 79 tags, and four label columns (`attack`, `attack_P1..P3`) inside the CSV. The CSV timestamps have no offset. The dataset documentation does not state a timezone; the testbed is in South Korea.

**Decision:** Build and test Phase 1 on HAI **21.03**. The pipeline is version-agnostic (header-driven, `,` or `;` delimiter, `time` or `timestamp`, `.csv` or `.csv.gz`), and every manifest records `dataset_version`. Treat source timestamps as **KST (UTC+09:00)**, a fixed offset with no DST, convert to UTC milliseconds, and record `source_tz` in every manifest. The offset is a CLI flag (`--source-tz`) so it can be corrected without code changes.

**Alternatives considered:**
- *23.05 first*: newest and has endpoint (HAIEnd) data, but needs Git LFS, and its labels live in separate files, so the first version would carry two layouts at once. Worth adding next (done in Phase 3).
- *22.04*: harder attacks, but also LFS-only, and fewer published results to compare against than 21.03 (HAICon 2021).
- *Keep timestamps naive (no timezone)*: simplest, but every later phase (alerts, dashboard) shows times to operators, and naive times invite off-by-9-hours bugs.

**Consequences:** Results are comparable with HAICon 2021 work. Moving to 23.05 later means a new `dataset_version` directory, not a code rewrite. If the KST assumption is wrong, all absolute times shift by a constant; relative times, gaps and windows are unaffected.

**Verification:** `hai-cli ingest` builds all 8 files of 21.03 with manifests (see `ingest/README.md`). A unit test pins `2020-07-11 00:00:00` KST to `2020-07-10T15:00:00Z`. Revisit if the HAI authors document a timezone.
