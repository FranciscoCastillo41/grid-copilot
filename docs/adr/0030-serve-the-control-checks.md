# 0030 · Serve the control checks

**Status:** Accepted (2026-12-22, as proposed under the project's standing rule)

**Context:** ADR 0029's checks beat PCA on their one exam, but the alert service (ADR 0011) can only score a PCA. An
operator should get the detector that was tested, not a close relative, and should be told which relationship broke.

**Decision:**

1. **Scored inside the Go service,** like PCA: 20 linear checks need no second process. `internal/scorer` now has a
   `Detector` (read-only, shared) and a `Stream` (one plant's memory); PCA and the checks both implement them.
2. **New contract `check_scorer.v1`:** the fitted checks as numbers, with each check's loop, its meaning in words and the
   largest error it made on normal days. `evals checks-export` writes it. The service tells the two artifacts apart by
   `schema_version`, and refuses an alarm rule chosen for another list of checks.
3. **The alarm rule is served as tested.** `evals/frozen/hai-checks.json` fixes the line (2.5) and the hold (30 s). An
   incident opens on the first second above the line and clears when the hold ends. The config's `open_after_s`,
   `clear_ratio`, `clear_after_s`, `hold_on_nan` and `parity` do not apply to the checks. `merge_gap_s` still groups alarms that follow each other
   into one incident: that changes how often a person is paged, not when the detector is in alarm.
4. **`alert.v1` 1.2.0 and `alerts_api.v1` 1.3.0** add `evidence.checks`: up to three checks above the alarm line, worst first, each with
   its loop, meaning, reading and expected reading. The first names the loop to look at. ADR 0029 named it over the first 10 s
   of an alarm; the event names it on the first second. On the 23.05 exam both name the same loop in all 34 catches.
   `top_tags` lists the tags the failed checks compare, so existing consumers keep working.
5. **No score rather than a wrong one.** A prediction looks back 60 s. For the first 63 s after a start, a gap or a missing
   reading the plant is unscored, and unscored seconds neither open an alarm nor clear one. A gap itself (a lost second)
   still closes an open incident with `stream_gap`, as for PCA; if the fault goes on, the incident reopens 63 s later.
6. **PCA stays servable,** per plant. The synthetic plants in the load tests are generated from a PCA, so they use it.

**Alternatives considered:** a separate scoring service (a network hop for 7 µs of arithmetic); ONNX (needs a runtime, and
hides the expected values an operator should see); replaying the last minute after a restart instead of saving it (the
source may not be able to).

**Consequences:** a checkpoint grows to about 41 kB (the last 61 readings of the 35 tags the checks read), written every 30 s. A stream that loses a second more often than about once a minute is never scored; `frames_unscored` shows it. One missing tag stops all checks
of a plant, as it does for PCA. The committed fixture is a toy fitted on ten minutes, because fitted weights are not
committed; `just checks-parity` exports the real ones. Each site needs its own list of checks and its own fit.

**Verification:** the service gives Python's scores within 2e-11 and the same alarm runs on every second of all 11 test files of
21.03, 22.04 and 23.05 (`serve/PARITY.md`). Tests: fixture parity in CI; a restart at any second continues exactly; a dropped
reading gives no score; an incident lasts as long as the tested alarm; a mismatched rule or artifact is refused.
