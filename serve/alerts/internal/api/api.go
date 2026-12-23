// Package api serves alerts_api.v1 (contracts/alerts_api/openapi.json): incidents with cursor pagination and
// a compact summary view, acknowledgements, a live Server-Sent Events stream, health and metrics. Errors are
// RFC 9457 problem+json with stable codes. Bearer tokens carry a scope: `read` (an agent can look) or `ack`
// (an operator console can also acknowledge). It reads and writes only this service's own store; nothing here
// reaches a control system.
package api

import (
	"context"
	"crypto/sha256"
	"crypto/subtle"
	_ "embed" // the OpenAPI document served at /openapi.json
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"math"
	"net/http"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/history"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/pipeline"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// OpenAPI is contracts/alerts_api/openapi.json, copied here by `go generate` (a test keeps them identical).
//
//go:generate cp ../../../../contracts/alerts_api/openapi.json openapi.json
//go:embed openapi.json
var OpenAPI []byte

// Scopes. Every scope can read. ack (an operator console) can also acknowledge, give verdicts and resolve;
// annotate (the copilot) can also attach explanations, and nothing else.
const (
	ScopeRead     = "read"
	ScopeAck      = "ack"
	ScopeAnnotate = "annotate"
)

// Token is an API credential. Only its sha256 is configured, never the token itself.
type Token struct {
	Name   string
	SHA256 string // hex
	Scope  string
}

// Verdicts an operator may give when acknowledging.
var verdicts = map[string]bool{"": true, "real": true, "false_alarm": true, "unsure": true}

// Status reports pipeline readiness and each plant's live state.
type Status interface {
	Status() (map[string]string, bool)
	Plants() map[string]pipeline.PlantStatus
	History(plant string) *history.Window
}

// PlantModel is what a plant is scored with: its champion's provenance and line, and its tags.
type PlantModel struct {
	Ref  incident.ModelRef
	Line float64
	Tags []scorer.Normal // every input tag, in frame order
	// TimeZone is the plant's IANA time zone; "" when the config does not say.
	TimeZone string
}

// TagInfo is one tag's entry in the tag dictionary (configs/tags-hai.json).
type TagInfo struct {
	Description string      `json:"description"`
	Unit        *string     `json:"unit"`
	Range       *[2]float64 `json:"range"` // nil when the source gives none
	SameAs      string      `json:"same_as,omitempty"`
}

// Server holds the handlers' dependencies.
type Server struct {
	Store         *store.Store
	Hub           *pipeline.Hub
	Pipeline      Status
	Metrics       *metrics.Metrics
	Log           *slog.Logger
	Info          map[string]any // model provenance shown on /readyz
	Heartbeat     time.Duration  // SSE keep-alive comment interval
	StreamTimeout time.Duration  // how long a write to a stream client may wait before the client is dropped
	Tokens        []Token        // empty: no authentication (only allowed on a loopback address)
	Models        map[string]PlantModel
	TagInfo       map[string]TagInfo // may be empty
	Now           func() time.Time   // nil: time.Now
}

// Handler returns the routed handler with RED metrics on every route.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	handle := func(pattern, scope string, h http.HandlerFunc) {
		mux.Handle(pattern, s.red(pattern, s.auth(scope, h)))
	}
	handle("GET /incidents", ScopeRead, s.list)
	handle("GET /incidents/{id}", ScopeRead, s.get)
	handle("POST /incidents/{id}/ack", ScopeAck, s.action(incident.Acknowledged))
	handle("POST /incidents/{id}/verdict", ScopeAck, s.action(incident.Verdict))
	handle("POST /incidents/{id}/resolve", ScopeAck, s.action(incident.Resolved))
	handle("POST /incidents/{id}/explanations", ScopeAnnotate, s.explain)
	handle("GET /plants", ScopeRead, s.plants)
	handle("GET /plants/{id}/tags", ScopeRead, s.tags)
	handle("GET /plants/{id}/history", ScopeRead, s.history)
	handle("GET /stream", ScopeRead, s.stream)
	handle("GET /healthz", "", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	handle("GET /readyz", "", s.ready)
	handle("GET /openapi.json", "", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write(OpenAPI)
	})
	mux.Handle("GET /metrics", s.Metrics.Handler())
	mux.Handle("/", s.red("not_found", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		problem(w, r, http.StatusNotFound, "route_not_found", "no such endpoint; see /openapi.json")
	})))
	return mux
}

