// Package incident turns a per-second score into incidents: debounce, hysteresis, grouping and maintenance
// suppression. It is pure: no clock, no I/O. Time is the frames' own timestamps, so a replay of the same frames
// from the same state produces the same events, which is what makes crash recovery exactly-once.
package incident

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strconv"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
)

// Kind is what happened to an incident.
type Kind string

// Event kinds. The engine writes opened, reopened, escalated and cleared. Operators write acknowledged,
// verdict and resolved through the API, and the copilot writes explained; none of those is ever routed.
const (
	Opened       Kind = "opened"
	Reopened     Kind = "reopened"
	Escalated    Kind = "escalated"
	Cleared      Kind = "cleared"
	Acknowledged Kind = "acknowledged"
	Verdict      Kind = "verdict"   // an operator's (re)assessment: real, false_alarm or unsure; the latest wins
	Resolved     Kind = "resolved"  // an operator closed the incident in this system (not on the plant)
	Explained    Kind = "explained" // the copilot attached an explanation (advisory, scope annotate)
)

// FromEngine reports whether the incident engine writes this kind (the rest come through the API).
func (k Kind) FromEngine() bool {
	return k == Opened || k == Reopened || k == Escalated || k == Cleared
}

// TraceID is the W3C trace id (32 hex) of one event: derived from its unique key (incident, kind, time), so a
// replay after a crash gives the same id and the copilot's logs, webhooks and the log join on it.
func TraceID(incidentID string, kind Kind, ts int64) string {
	h := sha256.Sum256([]byte("trace|" + incidentID + "|" + string(kind) + "|" + strconv.FormatInt(ts, 10)))
	return hex.EncodeToString(h[:16])
}

// Severities.
const (
	Low  = "low"
	High = "high"
)

// Clear reasons.
const (
	ReasonBelowLine = "below_line"
	ReasonStreamGap = "stream_gap"
	// ReasonModelChanged closes an incident left open by a different model or engine config at restart.
	ReasonModelChanged = "model_changed"
)

// Params are the operator-facing knobs. Parity() reproduces Phase 3's raw alarm runs.
type Params struct {
	Line        float64 // alarm line = k x anchor, from the frozen champion
	OpenAfterS  int     // debounce: seconds above the line before an incident opens (>= 1)
	ClearRatio  float64 // hysteresis: the incident stays in alarm while score > ClearRatio x Line (0 < r <= 1)
	ClearAfterS int     // grouping: seconds at or below the clear line before it clears (>= 1)
	HighRatio   float64 // severity is high once the peak reaches HighRatio x Line (>= 1)
	EvidenceS   int     // seconds of score history attached to opened/escalated events (>= 0)
	// MergeGapS groups across a clear: an alarm starting within this many seconds of the last incident's end
	// re-opens that incident (same id, kind "reopened") instead of paging a new one. 0 disables it.
	MergeGapS int
	// HoldOnNaN: a second with no score neither extends nor ends an open incident, nor restarts the debounce of one
	// about to open (a sensor dropout in the middle of an attack must not clear or hide it). Parity mode counts NaN as quiet, as Phase 3 does.
	HoldOnNaN bool
}

// Parity returns the parameters under which incidents are exactly Phase 3's alarm runs.
func Parity(line float64) Params {
	return Params{Line: line, OpenAfterS: 1, ClearRatio: 1, ClearAfterS: 1, HighRatio: 2, EvidenceS: 0}
}

// Validate refuses parameters that would make the engine meaningless.
func (p Params) Validate() error {
	switch {
	case !(p.Line > 0) || math.IsInf(p.Line, 0):
		return fmt.Errorf("line %v must be positive and finite", p.Line)
	case p.OpenAfterS < 1:
		return errors.New("open_after_s must be >= 1")
	case !(p.ClearRatio > 0 && p.ClearRatio <= 1):
		return errors.New("clear_ratio must be in (0, 1]")
	case p.ClearAfterS < 1:
		return errors.New("clear_after_s must be >= 1")
	case !(p.HighRatio >= 1):
		return errors.New("high_ratio must be >= 1")
	case p.EvidenceS < 0 || p.EvidenceS > 3600:
		return errors.New("evidence_s must be in [0, 3600]")
	case p.MergeGapS < 0 || p.MergeGapS > 86400:
		return errors.New("merge_gap_s must be in [0, 86400]")
	}
	return nil
}

