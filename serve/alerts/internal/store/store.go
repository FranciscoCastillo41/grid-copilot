// Package store is the audit trail: an append-only incident event log, per-plant checkpoints and the
// delivery outbox, in one SQLite file. Events, outbox rows and the checkpoint commit in one transaction, so a
// crash leaves either all of a step or none of it.
package store

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strconv"
	"strings"
	"time"

	_ "modernc.org/sqlite" // pure-Go SQLite driver: keeps the binary static

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
)

// ErrNotFound means no incident has that id.
var ErrNotFound = errors.New("incident not found")

const schema = `
CREATE TABLE IF NOT EXISTS incident_events (
	seq            INTEGER PRIMARY KEY AUTOINCREMENT,
	incident_id    TEXT    NOT NULL,
	kind           TEXT    NOT NULL,
	plant          TEXT    NOT NULL,
	ts_ms          INTEGER NOT NULL,
	payload        TEXT    NOT NULL,
	recorded_at_ms INTEGER NOT NULL,
	UNIQUE (incident_id, kind, ts_ms)
);
DROP INDEX IF EXISTS incident_events_incident;
CREATE INDEX IF NOT EXISTS incident_events_by_incident ON incident_events (incident_id, seq, kind);
CREATE INDEX IF NOT EXISTS incident_events_opened ON incident_events (ts_ms, seq, incident_id) WHERE kind = 'opened';
CREATE INDEX IF NOT EXISTS incident_events_plant ON incident_events (plant, kind, ts_ms);
CREATE TRIGGER IF NOT EXISTS incident_events_no_update BEFORE UPDATE ON incident_events
	BEGIN SELECT RAISE(ABORT, 'incident_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS incident_events_no_delete BEFORE DELETE ON incident_events
	BEGIN SELECT RAISE(ABORT, 'incident_events is append-only'); END;
CREATE TABLE IF NOT EXISTS checkpoints (
	plant         TEXT PRIMARY KEY,
	last_ts_ms    INTEGER NOT NULL,
	state         TEXT    NOT NULL,
	updated_at_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
	id              INTEGER PRIMARY KEY AUTOINCREMENT,
	event_seq       INTEGER NOT NULL REFERENCES incident_events (seq),
	route           TEXT    NOT NULL,
	idempotency_key TEXT    NOT NULL UNIQUE,
	status          TEXT    NOT NULL DEFAULT 'pending',
	attempts        INTEGER NOT NULL DEFAULT 0,
	next_at_ms      INTEGER NOT NULL,
	last_error      TEXT    NOT NULL DEFAULT '',
	done_at_ms      INTEGER
);
CREATE INDEX IF NOT EXISTS outbox_due ON outbox (status, next_at_ms);
`

// Store wraps the SQLite database.
type Store struct {
	db  *sql.DB // reads
	wdb *sql.DB // the one writer, on its own connection: a slow list query must never hold up an alarm's commit
	now func() time.Time
}

// Open creates or opens the database. synchronous=FULL makes a committed transaction survive power loss, not
// only a process kill.
func Open(ctx context.Context, path string, now func() time.Time) (*Store, error) {
	dsn := "file:" + path + "?_pragma=journal_mode(WAL)&_pragma=synchronous(FULL)&_pragma=busy_timeout(10000)" +
		"&_pragma=foreign_keys(ON)&_txlock=immediate"
	db, err := sql.Open("sqlite", dsn)
	if err != nil {
		return nil, fmt.Errorf("opening %s: %w", path, err)
	}
	db.SetMaxOpenConns(4)
	if _, err := db.ExecContext(ctx, schema); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("creating schema: %w", err)
	}
	wdb, err := sql.Open("sqlite", dsn)
	if err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("opening %s: %w", path, err)
	}
	wdb.SetMaxOpenConns(1)
	if now == nil {
		now = time.Now
	}
	return &Store{db: db, wdb: wdb, now: now}, nil
}

// Close closes the database.
func (s *Store) Close() error {
	if err := errors.Join(s.wdb.Close(), s.db.Close()); err != nil {
		return fmt.Errorf("closing store: %w", err)
	}
	return nil
}

// Ping checks the database answers (readiness).
func (s *Store) Ping(ctx context.Context) error {
	if err := s.db.PingContext(ctx); err != nil {
		return fmt.Errorf("pinging store: %w", err)
	}
	return nil
}