// Problem is an RFC 9457 problem detail with a stable machine-readable code.
type Problem struct {
	Type     string `json:"type"`
	Title    string `json:"title"`
	Status   int    `json:"status"`
	Detail   string `json:"detail"`
	Code     string `json:"code"`
	Instance string `json:"instance"`
}

func problem(w http.ResponseWriter, r *http.Request, status int, code, detail string) {
	w.Header().Set("Content-Type", "application/problem+json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(Problem{
		Type: "urn:grid-copilot:alerts:problem:" + code, Title: http.StatusText(status), Status: status,
		Detail: detail, Code: code, Instance: r.URL.Path,
	})
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

type statusWriter struct {
	http.ResponseWriter
	code int
}

func (w *statusWriter) WriteHeader(code int) {
	w.code = code
	w.ResponseWriter.WriteHeader(code)
}

func (w *statusWriter) Flush() {
	if f, ok := w.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

// Unwrap lets http.ResponseController reach the connection, which the stream's write deadline needs.
func (w *statusWriter) Unwrap() http.ResponseWriter { return w.ResponseWriter }

func (s *Server) red(route string, h http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		sw := &statusWriter{ResponseWriter: w, code: http.StatusOK}
		h.ServeHTTP(sw, r)
		s.Metrics.HTTPRequests.WithLabelValues(route, strconv.Itoa(sw.code)).Inc()
		if route != "GET /stream" { // a stream lasts as long as the client stays
			s.Metrics.HTTPDuration.WithLabelValues(route).Observe(time.Since(start).Seconds())
		}
	})
}

type ctxKey struct{}

// auth checks the bearer token against the configured hashes in constant time. scope "" = public.
func (s *Server) auth(scope string, h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if scope == "" || len(s.Tokens) == 0 {
			h(w, r)
			return
		}
		raw, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		if !ok || raw == "" {
			w.Header().Set("WWW-Authenticate", `Bearer realm="alerts"`)
			problem(w, r, http.StatusUnauthorized, "unauthorized", "send Authorization: Bearer <token>")
			return
		}
		sum := sha256.Sum256([]byte(raw))
		got := hex.EncodeToString(sum[:])
		var match *Token
		for i := range s.Tokens {
			if subtle.ConstantTimeCompare([]byte(got), []byte(strings.ToLower(s.Tokens[i].SHA256))) == 1 {
				match = &s.Tokens[i]
			}
		}
		if match == nil {
			w.Header().Set("WWW-Authenticate", `Bearer realm="alerts", error="invalid_token"`)
			problem(w, r, http.StatusUnauthorized, "unauthorized", "unknown token")
			return
		}
		if scope != ScopeRead && match.Scope != scope {
			problem(w, r, http.StatusForbidden, "forbidden", "this token has scope "+match.Scope+"; this needs "+scope)
			return
		}
		h(w, r.WithContext(context.WithValue(r.Context(), ctxKey{}, match.Name)))
	}
}

func intParam(r *http.Request, name string, lo, hi int64) (int64, bool) {
	v := r.URL.Query().Get(name)
	if v == "" {
		return 0, true
	}
	n, err := strconv.ParseInt(v, 10, 64)
	return n, err == nil && n >= lo && n <= hi
}

func view(r *http.Request) (string, bool) {
	switch v := r.URL.Query().Get("view"); v {
	case "", "full":
		return "full", true
	case "summary":
		return v, true
	default:
		return v, false
	}
}

// ListResponse is GET /incidents. NextCursor is null on the last page.
type ListResponse struct {
	Incidents  any     `json:"incidents"` // []store.Incident or []store.Summary
	NextCursor *string `json:"next_cursor"`
}