// Window is a maintenance window [Start, End) in UTC ms: no incident opens inside it.
type Window struct {
	Start  int64  `json:"start_ts_ms"`
	End    int64  `json:"end_ts_ms"`
	Reason string `json:"reason"`
}

// ModelRef is the provenance stamped on every event: which model and which frozen threshold made it.
type ModelRef struct {
	ArtifactSHA256 string  `json:"artifact_sha256"`
	ParamsSHA256   string  `json:"params_sha256"`
	FrozenRunID    string  `json:"frozen_run_id"`
	DatasetVersion string  `json:"dataset_version"`
	K              float64 `json:"k"`
	Anchor         float64 `json:"anchor"`
}

// Evidence is the score history and the tags that drove the score at the moment of the event.
type Evidence struct {
	FromTS  int64                 `json:"from_ts_ms"`
	Scores  []scorer.NullFloat    `json:"scores"` // one per second from FromTS
	TopTags []scorer.Contribution `json:"top_tags"`
	Checks  []scorer.CheckResult  `json:"checks,omitempty"` // which control checks failed (1.2, ADR 0030)
}

// Event is one state change of one incident: the alert.v1 payload.
type Event struct {
	Schema     string           `json:"schema"`
	IncidentID string           `json:"incident_id"`
	Kind       Kind             `json:"kind"`
	Plant      string           `json:"plant"`
	TS         int64            `json:"ts_ms"`       // frame time of the transition
	StartTS    int64            `json:"start_ts_ms"` // first second above the line
	EndTS      int64            `json:"end_ts_ms,omitempty"`
	Severity   string           `json:"severity"`
	Score      scorer.NullFloat `json:"score"`
	Peak       float64          `json:"peak_score"`
	Line       float64          `json:"line"`
	Reason     string           `json:"reason,omitempty"`
	Operator   string           `json:"operator,omitempty"`
	Note       string           `json:"note,omitempty"`
	Verdict    string           `json:"verdict,omitempty"` // acknowledged, verdict, resolved: real | false_alarm | unsure
	Client     string           `json:"client,omitempty"`  // API events: the name of the token that wrote it
	Evidence   *Evidence        `json:"evidence,omitempty"`
	// Explanation is the copilot's output on an explained event, stored as sent (its own contract).
	Explanation json.RawMessage `json:"explanation,omitempty"`
	Model       ModelRef        `json:"model"`
	TraceID     string          `json:"trace_id"` // derived on decode for 1.0 events, which have none
	// Ingested is the wall time the triggering frame arrived; metrics only, never stored.
	Ingested time.Time `json:"-"`
}

// UnmarshalJSON decodes an event and derives the trace id of a 1.0 event, which was written without one, so
// every event leaving the service (log, stream, webhook) is a valid 1.1 event.
func (e *Event) UnmarshalJSON(b []byte) error {
	type plain Event
	if err := json.Unmarshal(b, (*plain)(e)); err != nil {
		return fmt.Errorf("decoding %s: %w", AlertSchema, err)
	}
	if e.TraceID == "" {
		e.TraceID = TraceID(e.IncidentID, e.Kind, e.TS)
	}
	return nil
}

// AlertSchema is the contract name of Event.
const AlertSchema = "alert.v1"

// Sample is one scored second.
type Sample struct {
	TS     int64
	Score  float64 // smoothed; NaN = no score this second
	Top    []scorer.Contribution
	Checks []scorer.CheckResult
}

// OpenIncident is the incident currently in alarm.
type OpenIncident struct {
	ID          string  `json:"id"`
	StartTS     int64   `json:"start_ts_ms"`
	LastInAlarm int64   `json:"last_in_alarm_ts_ms"`
	Severity    string  `json:"severity"`
	Peak        float64 `json:"peak"`
}

