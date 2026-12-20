package route

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"math/rand/v2"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

type countMetrics struct {
	mu sync.Mutex
	n  map[string]int
}

func (m *countMetrics) Delivery(route, outcome string) {
	m.mu.Lock()
	defer m.mu.Unlock()
	m.n[route+":"+outcome]++
}

func (m *countMetrics) get(k string) int {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.n[k]
}

func TestRoutingRules(t *testing.T) {
	pager := Route{Name: "pager", Severities: []string{incident.High}}
	ticket := Route{Name: "ticket", Severities: []string{incident.Low, incident.High},
		Kinds: []incident.Kind{incident.Opened, incident.Cleared}}
	rf := RoutesFor([]Route{pager, ticket})
	cases := []struct {
		sev  string
		kind incident.Kind
		want []string
	}{
		{incident.Low, incident.Opened, []string{"ticket"}},
		{incident.High, incident.Opened, []string{"pager", "ticket"}},
		{incident.High, incident.Escalated, []string{"pager"}},
		{incident.High, incident.Cleared, []string{"ticket"}},
		{incident.Low, incident.Escalated, nil},
	}
	for _, c := range cases {
		got := rf(incident.Event{Severity: c.sev, Kind: c.kind})
		if len(got) != len(c.want) {
			t.Errorf("%s/%s: got %v want %v", c.sev, c.kind, got, c.want)
			continue
		}
		for i := range got {
			if got[i] != c.want[i] {
				t.Errorf("%s/%s: got %v want %v", c.sev, c.kind, got, c.want)
			}
		}
	}
}

// TestRetryThenDeliverOnce: the receiver fails twice, then succeeds. The router retries with the same
// Idempotency-Key and stops after the first 2xx.
func TestRetryThenDeliverOnce(t *testing.T) {
	var calls atomic.Int32
	keys := make(chan string, 10)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		keys <- r.Header.Get("Idempotency-Key")
		if calls.Add(1) <= 2 {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		w.WriteHeader(http.StatusAccepted)
	}))
	defer srv.Close()

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	rt := Route{Name: "pager", URL: srv.URL, Severities: []string{incident.High}, Timeout: time.Second, MaxAttempts: 5}
	ev := incident.Event{Schema: incident.AlertSchema, IncidentID: "i1", Kind: incident.Opened, Plant: "p",
		TS: 1000, Severity: incident.High}
	if _, err := st.Apply(ctx, []store.Commit{{Events: []incident.Event{ev}}}, RoutesFor([]Route{rt})); err != nil {
		t.Fatal(err)
	}
	m := &countMetrics{n: map[string]int{}}
	r := &Router{
		Outbox: st, Routes: map[string]Route{"pager": rt}, Client: srv.Client(), Metrics: m, Now: time.Now,
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Rand: rand.New(rand.NewPCG(1, 2)), //nolint:gosec // jitter
		BaseWait: 5 * time.Millisecond, MaxWait: 20 * time.Millisecond, Poll: 5 * time.Millisecond,
	}
	done := make(chan error, 1)
	go func() { done <- r.Run(ctx) }()
	deadline := time.After(5 * time.Second)
	for m.get("pager:delivered") == 0 {
		select {
		case <-deadline:
			t.Fatal("never delivered")
		case <-time.After(5 * time.Millisecond):
		}
	}
	time.Sleep(50 * time.Millisecond) // a few more polls: nothing else may be sent
	cancel()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	close(keys)
	n := 0
	for k := range keys {
		n++
		if k != "i1:opened:1000:pager" {
			t.Errorf("key %q", k)
		}
	}
	if n != 3 || m.get("pager:retry") != 2 {
		t.Fatalf("%d requests, %d retries; want 3 and 2", n, m.get("pager:retry"))
	}
}

func TestGiveUpAfterMaxAttempts(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusInternalServerError)
	}))
	defer srv.Close()
	ctx := context.Background()
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	rt := Route{Name: "pager", URL: srv.URL, Severities: []string{incident.High}, Timeout: time.Second, MaxAttempts: 2}
	ev := incident.Event{IncidentID: "i1", Kind: incident.Opened, TS: 1, Severity: incident.High}
	if _, err := st.Apply(ctx, []store.Commit{{Events: []incident.Event{ev}}}, RoutesFor([]Route{rt})); err != nil {
		t.Fatal(err)
	}
	m := &countMetrics{n: map[string]int{}}
	r := &Router{
		Outbox: st, Routes: map[string]Route{"pager": rt}, Client: srv.Client(), Metrics: m, Now: time.Now,
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Rand: rand.New(rand.NewPCG(1, 2)), //nolint:gosec // jitter
		BaseWait: time.Millisecond, MaxWait: time.Millisecond, Poll: time.Millisecond,
	}
	for range 50 {
		if err := r.drain(ctx, "pager"); err != nil {
			t.Fatal(err)
		}
		time.Sleep(2 * time.Millisecond)
	}
	counts, _ := st.OutboxCounts(ctx)
	if counts["failed"] != 1 || m.get("pager:failed") != 1 {
		t.Fatalf("counts %v metrics %v", counts, m.n)
	}
}