func (s *Server) list(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	f := store.Filter{Plant: q.Get("plant"), Status: q.Get("status"), Severity: q.Get("severity"),
		Cursor: q.Get("cursor")}
	switch f.Status {
	case "", store.StatusOpen, store.StatusAcknowledged, store.StatusCleared, store.StatusResolved:
	default:
		problem(w, r, http.StatusBadRequest, "invalid_status", "status must be open, acknowledged, cleared or resolved")
		return
	}
	switch f.Severity {
	case "", incident.Low, incident.High:
	default:
		problem(w, r, http.StatusBadRequest, "invalid_severity", "severity must be low or high")
		return
	}
	limit, ok := intParam(r, "limit", 1, 1000)
	if !ok {
		problem(w, r, http.StatusBadRequest, "invalid_limit", "limit must be an integer in 1..1000")
		return
	}
	since, ok1 := intParam(r, "opened_since_ms", 0, 1<<53)
	until, ok2 := intParam(r, "opened_until_ms", 0, 1<<53)
	if !ok1 || !ok2 {
		problem(w, r, http.StatusBadRequest, "invalid_time", "opened_since_ms / opened_until_ms must be UTC epoch milliseconds")
		return
	}
	v, ok := view(r)
	if !ok {
		problem(w, r, http.StatusBadRequest, "invalid_view", "view must be full or summary")
		return
	}
	f.Limit, f.OpenedSince, f.OpenedUntil = int(limit), since, until
	incs, next, err := s.Store.List(r.Context(), f)
	if errors.Is(err, store.ErrBadCursor) {
		problem(w, r, http.StatusBadRequest, "invalid_cursor", "cursor must be a next_cursor from a previous page")
		return
	}
	if err != nil {
		s.Log.Error("list", "err", err)
		problem(w, r, http.StatusInternalServerError, "store_error", "the incident store could not be read")
		return
	}
	resp := ListResponse{Incidents: incs}
	if v == "summary" {
		sums := make([]store.Summary, 0, len(incs))
		for _, inc := range incs {
			sums = append(sums, inc.Summarise())
		}
		resp.Incidents = sums
	}
	if next != "" {
		resp.NextCursor = &next
	}
	writeJSON(w, http.StatusOK, resp)
}

func (s *Server) get(w http.ResponseWriter, r *http.Request) {
	v, ok := view(r)
	if !ok {
		problem(w, r, http.StatusBadRequest, "invalid_view", "view must be full or summary")
		return
	}
	inc, err := s.Store.Get(r.Context(), r.PathValue("id"))
	if errors.Is(err, store.ErrNotFound) {
		problem(w, r, http.StatusNotFound, "incident_not_found", "no incident has this id")
		return
	}
	if err != nil {
		s.Log.Error("get", "err", err)
		problem(w, r, http.StatusInternalServerError, "store_error", "the incident store could not be read")
		return
	}
	if v == "summary" {
		writeJSON(w, http.StatusOK, inc.Summarise())
		return
	}
	writeJSON(w, http.StatusOK, inc)
}

type actionRequest struct {
	Operator string `json:"operator"`
	Note     string `json:"note"`
	Verdict  string `json:"verdict"`
}

// action handles an operator's acknowledgement, verdict or resolution: 201 when written, 200 with the standing
// event when the request repeats it (see store.Record).
func (s *Server) action(kind incident.Kind) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var req actionRequest
		if !decodeBody(w, r, 8<<10, &req) {
			return
		}
		req.Operator = strings.TrimSpace(req.Operator)
		switch {
		case req.Operator == "" || utf8.RuneCountInString(req.Operator) > 100:
			problem(w, r, http.StatusBadRequest, "invalid_operator", "operator is required, at most 100 characters")
			return
		case utf8.RuneCountInString(req.Note) > 2000:
			problem(w, r, http.StatusBadRequest, "invalid_note", "note is at most 2000 characters")
			return
		case !verdicts[req.Verdict]:
			problem(w, r, http.StatusBadRequest, "invalid_verdict", "verdict must be real, false_alarm or unsure")
			return
		case kind == incident.Verdict && req.Verdict == "":
			problem(w, r, http.StatusBadRequest, "invalid_verdict", "a verdict is required: real, false_alarm or unsure")
			return
		}
		s.record(w, r, store.Action{Kind: kind, Operator: req.Operator, Note: req.Note, Verdict: req.Verdict})
	}
}

type explainRequest struct {
	Explanation json.RawMessage `json:"explanation"`
}

// explain attaches the copilot's explanation. The service stores it as sent; it only checks that it is a JSON
// object naming its schema, so the explanation contract can evolve without this service.
func (s *Server) explain(w http.ResponseWriter, r *http.Request) {
	var req explainRequest
	if !decodeBody(w, r, 32<<10, &req) {
		return
	}
	var head struct {
		Schema string `json:"schema"`
	}
	if len(req.Explanation) == 0 || req.Explanation[0] != '{' || json.Unmarshal(req.Explanation, &head) != nil ||
		head.Schema == "" || len(head.Schema) > 64 {
		problem(w, r, http.StatusBadRequest, "invalid_explanation",
			`explanation must be a JSON object with a "schema" string, e.g. "explanation.v1"`)
		return
	}
	s.record(w, r, store.Action{Kind: incident.Explained, Explanation: req.Explanation})
}