// State is everything the engine remembers; it is checkpointed with the plant's last frame.
type State struct {
	HasLast     bool               `json:"has_last"`
	LastTS      int64              `json:"last_ts_ms"`
	Above       int                `json:"above"`
	FirstAbove  int64              `json:"first_above_ts_ms"`
	SuspectPeak float64            `json:"suspect_peak"`
	Below       int                `json:"below"`
	Open        *OpenIncident      `json:"open,omitempty"`
	Last        *OpenIncident      `json:"last,omitempty"` // the last cleared incident, for merge_gap_s
	History     []scorer.NullFloat `json:"history"`
	HistoryFrom int64              `json:"history_from_ts_ms"`
}

// Engine is one plant's state machine. Not safe for concurrent use: one goroutine owns each plant.
type Engine struct {
	plant   string
	p       Params
	model   ModelRef
	windows []Window
	st      State
}

// New makes an engine in the normal state.
func New(plant string, p Params, model ModelRef, windows []Window) (*Engine, error) {
	if err := p.Validate(); err != nil {
		return nil, err
	}
	for _, w := range windows {
		if w.End <= w.Start {
			return nil, fmt.Errorf("maintenance window %d..%d is empty", w.Start, w.End)
		}
	}
	return &Engine{plant: plant, p: p, model: model, windows: windows}, nil
}

// State returns a deep copy of the state for checkpointing.
func (e *Engine) State() State {
	s := e.st
	s.History = append([]scorer.NullFloat(nil), e.st.History...)
	if e.st.Open != nil {
		o := *e.st.Open
		s.Open = &o
	}
	if e.st.Last != nil {
		l := *e.st.Last
		s.Last = &l
	}
	return s
}

// Restore resumes from a checkpointed state.
func (e *Engine) Restore(s State) {
	e.st = s
	e.st.History = append([]scorer.NullFloat(nil), s.History...)
	if s.Open != nil {
		o := *s.Open
		e.st.Open = &o
	}
	if s.Last != nil {
		l := *s.Last
		e.st.Last = &l
	}
}

// LastTS is the timestamp of the last frame stepped (ok=false before the first).
func (e *Engine) LastTS() (int64, bool) { return e.st.LastTS, e.st.HasLast }

// Suppressed reports whether ts falls in a maintenance window.
func (e *Engine) Suppressed(ts int64) bool {
	for _, w := range e.windows {
		if ts >= w.Start && ts < w.End {
			return true
		}
	}
	return false
}

// ID is the deterministic incident id: plant, first second above the line, and the exact model.
func ID(plant string, startTS int64, m ModelRef) string {
	h := sha256.Sum256([]byte(plant + "|" + strconv.FormatInt(startTS, 10) + "|" + m.ArtifactSHA256 + "|" +
		m.ParamsSHA256))
	return hex.EncodeToString(h[:12])
}

// Step consumes one second. Frames at or before the last one are ignored (duplicates after a restart).
// suppressed is true when the score was above the line inside a maintenance window.
func (e *Engine) Step(s Sample) (events []Event, suppressed bool) {
	st := &e.st
	if st.HasLast && s.TS <= st.LastTS {
		return nil, false
	}
	if st.HasLast && s.TS-st.LastTS != frame.StepMS {
		// A gap ends the track, as in Phase 3: no alarm run spans it.
		if st.Open != nil {
			events = append(events, e.clear(st.LastTS, math.NaN(), ReasonStreamGap))
		}
		st.Above, st.Below = 0, 0
		st.History = st.History[:0]
	}
	e.remember(s)
	above := !math.IsNaN(s.Score) && s.Score > e.p.Line

	if st.Open == nil {
		switch {
		case math.IsNaN(s.Score) && e.p.HoldOnNaN && !e.Suppressed(s.TS) &&
			s.TS-st.FirstAbove < 2*int64(e.p.OpenAfterS)*frame.StepMS:
			// Lost seconds may stretch the debounce to twice its length; a long dropout starts it again, or one
			// second after it would open an incident dated from before it.
		case !above:
			st.Above = 0
		case e.Suppressed(s.TS):
			// Inside a maintenance window nothing counts towards opening: the debounce restarts after it.
			st.Above = 0
			suppressed = true
		default:
			if st.Above == 0 {
				st.FirstAbove, st.SuspectPeak = s.TS, s.Score
			}
			st.Above++
			st.SuspectPeak = max(st.SuspectPeak, s.Score)
			if st.Above >= e.p.OpenAfterS {
				events = append(events, e.open(s))
			}
		}
	} else {
		o := st.Open
		switch {
		case math.IsNaN(s.Score) && e.p.HoldOnNaN:
		case !math.IsNaN(s.Score) && s.Score > e.p.ClearRatio*e.p.Line:
			st.Below = 0
			o.LastInAlarm = s.TS
			o.Peak = max(o.Peak, s.Score)
			if o.Severity == Low && o.Peak >= e.p.HighRatio*e.p.Line {
				o.Severity = High
				events = append(events, e.event(Escalated, s.TS, s.Score, &s))
			}
		default:
			st.Below++
			if st.Below >= e.p.ClearAfterS {
				events = append(events, e.clear(s.TS, s.Score, ReasonBelowLine))
			}
		}
	}
	st.LastTS, st.HasLast = s.TS, true
	return events, suppressed
}