// Stored is an event with its position in the log.
type Stored struct {
	Seq        int64          `json:"seq"`
	RecordedAt int64          `json:"recorded_at_ms"`
	Event      incident.Event `json:"event"`
}

// Checkpoint is how far one plant has been processed, with the state to resume from.
type Checkpoint struct {
	Plant  string
	LastTS int64
	State  json.RawMessage
}

// Commit is one plant's step: new events, the deliveries they need, and the checkpoint after them.
type Commit struct {
	Events     []incident.Event
	Checkpoint *Checkpoint
}

// RouteFor decides which external routes an event goes to (severity and kind rules live in the router).
type RouteFor func(incident.Event) []string

// Apply writes several commits in one transaction. It returns only the events that were new: an event already
// in the log (same incident, kind and time, i.e. a replay after a crash) is dropped, and so are its deliveries.
func (s *Store) Apply(ctx context.Context, commits []Commit, routes RouteFor) ([]Stored, error) {
	tx, err := s.wdb.BeginTx(ctx, nil)
	if err != nil {
		return nil, fmt.Errorf("begin: %w", err)
	}
	defer func() { _ = tx.Rollback() }()
	now := s.now().UnixMilli()
	var out []Stored
	for _, c := range commits {
		for _, ev := range c.Events {
			st, inserted, err := insertEvent(ctx, tx, ev, now)
			if err != nil {
				return nil, err
			}
			if !inserted {
				continue
			}
			out = append(out, st)
			if routes == nil {
				continue
			}
			for _, r := range routes(ev) {
				key := fmt.Sprintf("%s:%s:%d:%s", ev.IncidentID, ev.Kind, ev.TS, r)
				if _, err := tx.ExecContext(ctx,
					`INSERT INTO outbox (event_seq, route, idempotency_key, next_at_ms) VALUES (?, ?, ?, ?)
					 ON CONFLICT (idempotency_key) DO NOTHING`, st.Seq, r, key, now); err != nil {
					return nil, fmt.Errorf("queueing delivery: %w", err)
				}
			}
		}
		if cp := c.Checkpoint; cp != nil {
			if _, err := tx.ExecContext(ctx,
				`INSERT INTO checkpoints (plant, last_ts_ms, state, updated_at_ms) VALUES (?, ?, ?, ?)
				 ON CONFLICT (plant) DO UPDATE SET last_ts_ms = excluded.last_ts_ms, state = excluded.state,
				 updated_at_ms = excluded.updated_at_ms WHERE excluded.last_ts_ms >= checkpoints.last_ts_ms`,
				cp.Plant, cp.LastTS, string(cp.State), now); err != nil {
				return nil, fmt.Errorf("writing checkpoint: %w", err)
			}
		}
	}
	if err := tx.Commit(); err != nil {
		return nil, fmt.Errorf("commit: %w", err)
	}
	return out, nil
}

type execer interface {
	QueryRowContext(ctx context.Context, query string, args ...any) *sql.Row
}

func insertEvent(ctx context.Context, tx execer, ev incident.Event, now int64) (Stored, bool, error) {
	payload, err := json.Marshal(ev)
	if err != nil {
		return Stored{}, false, fmt.Errorf("encoding event: %w", err)
	}
	var seq int64
	err = tx.QueryRowContext(ctx,
		`INSERT INTO incident_events (incident_id, kind, plant, ts_ms, payload, recorded_at_ms)
		 VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (incident_id, kind, ts_ms) DO NOTHING RETURNING seq`,
		ev.IncidentID, string(ev.Kind), ev.Plant, ev.TS, string(payload), now).Scan(&seq)
	if errors.Is(err, sql.ErrNoRows) {
		return Stored{}, false, nil
	}
	if err != nil {
		return Stored{}, false, fmt.Errorf("appending event: %w", err)
	}
	return Stored{Seq: seq, RecordedAt: now, Event: ev}, true, nil
}

// LoadCheckpoint returns a plant's checkpoint (ok=false if it has none).
func (s *Store) LoadCheckpoint(ctx context.Context, plant string) (Checkpoint, bool, error) {
	cp := Checkpoint{Plant: plant}
	var state string
	err := s.db.QueryRowContext(ctx, `SELECT last_ts_ms, state FROM checkpoints WHERE plant = ?`, plant).
		Scan(&cp.LastTS, &state)
	if errors.Is(err, sql.ErrNoRows) {
		return cp, false, nil
	}
	if err != nil {
		return cp, false, fmt.Errorf("reading checkpoint: %w", err)
	}
	cp.State = json.RawMessage(state)
	return cp, true, nil
}