// decodeBody reads a size-capped JSON body with no unknown fields; on failure it answers 400.
func decodeBody(w http.ResponseWriter, r *http.Request, limit int64, v any) bool {
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, limit))
	dec.DisallowUnknownFields()
	if err := dec.Decode(v); err != nil {
		problem(w, r, http.StatusBadRequest, "invalid_body", "body must be JSON as documented in /openapi.json, "+
			"at most "+strconv.FormatInt(limit>>10, 10)+" KiB")
		return false
	}
	return true
}

func (s *Server) record(w http.ResponseWriter, r *http.Request, a store.Action) {
	a.Client, _ = r.Context().Value(ctxKey{}).(string)
	st, created, err := s.Store.Record(r.Context(), r.PathValue("id"), a)
	if errors.Is(err, store.ErrNotFound) {
		problem(w, r, http.StatusNotFound, "incident_not_found", "no incident has this id")
		return
	}
	if errors.Is(err, store.ErrStillActive) {
		problem(w, r, http.StatusConflict, "incident_active",
			"the incident has not cleared; it can be resolved once it clears")
		return
	}
	if errors.Is(err, store.ErrExplanationLimit) {
		problem(w, r, http.StatusConflict, "explanation_limit",
			"this episode already holds "+strconv.Itoa(store.MaxExplanations)+" explanations")
		return
	}
	if err != nil {
		s.Log.Error("record", "kind", a.Kind, "err", err)
		problem(w, r, http.StatusInternalServerError, "store_error", "the event could not be written")
		return
	}
	code := http.StatusOK
	if created {
		code = http.StatusCreated
		s.Hub.Publish(st)
		if a.Verdict != "" || a.Kind == incident.Acknowledged {
			v := a.Verdict
			if v == "" {
				v = "none"
			}
			s.Metrics.Verdicts.WithLabelValues(v).Inc()
		}
		s.Log.Info("api event", "kind", a.Kind, "incident", st.Event.IncidentID, "operator", a.Operator,
			"verdict", a.Verdict, "client", a.Client, "trace_id", st.Event.TraceID)
	}
	writeJSON(w, code, st)
}

// PlantView is one plant in GET /plants.
type PlantView struct {
	ID string `json:"id"`
	pipeline.PlantStatus
	LastFrameAt  *string           `json:"last_frame_at"`    // RFC 3339 UTC; null before the first frame
	LastFrameAge *float64          `json:"last_frame_age_s"` // seconds since it arrived; null before the first frame
	Model        incident.ModelRef `json:"model"`
	Line         float64           `json:"line"`
	TimeZone     *string           `json:"time_zone"` // IANA name; null when not configured
}