// TestSlowRouteDoesNotBlockOthers: one receiver hangs until its timeout; the other route still delivers at once.
func TestSlowRouteDoesNotBlockOthers(t *testing.T) {
	release := make(chan struct{})
	slow := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		select {
		case <-release:
		case <-r.Context().Done():
		}
		w.WriteHeader(http.StatusAccepted)
	}))
	defer slow.Close()
	defer close(release)
	fast := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, _ = io.Copy(io.Discard, r.Body)
		w.WriteHeader(http.StatusAccepted)
	}))
	defer fast.Close()

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	pager := Route{Name: "pager", URL: slow.URL, Severities: []string{incident.High}, Timeout: 10 * time.Second, MaxAttempts: 2}
	ticket := Route{Name: "ticket", URL: fast.URL, Severities: []string{incident.High}, Timeout: time.Second, MaxAttempts: 2}
	var evs []incident.Event
	for i := range 5 {
		evs = append(evs, incident.Event{Schema: incident.AlertSchema, IncidentID: fmt.Sprintf("i%d", i),
			Kind: incident.Opened, Plant: "p", TS: int64(1000 * (i + 1)), Severity: incident.High})
	}
	if _, err := st.Apply(ctx, []store.Commit{{Events: evs}}, RoutesFor([]Route{pager, ticket})); err != nil {
		t.Fatal(err)
	}
	m := &countMetrics{n: map[string]int{}}
	r := &Router{
		Outbox: st, Routes: map[string]Route{"pager": pager, "ticket": ticket}, Client: &http.Client{}, Metrics: m,
		Now: time.Now, Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Rand: rand.New(rand.NewPCG(1, 2)), //nolint:gosec // jitter
		BaseWait: 5 * time.Millisecond, MaxWait: 20 * time.Millisecond, Poll: 5 * time.Millisecond,
	}
	done := make(chan error, 1)
	go func() { done <- r.Run(ctx) }()
	deadline := time.After(3 * time.Second)
	for m.get("ticket:delivered") < len(evs) {
		select {
		case <-deadline:
			t.Fatalf("ticket blocked behind the hung pager: %d of %d delivered", m.get("ticket:delivered"), len(evs))
		case <-time.After(5 * time.Millisecond):
		}
	}
	if m.get("pager:delivered") != 0 {
		t.Fatal("pager should still be hung")
	}
	cancel()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
}

// TestRemovedRouteIsFailedAtStart: deliveries queued for a route that is no longer configured are marked
// failed when the router starts, instead of staying pending forever.
func TestRemovedRouteIsFailedAtStart(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	old := Route{Name: "old", URL: "http://127.0.0.1:1", Severities: []string{incident.High}, Timeout: time.Second, MaxAttempts: 2}
	ev := incident.Event{Schema: incident.AlertSchema, IncidentID: "i1", Kind: incident.Opened, Plant: "p",
		TS: 1000, Severity: incident.High}
	if _, err := st.Apply(ctx, []store.Commit{{Events: []incident.Event{ev}}}, RoutesFor([]Route{old})); err != nil {
		t.Fatal(err)
	}
	m := &countMetrics{n: map[string]int{}}
	r := &Router{
		Outbox: st, Routes: map[string]Route{}, Client: &http.Client{}, Metrics: m, Now: time.Now,
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Rand: rand.New(rand.NewPCG(1, 2)), //nolint:gosec // jitter
		BaseWait: 5 * time.Millisecond, MaxWait: 20 * time.Millisecond, Poll: 5 * time.Millisecond,
	}
	done := make(chan error, 1)
	go func() { done <- r.Run(ctx) }()
	time.Sleep(30 * time.Millisecond)
	cancel()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	counts, err := st.OutboxCounts(context.Background())
	if err != nil || counts["failed"] != 1 || counts["pending"] != 0 || m.get("old:unknown_route") != 1 {
		t.Fatalf("outbox %v, metric %d, err %v", counts, m.get("old:unknown_route"), err)
	}
}
