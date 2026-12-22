# 0024 · The alert service keeps a few hours of readings, so the dashboard can draw them

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** An alarm says what each top tag read at one second and how the score moved over 60 s. An operator deciding
whether P1_FT03 is a real fault asks what it did over the last ten minutes, and what the valve next to it did. The API
could not answer, so the dashboard has no tag trends and no plant view (dashboard spec, section 7). ADR 0018 looked at
serving raw windows and left it for later "at the edge"; this is that step.

**Decision:** `alerts_api.v1` goes to **1.2.0**. One route and one field are added; nothing changes meaning.

1. **`GET /plants/{id}/history?tags=&from_ts_ms=&to_ts_ms=&max_points=`** (any scope, read-only) returns the score and up
   to 16 tags on an even time grid.
   - **Each step has a lowest and a highest reading, not an average.** Averaging would hide the one-second spike the
     operator is looking for.
   - **At most `max_points` steps** (600 by default, 2,000 at most) over the part of the range that is held, so both the answer
     and the work are bounded whatever is asked, and `from_ts_ms=0` means "everything you have".
   - **A step with no reading is `null`.** The dashboard must draw a gap, never a line across it or a zero.
   - Steps start on whole multiples of their length, and the length depends only on how long the range is, so a live
     chart that asks again a second later does not shimmer.
   - `oldest_ts_ms` and `newest_ts_ms` say what is held, so a client can say "no readings before 13:05".
2. **Kept in memory, per plant, for `history_s`** (4 h by default, 48 h at most, 0 turns it off). Readings are stored as
   32-bit floats: 7 significant digits, for drawing. The exact readings behind an alarm stay in the alarm's evidence.
   That is about 1.2 MB per plant per hour for 79 tags, so 4.7 MB per plant by default. Memory is taken in one-minute
   blocks as data arrives, and blocks that leave the window are reused.
   The upper limit was 24 h at first and became 48 h on 2026-12-21, because the public replay is recorded from a test
   file 26 h long. At 48 h one plant takes about 58 MB, twice that before the garbage collector returns it: for a
   recording or a single plant, not for a fleet on the 150 MB budget.
3. **Display only.** Scores, incidents and checkpoints never read it, so replays stay byte-identical.
4. **`GET /plants` gains `time_zone`** (an IANA name from the plant's config, or null), the other field the dashboard spec
   was waiting for. HAI's plants say `Asia/Seoul` (ADR 0002).

**Alternatives considered:**
- *Write readings to SQLite:* survives a restart, but adds about 80 values per plant per second to the database that must
  never be slow to record an alarm, and needs its own retention. Sites already have a historian for long history.
- *Send readings on the live stream:* a push for every plant and tag, whether or not anyone is looking. A chart that asks
  for the last ten minutes once a second gets the same result, and the server holds no state per viewer.
- *Average, or pick points for shape (LTTB):* smaller answers, but they can lose the spike.
- *Put a wider window in each alarm:* ADR 0018 already rejected it; the checkpoint would grow and every webhook with it.

**Consequences:** Trends, the tag view and the plant view can be built on real readings. What gets harder:

- **A restart empties the window.** Charts show a gap until it refills, and an alarm older than the window has only its own
  evidence. If operators need more, the answer is a historian connection, not a larger number here.
- **Memory grows with plants.** Go's garbage collector roughly doubles what the readings themselves take: with full
  windows, 10 plants measured 142 MiB, right at the 150 MB budget (serving standard), and 20 plants 256 MiB, over it. A box
  that watches more than about 8 plants must lower `history_s`. The fleet design's 1,000 plants on one box (ADR 0014) holds
  only with `history_s: 0`; an edge box watches one site.
- Raw readings are now readable by any API token at the site. They still do not leave it: ADR 0014's uplink does not carry
  this route.

Consumers updated in the same PR: the dashboard's generated types, response check, sample data and recorded replay, and
`contracts/python/tests/test_serving_contracts.py`. The copilot reads neither addition, so it is unchanged. Letting it
quote trends would change its prompts and test set, so that is its own step.

**Verification:** tests that a one-second spike in an hour survives 60 points, that gaps and missing tags are null, that old
blocks go and an outage empties the window, 20,000 random ranges against the grid rules (sliding included), block reuse, and reading while appending under
`-race`; API tests for the exact JSON, every error code and the token scopes; an end-to-end test that the history of each
top tag at the second an alarm opened equals the reading in the alarm. Measurements are in `serve/BENCHMARKS.md`.
