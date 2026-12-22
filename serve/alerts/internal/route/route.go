// Package route delivers incident events to people: pager, ticketing or chat webhooks. Deliveries come from
// the store's outbox, so a delivery queued before a crash is still sent after it. Every request carries an
// Idempotency-Key that is stable across retries and restarts, so a receiver that honours it pages once.
package route

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"math/rand/v2"
	"net/http"
	"slices"
	"sync"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// Route is one destination and the rule for what goes to it.
type Route struct {
	Name        string          `json:"name"`
	URL         string          `json:"url"`
	Severities  []string        `json:"severities"` // e.g. ["high"] for the pager
	Kinds       []incident.Kind `json:"kinds"`      // default: opened, reopened, escalated
	Timeout     time.Duration   `json:"-"`
	MaxAttempts int             `json:"max_attempts"`
}

// Matches reports whether an event goes to this route.
func (r Route) Matches(e incident.Event) bool {
	kinds := r.Kinds
	if len(kinds) == 0 {
		kinds = []incident.Kind{incident.Opened, incident.Reopened, incident.Escalated}
	}
	return slices.Contains(r.Severities, e.Severity) && slices.Contains(kinds, e.Kind)
}

// RoutesFor builds the store's routing rule from the configured routes.
func RoutesFor(routes []Route) store.RouteFor {
	return func(e incident.Event) []string {
		var out []string
		for _, r := range routes {
			if r.Matches(e) {
				out = append(out, r.Name)
			}
		}
		return out
	}
}

// Outbox is the part of the store the router needs.
type Outbox interface {
	DueDeliveries(ctx context.Context, route string, limit int) ([]store.Delivery, error)
	MarkDelivered(ctx context.Context, id int64) error
	MarkRetry(ctx context.Context, id int64, next time.Time, failed bool, msg string) error
	FailUnrouted(ctx context.Context, routes []string) (map[string]int, error)
}

// Metrics is what the router reports.
type Metrics interface {
	Delivery(route, outcome string)
}

// Router sends due outbox deliveries, one worker per route so a route that is down (and waiting out its
// timeouts) never delays another route's pages. Failed attempts back off exponentially with jitter.
type Router struct {
	Outbox   Outbox
	Routes   map[string]Route
	Client   *http.Client
	Log      *slog.Logger
	Metrics  Metrics
	Now      func() time.Time
	Rand     *rand.Rand // jitter; used under mu
	BaseWait time.Duration
	MaxWait  time.Duration
	Poll     time.Duration // outbox poll interval when nobody wakes the router
	Wake     <-chan struct{}

	mu sync.Mutex
}

// NewClient is the webhook client. It does not follow redirects: Go would repeat the POST as a GET without a body, and
// the 200 to that would mark an alarm delivered that nobody received. A 3xx counts as a failed attempt instead.
func NewClient() *http.Client {
	return &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
}

// Run sends deliveries until ctx ends.
func (r *Router) Run(ctx context.Context) {
	names := make([]string, 0, len(r.Routes))
	for name := range r.Routes {
		names = append(names, name)
	}
	orphans, err := r.Outbox.FailUnrouted(ctx, names)
	for attempt := 1; err != nil; attempt++ { // a busy store at start must not leave the service without a pager
		r.Log.Error("router start, will retry", "err", err)
		select {
		case <-ctx.Done():
			return
		case <-time.After(r.backoff(attempt)):
		}
		orphans, err = r.Outbox.FailUnrouted(ctx, names)
	}
	for route, n := range orphans {
		r.Log.Warn("failing deliveries for a route no longer configured", "route", route, "deliveries", n)
		for range n {
			r.Metrics.Delivery(route, "unknown_route")
		}
	}
	wakes := make([]chan struct{}, 0, len(r.Routes))
	var wg sync.WaitGroup
	for name := range r.Routes {
		w := make(chan struct{}, 1)
		wakes = append(wakes, w)
		wg.Go(func() { r.worker(ctx, name, w) })
	}
	for {
		select {
		case <-ctx.Done():
			wg.Wait()
			return
		case <-r.Wake:
			for _, w := range wakes {
				select {
				case w <- struct{}{}:
				default:
				}
			}
		}
	}
}