// Action is an event written through the API: an operator's acknowledgement, verdict or resolution, or the
// copilot's explanation. Client is the name of the token that sent it.
type Action struct {
	Kind        incident.Kind // Acknowledged | Verdict | Resolved | Explained
	Operator    string
	Note        string
	Verdict     string
	Client      string
	Explanation json.RawMessage
}

// ErrBadAction means the action's kind cannot be written through the API.
var ErrBadAction = errors.New("not an API event kind")

// ErrStillActive means a resolution was asked for an incident that has not cleared: resolving a live alarm
// would hide it (and any escalation after it) from the open and acknowledged views.
var ErrStillActive = errors.New("incident has not cleared")

// ErrExplanationLimit means the episode already holds MaxExplanations explanations.
var ErrExplanationLimit = errors.New("explanation limit reached")

// MaxExplanations caps the distinct explanations per episode, so an annotate token cannot grow the
// append-only log without bound.
const MaxExplanations = 20

// Record appends an API event to an incident. Repeats are not errors and write nothing (created=false, the
// standing event returned), so a double-click or a retried request never writes twice:
//   - acknowledged: the first acknowledgement (or resolution) of an episode stands;
//   - resolved: the first resolution of an episode stands;
//   - verdict: a verdict equal to the current one stands; a different one is appended and becomes current;
//   - explained: an identical explanation (the same JSON value, whatever its whitespace or key order) stands;
//     a different one is appended, as the copilot may explain again with more evidence, up to MaxExplanations
//     (then ErrExplanationLimit).
//
// Only a cleared incident can be resolved (ErrStillActive otherwise). A reopened incident is a new episode: it
// needs acknowledging, a verdict and resolving again.
func (s *Store) Record(ctx context.Context, id string, a Action) (Stored, bool, error) {
	if a.Kind.FromEngine() || a.Kind == "" {
		return Stored{}, false, fmt.Errorf("%w: %q", ErrBadAction, a.Kind)
	}
	tx, err := s.wdb.BeginTx(ctx, nil)
	if err != nil {
		return Stored{}, false, fmt.Errorf("begin: %w", err)
	}
	defer func() { _ = tx.Rollback() }()
	evs, err := eventsOf(ctx, tx, id)
	if err != nil {
		return Stored{}, false, err
	}
	if len(evs) == 0 {
		return Stored{}, false, ErrNotFound
	}
	inc := Fold(evs)
	standing, ok, explained := standingEvent(evs, a)
	if ok {
		return standing, false, nil
	}
	if a.Kind == incident.Resolved && inc.EndTS == 0 {
		return Stored{}, false, ErrStillActive
	}
	if a.Kind == incident.Explained && explained >= MaxExplanations {
		return Stored{}, false, ErrExplanationLimit
	}
	now := s.now().UnixMilli()
	for _, e := range evs { // (incident, kind, ts) is unique: a later event of the same kind needs a later ts
		if e.Event.Kind == a.Kind && e.Event.TS >= now {
			now = e.Event.TS + 1
		}
	}
	ev := incident.Event{
		Schema: incident.AlertSchema, IncidentID: id, Kind: a.Kind, Plant: inc.Plant, TS: now,
		StartTS: inc.StartTS, Severity: inc.Severity, Peak: inc.Peak, Line: inc.Line, Operator: a.Operator,
		Note: a.Note, Verdict: a.Verdict, Client: a.Client, Explanation: a.Explanation, Model: inc.Model,
		TraceID: incident.TraceID(id, a.Kind, now),
	}
	st, inserted, err := insertEvent(ctx, tx, ev, now)
	if err != nil {
		return Stored{}, false, err
	}
	if !inserted {
		return Stored{}, false, fmt.Errorf("%s of %s at %d was not recorded", a.Kind, id, now)
	}
	if err := tx.Commit(); err != nil {
		return Stored{}, false, fmt.Errorf("commit: %w", err)
	}
	return st, true, nil
}