func (s *Server) plants(w http.ResponseWriter, _ *http.Request) {
	live := s.Pipeline.Plants()
	now := time.Now()
	if s.Now != nil {
		now = s.Now()
	}
	out := make([]PlantView, 0, len(live))
	for id, st := range live {
		v := PlantView{ID: id, PlantStatus: st}
		if !st.LastFrameAt.IsZero() {
			at := st.LastFrameAt.UTC().Format(time.RFC3339Nano)
			age := math.Max(now.Sub(st.LastFrameAt).Seconds(), 0)
			v.LastFrameAt, v.LastFrameAge = &at, &age
		}
		if m, ok := s.Models[id]; ok {
			v.Model, v.Line = m.Ref, m.Line
			if m.TimeZone != "" {
				v.TimeZone = &m.TimeZone
			}
		}
		out = append(out, v)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	writeJSON(w, http.StatusOK, map[string]any{"plants": out})
}

// TagView is one tag in GET /plants/{id}/tags.
type TagView struct {
	Tag         string      `json:"tag"`
	Process     string      `json:"process"`
	UsedByModel bool        `json:"used_by_model"`
	NormalMean  *float64    `json:"normal_mean"` // training mean (used tags only)
	NormalStd   *float64    `json:"normal_std"`
	Description *string     `json:"description"` // from the tag dictionary; null when it has no entry
	Unit        *string     `json:"unit"`
	Range       *[2]float64 `json:"range"`
	SameAs      string      `json:"same_as,omitempty"`
}

// processes names HAI's four processes by their tag prefix.
var processes = map[string]string{
	"P1": "P1 boiler", "P2": "P2 turbine", "P3": "P3 water treatment", "P4": "P4 HIL power simulation",
}

func (s *Server) tags(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	m, ok := s.Models[id]
	if !ok {
		problem(w, r, http.StatusNotFound, "plant_not_found", "no plant has this id; see GET /plants")
		return
	}
	out := make([]TagView, 0, len(m.Tags))
	for _, t := range m.Tags {
		v := TagView{Tag: t.Tag, UsedByModel: t.Used, Process: "unknown"}
		if prefix, _, ok := strings.Cut(t.Tag, "_"); ok && processes[prefix] != "" {
			v.Process = processes[prefix]
		}
		if t.Used || t.Std > 0 { // a tag no check reads still has a normal level to be shown against
			mean, std := t.Mean, t.Std
			v.NormalMean, v.NormalStd = &mean, &std
		}
		if info, ok := s.TagInfo[t.Tag]; ok {
			desc := info.Description
			v.Description, v.Unit, v.Range, v.SameAs = &desc, info.Unit, info.Range, info.SameAs
		}
		out = append(out, v)
	}
	writeJSON(w, http.StatusOK, map[string]any{"plant": id, "tags": out})
}

// stream is Server-Sent Events of alert.v1 events, read from the log in seq order after Last-Event-ID (or
// ?after=). The hub only says "the log grew", so events committed out of order by different writers are
// still sent in seq order and none is skipped.
func (s *Server) stream(w http.ResponseWriter, r *http.Request) {
	fl, ok := w.(http.Flusher)
	if !ok {
		problem(w, r, http.StatusInternalServerError, "streaming_unsupported", "the connection cannot stream")
		return
	}
	after := int64(0)
	for _, v := range []string{r.Header.Get("Last-Event-ID"), r.URL.Query().Get("after")} {
		if v == "" {
			continue
		}
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 0 {
			problem(w, r, http.StatusBadRequest, "invalid_after", "Last-Event-ID / after must be a non-negative integer seq")
			return
		}
		after = n
		break
	}
	sub := s.Hub.Subscribe() // before reading the log, so nothing committed in between is missed
	defer s.Hub.Unsubscribe(sub)
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	// A client that stops reading is dropped once a write has waited this long; it resumes from Last-Event-ID.
	// Without a deadline the blocked write would hold its goroutine for good, and shutdown for its whole grace period.
	rc := http.NewResponseController(w)
	extend := func() { _ = rc.SetWriteDeadline(time.Now().Add(s.StreamTimeout)) }
	extend()
	// A Node proxy holds the headers back until the first byte of the body, so a quiet plant would leave the
	// console "connecting" until the first keep-alive.
	if _, err := fmt.Fprint(w, ": connected\n\n"); err != nil {
		return
	}
	ctx := r.Context()
	hb := time.NewTicker(s.Heartbeat)
	defer hb.Stop()
	for {
		for {
			evs, err := s.Store.EventsSince(ctx, after, 500)
			if err != nil {
				return
			}
			for _, e := range evs {
				extend()
				if writeEvent(w, e) != nil {
					return
				}
				after = e.Seq
			}
			extend()
			fl.Flush()
			if len(evs) < 500 {
				break
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-hb.C:
			extend()
			if _, err := fmt.Fprint(w, ": keep-alive\n\n"); err != nil {
				return
			}
			fl.Flush()
		case _, ok := <-sub.C:
			if !ok {
				return // shutting down
			}
		}
	}
}

func writeEvent(w http.ResponseWriter, e store.Stored) error {
	b, err := json.Marshal(e.Event)
	if err != nil {
		return fmt.Errorf("encoding event: %w", err)
	}
	if _, err := fmt.Fprintf(w, "id: %d\nevent: %s\ndata: %s\n\n", e.Seq, e.Event.Kind, b); err != nil {
		return fmt.Errorf("writing event: %w", err)
	}
	return nil
}

func (s *Server) ready(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
	defer cancel()
	plants, ok := s.Pipeline.Status()
	body := map[string]any{"plants": plants, "model": s.Info}
	if err := s.Store.Ping(ctx); err != nil {
		ok = false
		body["store"] = "unavailable"
	}
	code := http.StatusOK
	if !ok {
		code = http.StatusServiceUnavailable
	}
	body["ready"] = ok
	writeJSON(w, code, body)
}