func (r *Router) worker(ctx context.Context, route string, wake <-chan struct{}) {
	t := time.NewTicker(r.Poll)
	defer t.Stop()
	for {
		if err := r.drain(ctx, route); err != nil && ctx.Err() == nil {
			r.Log.Error("outbox", "route", route, "err", err)
		}
		select {
		case <-ctx.Done():
			return
		case <-t.C:
		case <-wake:
		}
	}
}

func (r *Router) drain(ctx context.Context, route string) error {
	for {
		due, err := r.Outbox.DueDeliveries(ctx, route, 50)
		if err != nil {
			return fmt.Errorf("reading outbox: %w", err)
		}
		if len(due) == 0 {
			return nil
		}
		for _, d := range due {
			if ctx.Err() != nil {
				return nil
			}
			if err := r.deliver(ctx, d); err != nil {
				return err
			}
		}
	}
}

func (r *Router) deliver(ctx context.Context, d store.Delivery) error {
	rt := r.Routes[d.Route] // workers exist only for configured routes; Run failed the others at start
	err := r.send(ctx, rt, d)
	if err == nil {
		r.Metrics.Delivery(rt.Name, "delivered")
		return r.Outbox.MarkDelivered(ctx, d.ID)
	}
	if ctx.Err() != nil {
		return nil // shutting down: the row stays pending and is resent, same key, after restart
	}
	attempt := d.Attempts + 1
	failed := rt.MaxAttempts > 0 && attempt >= rt.MaxAttempts
	next := r.Now().Add(r.backoff(attempt))
	if failed {
		r.Metrics.Delivery(rt.Name, "failed")
		r.Log.Error("delivery failed for good", "route", rt.Name, "key", d.IdempotencyKey, "attempts", attempt,
			"err", err)
	} else {
		r.Metrics.Delivery(rt.Name, "retry")
		r.Log.Warn("delivery failed, will retry", "route", rt.Name, "key", d.IdempotencyKey, "attempt", attempt,
			"err", err)
	}
	return r.Outbox.MarkRetry(ctx, d.ID, next, failed, err.Error())
}

// backoff is BaseWait x 2^(attempt-1), capped at MaxWait, with jitter in [d/2, d]; never below 1 ms, so a
// misconfigured zero can not turn the retry loop into a hot loop.
func (r *Router) backoff(attempt int) time.Duration {
	d := r.BaseWait << min(attempt-1, 20)
	if d <= 0 || d > r.MaxWait {
		d = r.MaxWait
	}
	d = max(d, 2*time.Millisecond)
	half := d / 2
	r.mu.Lock()
	defer r.mu.Unlock()
	return half + time.Duration(r.Rand.Int64N(int64(half)+1))
}

func (r *Router) send(ctx context.Context, rt Route, d store.Delivery) error {
	body, err := json.Marshal(d.Event)
	if err != nil {
		return fmt.Errorf("encoding event: %w", err)
	}
	ctx, cancel := context.WithTimeout(ctx, rt.Timeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, rt.URL, bytes.NewReader(body))
	if err != nil {
		return fmt.Errorf("building request: %w", err)
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Idempotency-Key", d.IdempotencyKey)
	if len(d.Event.TraceID) == 32 { // W3C trace context: the receiver's trace joins the alert's
		span := sha256.Sum256([]byte(d.IdempotencyKey))
		req.Header.Set("Traceparent", "00-"+d.Event.TraceID+"-"+hex.EncodeToString(span[:8])+"-01")
	}
	resp, err := r.Client.Do(req)
	if err != nil {
		return fmt.Errorf("posting to %s: %w", rt.Name, err)
	}
	defer func() { _ = resp.Body.Close() }()
	_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 64<<10))
	if resp.StatusCode < 200 || resp.StatusCode > 299 {
		return fmt.Errorf("%s answered %d", rt.Name, resp.StatusCode)
	}
	return nil
}