// standingEvent is the event that already answers a repeated action in the current episode, if any, and the
// number of explanations in the episode.
func standingEvent(evs []Stored, a Action) (Stored, bool, int) {
	episode := 0
	for i, e := range evs {
		if e.Event.Kind == incident.Opened || e.Event.Kind == incident.Reopened {
			episode = i
		}
	}
	var verdictEvent, sameExplanation *Stored
	explained := 0
	for i := len(evs) - 1; i > episode; i-- {
		e := evs[i]
		switch {
		case a.Kind == incident.Acknowledged && (e.Event.Kind == incident.Acknowledged || e.Event.Kind == incident.Resolved):
			return e, true, 0
		case a.Kind == incident.Resolved && e.Event.Kind == incident.Resolved:
			return e, true, 0
		case e.Event.Kind == incident.Explained:
			explained++
			if sameExplanation == nil && a.Kind == incident.Explained && sameJSON(e.Event.Explanation, a.Explanation) {
				sameExplanation = &evs[i]
			}
		case verdictEvent == nil && e.Event.Verdict != "":
			verdictEvent = &evs[i]
		}
	}
	if sameExplanation != nil {
		return *sameExplanation, true, explained
	}
	if a.Kind == incident.Verdict && verdictEvent != nil && verdictEvent.Event.Verdict == a.Verdict {
		return *verdictEvent, true, explained
	}
	return Stored{}, false, explained
}

// sameJSON reports whether two JSON documents hold the same value: whitespace and object key order are ignored,
// and numbers are compared as written.
func sameJSON(a, b json.RawMessage) bool {
	ca, okA := canonicalJSON(a)
	cb, okB := canonicalJSON(b)
	return okA && okB && bytes.Equal(ca, cb)
}

// canonicalJSON re-encodes a document with sorted keys and no insignificant whitespace.
func canonicalJSON(raw json.RawMessage) ([]byte, bool) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var v any
	if dec.Decode(&v) != nil {
		return nil, false
	}
	out, err := json.Marshal(v)
	return out, err == nil
}

type querier interface {
	QueryContext(ctx context.Context, query string, args ...any) (*sql.Rows, error)
}

func scanEvents(rows *sql.Rows) ([]Stored, error) {
	defer func() { _ = rows.Close() }()
	var out []Stored
	for rows.Next() {
		var st Stored
		var payload string
		if err := rows.Scan(&st.Seq, &payload, &st.RecordedAt); err != nil {
			return nil, fmt.Errorf("scanning event: %w", err)
		}
		if err := json.Unmarshal([]byte(payload), &st.Event); err != nil {
			return nil, fmt.Errorf("decoding event %d: %w", st.Seq, err)
		}
		out = append(out, st)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("reading events: %w", err)
	}
	return out, nil
}

func eventsOf(ctx context.Context, q querier, id string) ([]Stored, error) {
	rows, err := q.QueryContext(ctx,
		`SELECT seq, payload, recorded_at_ms FROM incident_events WHERE incident_id = ? ORDER BY seq`, id)
	if err != nil {
		return nil, fmt.Errorf("querying incident: %w", err)
	}
	return scanEvents(rows)
}

