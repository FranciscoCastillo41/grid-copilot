package pipeline

import (
	"context"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
	"github.com/prometheus/client_golang/prometheus/testutil"
)

func TestHubDropsSlowClient(t *testing.T) {
	dropped := 0
	h := NewHub(func() { dropped++ }, nil)
	slow := h.Subscribe(1)
	fast := h.Subscribe(10)
	h.Publish(store.Stored{Seq: 1}, store.Stored{Seq: 2})
	if dropped != 1 {
		t.Fatalf("dropped %d", dropped)
	}
	if _, ok := <-slow.C; !ok {
		t.Fatal("slow client lost the event it had room for")
	}
	if _, ok := <-slow.C; ok {
		t.Fatal("slow client not closed")
	}
	if len(fast.C) != 2 {
		t.Fatalf("fast client got %d", len(fast.C))
	}
	h.Unsubscribe(slow) // idempotent after a drop
	h.Unsubscribe(fast)
}

func TestShedCountsAndBlockWaits(t *testing.T) {
	m := metrics.New()
	p := &Pipeline{cfg: Config{Overflow: OverflowShed, ShedAfter: time.Millisecond}, m: m}
	frames := make(chan frame.Frame, 1)
	emit := p.emitter("p", frames)
	ctx := context.Background()
	for range 3 {
		if err := emit(ctx, frame.Frame{}); err != nil {
			t.Fatal(err)
		}
	}
	if got := testutil.ToFloat64(m.FramesShed.WithLabelValues("p")); got != 2 {
		t.Fatalf("shed %v, want 2", got)
	}
	p.cfg.Overflow = OverflowBlock
	block := p.emitter("p", frames)
	cctx, cancel := context.WithTimeout(ctx, 20*time.Millisecond)
	defer cancel()
	if err := block(cctx, frame.Frame{}); err == nil {
		t.Fatal("blocking emit into a full queue returned without the context ending")
	}
}
