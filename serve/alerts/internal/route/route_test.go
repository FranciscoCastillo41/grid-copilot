package route

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"math/rand/v2"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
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
		{incident.High, incident.Reopened, []string{"pager"}},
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
	done := make(chan struct{})
	go func() { defer close(done); r.Run(ctx) }()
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
	<-done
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
	done := make(chan struct{})
	go func() { defer close(done); r.Run(ctx) }()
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
	<-done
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
	done := make(chan struct{})
	go func() { defer close(done); r.Run(ctx) }()
	for deadline := time.Now().Add(5 * time.Second); m.get("old:unknown_route") == 0 && time.Now().Before(deadline); {
		time.Sleep(time.Millisecond)
	}
	cancel()
	<-done
	counts, err := st.OutboxCounts(context.Background())
	if err != nil || counts["failed"] != 1 || counts["pending"] != 0 || m.get("old:unknown_route") != 1 {
		t.Fatalf("outbox %v, metric %d, err %v", counts, m.get("old:unknown_route"), err)
	}
}

// oneRow is an outbox that records what became of one delivery.
type oneRow struct {
	delivered, retried, failed int
	startErrs                  int // how many times FailUnrouted fails before it works
	due                        []store.Delivery
}

func (o *oneRow) DueDeliveries(context.Context, string, int) ([]store.Delivery, error) {
	due := o.due
	o.due = nil
	return due, nil
}

func (o *oneRow) MarkDelivered(context.Context, int64) error { o.delivered++; return nil }

func (o *oneRow) MarkRetry(_ context.Context, _ int64, _ time.Time, failed bool, _ string) error {
	o.retried++
	if failed {
		o.failed++
	}
	return nil
}

func (o *oneRow) FailUnrouted(context.Context, []string) (map[string]int, error) {
	if o.startErrs > 0 {
		o.startErrs--
		return nil, errors.New("database is locked")
	}
	return nil, nil
}

func routerTo(url string, o Outbox, timeout time.Duration) *Router {
	return &Router{
		Outbox: o, Routes: map[string]Route{"pager": {Name: "pager", URL: url, Timeout: timeout, MaxAttempts: 2}},
		Client: NewClient(), Metrics: &countMetrics{n: map[string]int{}}, Now: time.Now,
		Log: slog.New(slog.NewTextHandler(io.Discard, nil)), Rand: rand.New(rand.NewPCG(1, 2)), //nolint:gosec // jitter
		BaseWait: time.Millisecond, MaxWait: time.Millisecond, Poll: time.Millisecond,
	}
}

// TestOnlyA2xxIsDelivered: a wrong URL, a revoked token, a redirect or a receiver that hangs must never lose an alarm
// by counting as delivered.
func TestOnlyA2xxIsDelivered(t *testing.T) {
	cases := []struct {
		name                       string
		code, attempts             int
		delivered, retried, failed int
	}{
		{name: "accepted", code: 202, delivered: 1},
		{name: "moved", code: 301, retried: 1},
		{name: "not found", code: 404, retried: 1},
		{name: "server error, last attempt", code: 500, attempts: 1, retried: 1, failed: 1},
		{name: "no answer", code: 0, retried: 1},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			release := make(chan struct{})
			var requests atomic.Int32
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				requests.Add(1)
				_, _ = io.Copy(io.Discard, r.Body)
				if r.URL.Path == "/new" { // where a followed redirect would land
					return
				}
				if c.code == 0 {
					<-release
					return
				}
				w.Header().Set("Location", "/new")
				w.WriteHeader(c.code)
			}))
			defer srv.Close()
			defer close(release)
			timeout := 5 * time.Second
			if c.code == 0 {
				timeout = 50 * time.Millisecond
			}
			o := &oneRow{}
			d := store.Delivery{ID: 1, Route: "pager", IdempotencyKey: "k", Attempts: c.attempts}
			if err := routerTo(srv.URL, o, timeout).deliver(context.Background(), d); err != nil {
				t.Fatal(err)
			}
			if o.delivered != c.delivered || o.retried != c.retried || o.failed != c.failed || requests.Load() != 1 {
				t.Fatalf("delivered %d retried %d failed %d, %d requests", o.delivered, o.retried, o.failed, requests.Load())
			}
		})
	}
}

// TestRouterSurvivesABusyStoreAtStart: a store locked at start-up (a backup, say) delays the pager; it does not
// switch it off for as long as the service runs.
func TestRouterSurvivesABusyStoreAtStart(t *testing.T) {
	got := make(chan string, 1)
	srv := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		got <- r.Header.Get("Traceparent")
	}))
	defer srv.Close()
	o := &oneRow{startErrs: 2, due: []store.Delivery{{ID: 1, Route: "pager", IdempotencyKey: "k",
		Event: incident.Event{TraceID: "0123456789abcdef0123456789abcdef"}}}}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { defer close(done); routerTo(srv.URL, o, time.Second).Run(ctx) }()
	select {
	case tp := <-got:
		if len(tp) != 55 || !strings.HasPrefix(tp, "00-0123456789abcdef0123456789abcdef-") {
			t.Errorf("traceparent %q", tp)
		}
	case <-time.After(5 * time.Second):
		t.Error("nothing was delivered after the store came back")
	}
	cancel()
	<-done
}

func TestBackoffGrowsToItsCap(t *testing.T) {
	r := &Router{BaseWait: time.Second, MaxWait: time.Minute, Rand: rand.New(rand.NewPCG(1, 2))} //nolint:gosec // jitter
	for _, c := range []struct {
		attempt int
		lo, hi  time.Duration
	}{{1, 500 * time.Millisecond, time.Second}, {4, 4 * time.Second, 8 * time.Second}, {12, 30 * time.Second, time.Minute}} {
		if d := r.backoff(c.attempt); d < c.lo || d > c.hi {
			t.Errorf("attempt %d waits %v, want %v to %v", c.attempt, d, c.lo, c.hi)
		}
	}
}