func (e *Engine) remember(s Sample) {
	st := &e.st
	if e.p.EvidenceS == 0 {
		return
	}
	if len(st.History) == 0 {
		st.HistoryFrom = s.TS
	}
	st.History = append(st.History, scorer.NullFloat(s.Score))
	if over := len(st.History) - e.p.EvidenceS; over > 0 {
		st.History = append(st.History[:0], st.History[over:]...)
		st.HistoryFrom += int64(over) * frame.StepMS
	}
}

func (e *Engine) open(s Sample) Event {
	st := &e.st
	sev := Low
	if st.SuspectPeak >= e.p.HighRatio*e.p.Line {
		sev = High
	}
	st.Above, st.Below = 0, 0
	if l := st.Last; l != nil && e.p.MergeGapS > 0 && st.FirstAbove-l.LastInAlarm <= int64(e.p.MergeGapS)*frame.StepMS {
		if l.Severity == High {
			sev = High
		}
		st.Open = &OpenIncident{ID: l.ID, StartTS: l.StartTS, LastInAlarm: s.TS, Severity: sev,
			Peak: max(l.Peak, st.SuspectPeak)}
		st.Last = nil
		return e.event(Reopened, s.TS, s.Score, &s)
	}
	st.Open = &OpenIncident{
		ID: ID(e.plant, st.FirstAbove, e.model), StartTS: st.FirstAbove, LastInAlarm: s.TS, Severity: sev,
		Peak: st.SuspectPeak,
	}
	return e.event(Opened, s.TS, s.Score, &s)
}

// Retire closes an open incident because the engine is being replaced (model or config change at restart),
// and forgets the grouping memory. It returns the cleared event, if any.
func (e *Engine) Retire() []Event {
	st := &e.st
	var out []Event
	if st.Open != nil {
		out = append(out, e.clear(st.LastTS, math.NaN(), ReasonModelChanged))
	}
	st.Last = nil
	return out
}

func (e *Engine) clear(ts int64, score float64, reason string) Event {
	ev := e.event(Cleared, ts, score, nil)
	ev.EndTS, ev.Reason = e.st.Open.LastInAlarm, reason
	e.st.Last, e.st.Open, e.st.Below = e.st.Open, nil, 0
	return ev
}

func (e *Engine) event(kind Kind, ts int64, score float64, s *Sample) Event {
	o := e.st.Open
	ev := Event{
		Schema: AlertSchema, IncidentID: o.ID, Kind: kind, Plant: e.plant, TS: ts, StartTS: o.StartTS,
		Severity: o.Severity, Score: scorer.NullFloat(score), Peak: o.Peak, Line: e.p.Line, Model: e.model,
		TraceID: TraceID(o.ID, kind, ts),
	}
	if s != nil && (e.p.EvidenceS > 0 || len(s.Top) > 0) {
		ev.Evidence = &Evidence{
			FromTS: e.st.HistoryFrom, Scores: append([]scorer.NullFloat(nil), e.st.History...), TopTags: s.Top,
			Checks: s.Checks,
		}
	}
	return ev
}
