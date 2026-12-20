package pipeline

import (
	"sync"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// Hub tells live stream clients that the log has grown. It carries no events: each client then reads the log
// after its own last seq, in seq order. Events committed by different writers (the pipeline, an operator's
// ack) can reach the hub out of order; reading the log instead means a client never skips one. Wake-ups
// coalesce, so a slow client costs nothing and never blocks the pipeline.
type Hub struct {
	mu        sync.Mutex
	subs      map[*Sub]struct{}
	observers []func([]store.Stored)
	onCount   func(int)
}

// Sub is one client; C receives a wake-up whenever new events may be in the log.
type Sub struct {
	C chan struct{}
}

// NewHub makes a hub; onCount (subscriber gauge) may be nil.
func NewHub(onCount func(int)) *Hub {
	if onCount == nil {
		onCount = func(int) {}
	}
	return &Hub{subs: map[*Sub]struct{}{}, onCount: onCount}
}

// Observe registers an in-process callback that receives every published batch (latency tests, metrics).
// It runs on the publisher's goroutine and must be fast.
func (h *Hub) Observe(fn func([]store.Stored)) {
	h.mu.Lock()
	defer h.mu.Unlock()
	h.observers = append(h.observers, fn)
}

// Subscribe adds a client.
func (h *Hub) Subscribe() *Sub {
	s := &Sub{C: make(chan struct{}, 1)}
	h.mu.Lock()
	defer h.mu.Unlock()
	h.subs[s] = struct{}{}
	h.onCount(len(h.subs))
	return s
}

// Unsubscribe removes a client (idempotent).
func (h *Hub) Unsubscribe(s *Sub) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if _, ok := h.subs[s]; ok {
		delete(h.subs, s)
		h.onCount(len(h.subs))
	}
}

// Publish wakes every client without blocking and hands the batch to observers.
func (h *Hub) Publish(evs ...store.Stored) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for _, fn := range h.observers {
		fn(evs)
	}
	for s := range h.subs {
		select {
		case s.C <- struct{}{}:
		default: // already has a pending wake-up
		}
	}
}

// Close wakes every client one last time and drops them all (shutdown).
func (h *Hub) Close() {
	h.mu.Lock()
	defer h.mu.Unlock()
	for s := range h.subs {
		close(s.C)
		delete(h.subs, s)
	}
	h.onCount(0)
}
