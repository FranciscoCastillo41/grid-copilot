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
	"net/http"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/pipeline"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// OpenAPI is contracts/alerts_api/openapi.json, copied here by `go generate` (a test keeps them identical).
//
//go:generate cp ../../../../contracts/alerts_api/openapi.json openapi.json
//go:embed openapi.json
var OpenAPI []byte

// Scopes. ack includes read.
const (
	ScopeRead = "read"
	ScopeAck  = "ack"
)

// Token is an API credential. Only its sha256 is configured, never the token itself.
type Token struct {
	Name   string
	SHA256 string // hex
	Scope  string
}

// Verdicts an operator may give when acknowledging.
var verdicts = map[string]bool{"": true, "real": true, "false_alarm": true, "unsure": true}

// Status reports pipeline readiness.
type Status interface {
	Status() (map[string]string, bool)
}

// Server holds the handlers' dependencies.
type Server struct {
	Store     *store.Store
	Hub       *pipeline.Hub
	Pipeline  Status
	Metrics   *metrics.Metrics
	Log       *slog.Logger
	Info      map[string]any // model provenance shown on /readyz
	Heartbeat time.Duration  // SSE keep-alive comment interval
	Tokens    []Token        // empty: no authentication (only allowed on a loopback address)
}

// Handler returns the routed handler with RED metrics on every route.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	handle := func(pattern, scope string, h http.HandlerFunc) {
		mux.Handle(pattern, s.red(pattern, s.auth(scope, h)))
	}
	handle("GET /incidents", ScopeRead, s.list)
	handle("GET /incidents/{id}", ScopeRead, s.get)
	handle("POST /incidents/{id}/ack", ScopeAck, s.ack)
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
		if scope == ScopeAck && match.Scope != ScopeAck {
			problem(w, r, http.StatusForbidden, "forbidden", "this token has scope "+match.Scope+"; acknowledging needs ack")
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
	case "", store.StatusOpen, store.StatusAcknowledged, store.StatusCleared:
	default:
		problem(w, r, http.StatusBadRequest, "invalid_status", "status must be open, acknowledged or cleared")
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

type ackRequest struct {
	Operator string `json:"operator"`
	Note     string `json:"note"`
	Verdict  string `json:"verdict"`
}

func (s *Server) ack(w http.ResponseWriter, r *http.Request) {
	var req ackRequest
	dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 8<<10))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&req); err != nil {
		problem(w, r, http.StatusBadRequest, "invalid_body", "body must be JSON {operator, note?, verdict?}")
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
	}
	st, created, err := s.Store.Acknowledge(r.Context(), r.PathValue("id"), req.Operator, req.Note, req.Verdict)
	if errors.Is(err, store.ErrNotFound) {
		problem(w, r, http.StatusNotFound, "incident_not_found", "no incident has this id")
		return
	}
	if err != nil {
		s.Log.Error("ack", "err", err)
		problem(w, r, http.StatusInternalServerError, "store_error", "the acknowledgement could not be written")
		return
	}
	code := http.StatusOK
	if created {
		code = http.StatusCreated
		s.Hub.Publish(st)
		v := req.Verdict
		if v == "" {
			v = "none"
		}
		s.Metrics.Verdicts.WithLabelValues(v).Inc()
		token, _ := r.Context().Value(ctxKey{}).(string)
		s.Log.Info("acknowledged", "incident", st.Event.IncidentID, "operator", req.Operator, "verdict", v,
			"token", token)
	}
	writeJSON(w, code, st)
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
				if writeEvent(w, e) != nil {
					return
				}
				after = e.Seq
			}
			fl.Flush()
			if len(evs) < 500 {
				break
			}
		}
		select {
		case <-ctx.Done():
			return
		case <-hb.C:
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
