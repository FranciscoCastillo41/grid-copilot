package pipeline

import (
	"sync"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// Hub fans committed events out to live stream clients. A client that cannot keep up is disconnected rather
// than allowed to block the pipeline or grow a queue; it reconnects with Last-Event-ID and resumes from the log.
type Hub struct {
	mu      sync.Mutex
	subs    map[*Sub]struct{}
	onDrop  func()
	onCount func(int)
}

// Sub is one client. C is closed when the hub drops it or the client unsubscribes.
type Sub struct {
	C      chan store.Stored
	closed bool
}

// NewHub makes a hub; onDrop and onCount feed metrics and may be nil.
func NewHub(onDrop func(), onCount func(int)) *Hub {
	if onDrop == nil {
		onDrop = func() {}
	}
	if onCount == nil {
		onCount = func(int) {}
	}
	return &Hub{subs: map[*Sub]struct{}{}, onDrop: onDrop, onCount: onCount}
}

// Subscribe adds a client with a buffer of `buf` events.
func (h *Hub) Subscribe(buf int) *Sub {
	s := &Sub{C: make(chan store.Stored, buf)}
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
	h.remove(s)
}

func (h *Hub) remove(s *Sub) {
	if _, ok := h.subs[s]; !ok {
		return
	}
	delete(h.subs, s)
	if !s.closed {
		s.closed = true
		close(s.C)
	}
	h.onCount(len(h.subs))
}

// Publish sends to every client without blocking.
func (h *Hub) Publish(evs ...store.Stored) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for s := range h.subs {
		for _, e := range evs {
			select {
			case s.C <- e:
			default:
				h.remove(s)
				h.onDrop()
			}
			if s.closed {
				break
			}
		}
	}
}
