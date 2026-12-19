// Package api serves alerts_api.v1: incidents, acknowledgements, a live Server-Sent Events stream, health
// and metrics. It reads and writes only this service's own store; nothing here reaches a control system.
package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/pipeline"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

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
}

// Handler returns the routed handler with RED metrics on every route.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	handle := func(pattern string, h http.HandlerFunc) {
		mux.Handle(pattern, s.red(pattern, h))
	}
	handle("GET /incidents", s.list)
	handle("GET /incidents/{id}", s.get)
	handle("POST /incidents/{id}/ack", s.ack)
	handle("GET /stream", s.stream)
	handle("GET /healthz", func(w http.ResponseWriter, _ *http.Request) { writeJSON(w, 200, map[string]string{"status": "ok"}) })
	handle("GET /readyz", s.ready)
	mux.Handle("GET /metrics", s.Metrics.Handler())
	return mux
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

func (s *Server) red(route string, h http.HandlerFunc) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		sw := &statusWriter{ResponseWriter: w, code: http.StatusOK}
		h(sw, r)
		s.Metrics.HTTPRequests.WithLabelValues(route, strconv.Itoa(sw.code)).Inc()
		if route != "GET /stream" { // a stream lasts as long as the client stays
			s.Metrics.HTTPDuration.WithLabelValues(route).Observe(time.Since(start).Seconds())
		}
	})
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, code int, msg string) {
	writeJSON(w, code, map[string]string{"error": msg})
}

func (s *Server) list(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	f := store.Filter{Plant: q.Get("plant"), Status: q.Get("status")}
	switch f.Status {
	case "", store.StatusOpen, store.StatusAcknowledged, store.StatusCleared:
	default:
		writeError(w, http.StatusBadRequest, "status must be open, acknowledged or cleared")
		return
	}
	if l := q.Get("limit"); l != "" {
		n, err := strconv.Atoi(l)
		if err != nil || n < 1 || n > 1000 {
			writeError(w, http.StatusBadRequest, "limit must be 1..1000")
			return
		}
		f.Limit = n
	}
	incs, err := s.Store.List(r.Context(), f)
	if err != nil {
		s.Log.Error("list", "err", err)
		writeError(w, http.StatusInternalServerError, "store error")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"incidents": incs})
}

func (s *Server) get(w http.ResponseWriter, r *http.Request) {
	inc, err := s.Store.Get(r.Context(), r.PathValue("id"))
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "no such incident")
		return
	}
	if err != nil {
		s.Log.Error("get", "err", err)
		writeError(w, http.StatusInternalServerError, "store error")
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
		writeError(w, http.StatusBadRequest, "body must be {operator, note?, verdict?}")
		return
	}
	req.Operator = strings.TrimSpace(req.Operator)
	if req.Operator == "" || len(req.Operator) > 100 || len(req.Note) > 2000 || !verdicts[req.Verdict] {
		writeError(w, http.StatusBadRequest, "operator is required (<=100 chars); note <=2000; verdict real|false_alarm|unsure")
		return
	}
	st, created, err := s.Store.Acknowledge(r.Context(), r.PathValue("id"), req.Operator, req.Note, req.Verdict)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "no such incident")
		return
	}
	if err != nil {
		s.Log.Error("ack", "err", err)
		writeError(w, http.StatusInternalServerError, "store error")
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
		s.Log.Info("acknowledged", "incident", st.Event.IncidentID, "operator", req.Operator, "verdict", v)
	}
	writeJSON(w, code, st)
}

// stream is Server-Sent Events: first the log after Last-Event-ID (or ?after=), then live events. The SSE id is
// the log seq, so a reconnecting client misses nothing and sees nothing twice.
func (s *Server) stream(w http.ResponseWriter, r *http.Request) {
	fl, ok := w.(http.Flusher)
	if !ok {
		writeError(w, http.StatusInternalServerError, "streaming unsupported")
		return
	}
	after := int64(0)
	for _, v := range []string{r.Header.Get("Last-Event-ID"), r.URL.Query().Get("after")} {
		if v == "" {
			continue
		}
		n, err := strconv.ParseInt(v, 10, 64)
		if err != nil || n < 0 {
			writeError(w, http.StatusBadRequest, "Last-Event-ID / after must be a non-negative integer")
			return
		}
		after = n
		break
	}
	sub := s.Hub.Subscribe(1024) // subscribe before reading the backlog so nothing falls in between
	defer s.Hub.Unsubscribe(sub)
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	ctx := r.Context()
	for {
		backlog, err := s.Store.EventsSince(ctx, after, 500)
		if err != nil {
			return
		}
		for _, e := range backlog {
			if writeEvent(w, e) != nil {
				return
			}
			after = e.Seq
		}
		if len(backlog) < 500 {
			break
		}
	}
	fl.Flush()
	hb := time.NewTicker(s.Heartbeat)
	defer hb.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-hb.C:
			if _, err := fmt.Fprint(w, ": keep-alive\n\n"); err != nil {
				return
			}
			fl.Flush()
		case e, ok := <-sub.C:
			if !ok {
				return // too slow: dropped by the hub; the client reconnects with Last-Event-ID
			}
			if e.Seq <= after {
				continue
			}
			if writeEvent(w, e) != nil {
				return
			}
			after = e.Seq
			fl.Flush()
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