// EventsSince returns up to limit events with seq > after, oldest first (SSE resume, audits).
func (s *Store) EventsSince(ctx context.Context, after int64, limit int) ([]Stored, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT seq, payload, recorded_at_ms FROM incident_events WHERE seq > ? ORDER BY seq LIMIT ?`, after, limit)
	if err != nil {
		return nil, fmt.Errorf("querying events: %w", err)
	}
	return scanEvents(rows)
}

// Incident is the current view of one incident, folded from its events.
type Incident struct {
	ID           string             `json:"id"`
	Plant        string             `json:"plant"`
	Status       string             `json:"status"` // open | acknowledged | cleared | resolved
	Acked        bool               `json:"acknowledged"`
	AckedBy      string             `json:"acknowledged_by,omitempty"`
	Verdict      string             `json:"verdict,omitempty"`
	VerdictBy    string             `json:"verdict_by,omitempty"`
	Resolved     bool               `json:"resolved"`
	ResolvedBy   string             `json:"resolved_by,omitempty"`
	Explanations int                `json:"explanations"`
	Severity     string             `json:"severity"`
	StartTS      int64              `json:"start_ts_ms"`
	OpenedTS     int64              `json:"opened_ts_ms"`
	EndTS        int64              `json:"end_ts_ms,omitempty"`
	EndReason    string             `json:"end_reason,omitempty"`
	LastTS       int64              `json:"last_event_ts_ms"`
	Reopens      int                `json:"reopens"`
	Peak         float64            `json:"peak_score"`
	Line         float64            `json:"line"`
	Model        incident.ModelRef  `json:"model"`
	TraceID      string             `json:"trace_id,omitempty"` // the opened event's
	Evidence     *incident.Evidence `json:"evidence,omitempty"`
	Events       []Stored           `json:"events,omitempty"`
	LastSeq      int64              `json:"last_seq"`
}

// Statuses. Resolved wins over cleared, cleared over acknowledged.
const (
	StatusOpen         = "open"
	StatusAcknowledged = "acknowledged"
	StatusCleared      = "cleared"
	StatusResolved     = "resolved"
)

// Fold builds the incident view from its events (in log order).
func Fold(evs []Stored) Incident {
	var inc Incident
	life := incident.Opened
	for _, st := range evs {
		e := st.Event
		inc.LastSeq = st.Seq
		if e.Kind.FromEngine() { // API events carry wall time, engine events sensor time
			inc.LastTS = max(inc.LastTS, e.TS)
			if e.Severity == incident.High || inc.Severity == "" {
				inc.Severity = e.Severity
			}
			inc.Peak = max(inc.Peak, e.Peak)
		}
		switch e.Kind {
		case incident.Opened:
			inc.ID, inc.Plant, inc.StartTS, inc.OpenedTS = e.IncidentID, e.Plant, e.StartTS, e.TS
			inc.Line, inc.Model, inc.Evidence, inc.TraceID = e.Line, e.Model, e.Evidence, e.TraceID
			life = e.Kind
		case incident.Reopened:
			inc.Reopens++
			inc.EndTS, inc.EndReason = 0, ""
			// A reopened incident is a new episode: an earlier acknowledgement, verdict or resolution (perhaps
			// "false_alarm") must not hide it, so it needs them again.
			inc.Acked, inc.AckedBy, inc.Verdict, inc.VerdictBy = false, "", "", ""
			inc.Resolved, inc.ResolvedBy = false, ""
			if e.Evidence != nil {
				inc.Evidence = e.Evidence
			}
			life = e.Kind
		case incident.Escalated:
			if e.Evidence != nil {
				inc.Evidence = e.Evidence
			}
		case incident.Cleared:
			inc.EndTS, inc.EndReason = e.EndTS, e.Reason
			life = e.Kind
		case incident.Acknowledged:
			inc.Acked, inc.AckedBy = true, e.Operator
		case incident.Resolved:
			inc.Resolved, inc.ResolvedBy = true, e.Operator
			if !inc.Acked { // resolving implies acknowledging
				inc.Acked, inc.AckedBy = true, e.Operator
			}
		case incident.Explained:
			inc.Explanations++
		case incident.Verdict:
		}
		if !e.Kind.FromEngine() && e.Verdict != "" {
			inc.Verdict, inc.VerdictBy = e.Verdict, e.Operator
		}
		if inc.ID == "" {
			inc.ID, inc.Plant = e.IncidentID, e.Plant
		}
	}
	switch {
	case inc.Resolved:
		inc.Status = StatusResolved
	case life == incident.Cleared:
		inc.Status = StatusCleared
	case inc.Acked:
		inc.Status = StatusAcknowledged
	default:
		inc.Status = StatusOpen
	}
	return inc
}

// Summary is the compact view of an incident: what an operator or an LLM needs to triage it, in a few
// hundred bytes, with human-readable times.
type Summary struct {
	ID           string   `json:"id"`
	Plant        string   `json:"plant"`
	Status       string   `json:"status"`
	Severity     string   `json:"severity"`
	Start        string   `json:"start"`         // RFC 3339 UTC, first second above the line
	End          string   `json:"end,omitempty"` // RFC 3339 UTC, last second in alarm (cleared or resolved)
	DurationS    int64    `json:"duration_s"`    // end (or latest event) minus start, seconds
	PeakOverLine float64  `json:"peak_over_line"`
	TopTags      []string `json:"top_tags"` // tags with the largest residuals when it opened, largest first
	Acknowledged bool     `json:"acknowledged"`
	Verdict      string   `json:"verdict,omitempty"`
	Reopens      int      `json:"reopens"`
	EndReason    string   `json:"end_reason,omitempty"`
	Explanations int      `json:"explanations"`
	TraceID      string   `json:"trace_id,omitempty"`
}

// Summarise builds the compact view.
func (inc Incident) Summarise() Summary {
	rfc := func(ms int64) string { return time.UnixMilli(ms).UTC().Format(time.RFC3339) }
	end := inc.LastTS
	sum := Summary{
		ID: inc.ID, Plant: inc.Plant, Status: inc.Status, Severity: inc.Severity, Start: rfc(inc.StartTS),
		Acknowledged: inc.Acked, Verdict: inc.Verdict, Reopens: inc.Reopens, EndReason: inc.EndReason,
		Explanations: inc.Explanations, TraceID: inc.TraceID, TopTags: []string{},
	}
	if inc.EndTS > 0 { // cleared or resolved in this episode (a reopen resets it)
		sum.End, end = rfc(inc.EndTS), inc.EndTS
	}
	sum.DurationS = max(end-inc.StartTS, 0) / 1000
	if inc.Line > 0 {
		sum.PeakOverLine = math.Round(inc.Peak/inc.Line*100) / 100
	}
	if inc.Evidence != nil {
		for i, c := range inc.Evidence.TopTags {
			if i == 3 {
				break
			}
			sum.TopTags = append(sum.TopTags, c.Tag)
		}
	}
	return sum
}

// Get returns one incident with its full event history.
func (s *Store) Get(ctx context.Context, id string) (Incident, error) {
	evs, err := eventsOf(ctx, s.db, id)
	if err != nil {
		return Incident{}, err
	}
	if len(evs) == 0 {
		return Incident{}, ErrNotFound
	}
	inc := Fold(evs)
	inc.Events = evs
	return inc, nil
}

// Filter selects incidents for List. Results are ordered by opening time, newest first.
type Filter struct {
	Plant       string
	Status      string // "" = any; open | acknowledged | cleared | resolved
	Severity    string // "" = any; low | high (high = ever reached high)
	OpenedSince int64  // UTC ms, inclusive; 0 = no bound
	OpenedUntil int64  // UTC ms, exclusive; 0 = no bound
	Limit       int    // 1..1000, default 50
	Cursor      string // from a previous page's next cursor
}

// ErrBadCursor means the cursor was not produced by List.
var ErrBadCursor = errors.New("invalid cursor")

func encodeCursor(ts, seq int64) string {
	return base64.RawURLEncoding.EncodeToString([]byte(strconv.FormatInt(ts, 10) + ":" + strconv.FormatInt(seq, 10)))
}

func decodeCursor(c string) (int64, int64, error) {
	b, err := base64.RawURLEncoding.DecodeString(c)
	if err != nil {
		return 0, 0, ErrBadCursor
	}
	a, z, ok := strings.Cut(string(b), ":")
	ts, err1 := strconv.ParseInt(a, 10, 64)
	seq, err2 := strconv.ParseInt(z, 10, 64)
	if !ok || err1 != nil || err2 != nil {
		return 0, 0, ErrBadCursor
	}
	return ts, seq, nil
}

// listQuery selects the ids of one page of incidents, newest first, and one more to tell whether a page follows.
func listQuery(f Filter) (string, []any, error) {
	inner := `SELECT o.incident_id AS id, o.ts_ms AS opened_ts, o.seq AS opened_seq,
		(SELECT l.kind FROM incident_events l WHERE l.incident_id = o.incident_id
			AND l.kind IN ('opened', 'reopened', 'cleared') ORDER BY l.seq DESC LIMIT 1) AS life,
		EXISTS (SELECT 1 FROM incident_events a WHERE a.incident_id = o.incident_id
			AND a.kind IN ('acknowledged', 'resolved') AND a.seq > (SELECT MAX(r.seq) FROM incident_events r
				WHERE r.incident_id = o.incident_id AND r.kind IN ('opened', 'reopened'))) AS acked,
		EXISTS (SELECT 1 FROM incident_events d WHERE d.incident_id = o.incident_id AND d.kind = 'resolved'
			AND d.seq > (SELECT MAX(r.seq) FROM incident_events r WHERE r.incident_id = o.incident_id
				AND r.kind IN ('opened', 'reopened'))) AS resolved,
		EXISTS (SELECT 1 FROM incident_events h WHERE h.incident_id = o.incident_id
			AND json_extract(h.payload, '$.severity') = 'high'
			AND h.kind IN ('opened', 'reopened', 'escalated', 'cleared')) AS high
		FROM incident_events o WHERE o.kind = 'opened'`
	var args []any
	if f.Plant != "" {
		inner += ` AND o.plant = ?`
		args = append(args, f.Plant)
	}
	if f.OpenedSince > 0 {
		inner += ` AND o.ts_ms >= ?`
		args = append(args, f.OpenedSince)
	}
	if f.OpenedUntil > 0 {
		inner += ` AND o.ts_ms < ?`
		args = append(args, f.OpenedUntil)
	}
	q := `SELECT id, opened_ts, opened_seq FROM (` + inner + `) WHERE 1 = 1`
	switch f.Status {
	case StatusOpen:
		q += ` AND life <> 'cleared' AND NOT resolved AND NOT acked`
	case StatusAcknowledged:
		q += ` AND life <> 'cleared' AND NOT resolved AND acked`
	case StatusCleared:
		q += ` AND NOT resolved AND life = 'cleared'`
	case StatusResolved:
		q += ` AND resolved`
	}
	switch f.Severity {
	case incident.High:
		q += ` AND high`
	case incident.Low:
		q += ` AND NOT high`
	}
	if f.Cursor != "" {
		ts, seq, err := decodeCursor(f.Cursor)
		if err != nil {
			return "", nil, err
		}
		q += ` AND (opened_ts, opened_seq) < (?, ?)`
		args = append(args, ts, seq)
	}
	q += ` ORDER BY opened_ts DESC, opened_seq DESC LIMIT ?`
	args = append(args, f.Limit+1)
	return q, args, nil
}

// List returns one page of incidents (without event histories) and the cursor of the next page ("" if none).
// Every filter, including status, is applied in SQL, so a page is never short while more matches exist.
func (s *Store) List(ctx context.Context, f Filter) ([]Incident, string, error) {
	if f.Limit <= 0 || f.Limit > 1000 {
		f.Limit = 50
	}
	q, args, err := listQuery(f)
	if err != nil {
		return nil, "", err
	}
	rows, err := s.db.QueryContext(ctx, q, args...)
	if err != nil {
		return nil, "", fmt.Errorf("listing incidents: %w", err)
	}
	type key struct {
		id      string
		ts, seq int64
	}
	var keys []key
	for rows.Next() {
		var k key
		if err := rows.Scan(&k.id, &k.ts, &k.seq); err != nil {
			_ = rows.Close()
			return nil, "", fmt.Errorf("scanning incident: %w", err)
		}
		keys = append(keys, k)
	}
	_ = rows.Close()
	if err := rows.Err(); err != nil {
		return nil, "", fmt.Errorf("listing incidents: %w", err)
	}
	next := ""
	if len(keys) > f.Limit {
		keys = keys[:f.Limit]
		last := keys[len(keys)-1]
		next = encodeCursor(last.ts, last.seq)
	}
	out := make([]Incident, 0, len(keys))
	for _, k := range keys {
		evs, err := eventsOf(ctx, s.db, k.id)
		if err != nil {
			return nil, "", err
		}
		out = append(out, Fold(evs))
	}
	return out, next, nil
}

// Delivery is one pending outbox row.
type Delivery struct {
	ID             int64
	Route          string
	IdempotencyKey string
	Attempts       int
	Event          incident.Event
}

// DueDeliveries returns a route's pending deliveries whose next attempt time has come ("" = every route).
func (s *Store) DueDeliveries(ctx context.Context, route string, limit int) ([]Delivery, error) {
	rows, err := s.db.QueryContext(ctx,
		`SELECT o.id, o.route, o.idempotency_key, o.attempts, e.payload FROM outbox o
		 JOIN incident_events e ON e.seq = o.event_seq
		 WHERE o.status = 'pending' AND o.next_at_ms <= ? AND (? = '' OR o.route = ?) ORDER BY o.id LIMIT ?`,
		s.now().UnixMilli(), route, route, limit)
	if err != nil {
		return nil, fmt.Errorf("querying outbox: %w", err)
	}
	defer func() { _ = rows.Close() }()
	var out []Delivery
	for rows.Next() {
		var d Delivery
		var payload string
		if err := rows.Scan(&d.ID, &d.Route, &d.IdempotencyKey, &d.Attempts, &payload); err != nil {
			return nil, fmt.Errorf("scanning outbox: %w", err)
		}
		if err := json.Unmarshal([]byte(payload), &d.Event); err != nil {
			return nil, fmt.Errorf("decoding outbox event: %w", err)
		}
		out = append(out, d)
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("reading outbox: %w", err)
	}
	return out, nil
}

// MarkDelivered records a 2xx from the route.
func (s *Store) MarkDelivered(ctx context.Context, id int64) error {
	_, err := s.wdb.ExecContext(ctx, `UPDATE outbox SET status = 'delivered', attempts = attempts + 1,
		done_at_ms = ?, last_error = '' WHERE id = ?`, s.now().UnixMilli(), id)
	if err != nil {
		return fmt.Errorf("marking delivery: %w", err)
	}
	return nil
}

// MarkRetry records a failure and when to try again; failed=true gives up for good.
func (s *Store) MarkRetry(ctx context.Context, id int64, next time.Time, failed bool, msg string) error {
	status := "pending"
	if failed {
		status = "failed"
	}
	if len(msg) > 500 {
		msg = msg[:500]
	}
	_, err := s.wdb.ExecContext(ctx, `UPDATE outbox SET status = ?, attempts = attempts + 1, next_at_ms = ?,
		last_error = ? WHERE id = ?`, status, next.UnixMilli(), strings.ToValidUTF8(msg, "?"), id)
	if err != nil {
		return fmt.Errorf("marking retry: %w", err)
	}
	return nil
}

// FailUnrouted marks every pending delivery whose route is not in routes as failed and returns how many there
// were per route. Such rows were queued for a route since removed from config; no worker will ever send them.
func (s *Store) FailUnrouted(ctx context.Context, routes []string) (map[string]int, error) {
	q := `SELECT route, COUNT(*) FROM outbox WHERE status = 'pending'`
	args := make([]any, 0, len(routes))
	if len(routes) > 0 {
		q += ` AND route NOT IN (?` + strings.Repeat(", ?", len(routes)-1) + `)`
		for _, r := range routes {
			args = append(args, r)
		}
	}
	tx, err := s.wdb.BeginTx(ctx, nil)
	if err != nil {
		return nil, fmt.Errorf("begin: %w", err)
	}
	defer func() { _ = tx.Rollback() }()
	rows, err := tx.QueryContext(ctx, q+` GROUP BY route`, args...)
	if err != nil {
		return nil, fmt.Errorf("finding unrouted deliveries: %w", err)
	}
	out := map[string]int{}
	for rows.Next() {
		var r string
		var n int
		if err := rows.Scan(&r, &n); err != nil {
			_ = rows.Close()
			return nil, fmt.Errorf("scanning unrouted deliveries: %w", err)
		}
		out[r] = n
	}
	if err := rows.Close(); err != nil {
		return nil, fmt.Errorf("closing rows: %w", err)
	}
	upd := strings.Replace(q, `SELECT route, COUNT(*) FROM outbox WHERE`,
		`UPDATE outbox SET status = 'failed', last_error = 'route no longer configured' WHERE`, 1)
	if _, err := tx.ExecContext(ctx, upd, args...); err != nil {
		return nil, fmt.Errorf("failing unrouted deliveries: %w", err)
	}
	if err := tx.Commit(); err != nil {
		return nil, fmt.Errorf("commit: %w", err)
	}
	return out, nil
}

// OutboxCounts returns the number of deliveries per status (metrics, tests).
func (s *Store) OutboxCounts(ctx context.Context) (map[string]int, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT status, COUNT(*) FROM outbox GROUP BY status`)
	if err != nil {
		return nil, fmt.Errorf("counting outbox: %w", err)
	}
	defer func() { _ = rows.Close() }()
	out := map[string]int{}
	for rows.Next() {
		var st string
		var n int
		if err := rows.Scan(&st, &n); err != nil {
			return nil, fmt.Errorf("scanning outbox count: %w", err)
		}
		out[st] = n
	}
	if err := rows.Err(); err != nil {
		return nil, fmt.Errorf("counting outbox: %w", err)
	}
	return out, nil
}
