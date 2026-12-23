package pipeline

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/history"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/source"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
	"github.com/prometheus/client_golang/prometheus/testutil"
)

func TestHubCoalescesWakeups(t *testing.T) {
	count := 0
	h := NewHub(func(n int) { count = n })
	var seen []int64
	h.Observe(func(evs []store.Stored) {
		for _, e := range evs {
			seen = append(seen, e.Seq)
		}
	})
	a, b := h.Subscribe(), h.Subscribe()
	h.Publish(store.Stored{Seq: 1})
	h.Publish(store.Stored{Seq: 2}, store.Stored{Seq: 3}) // never blocks, even though nobody read
	if len(a.C) != 1 || len(b.C) != 1 || len(seen) != 3 || count != 2 {
		t.Fatalf("wakes %d %d, observed %v, subscribers %d", len(a.C), len(b.C), seen, count)
	}
	h.Unsubscribe(a)
	h.Unsubscribe(a)
	h.Close()
	if _, ok := <-b.C; !ok {
		t.Fatal("pending wake lost")
	}
	if _, ok := <-b.C; ok || count != 0 {
		t.Fatal("close did not release the client")
	}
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

// flakyStore fails Apply calls failAt to failTo (0: from then on) and records every checkpoint it accepted.
type flakyStore struct {
	*store.Store
	mu      sync.Mutex
	calls   int
	failAt  int
	failTo  int
	written []int64
}

func (f *flakyStore) Apply(ctx context.Context, commits []store.Commit, routes store.RouteFor) ([]store.Stored, error) {
	f.mu.Lock()
	f.calls++
	fail := f.calls >= f.failAt && (f.failTo == 0 || f.calls <= f.failTo)
	f.mu.Unlock()
	if fail {
		return nil, errors.New("disk full")
	}
	out, err := f.Store.Apply(ctx, commits, routes)
	if err == nil {
		f.mu.Lock()
		for _, c := range commits {
			if c.Checkpoint != nil {
				f.written = append(f.written, c.Checkpoint.LastTS)
			}
		}
		f.mu.Unlock()
	}
	return out, err
}

func fixtureModel(t *testing.T) (*scorer.Model, incident.ModelRef) {
	t.Helper()
	p := "../../../../contracts/fixtures/pca_scorer/21.03/pca_scorer.json"
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(b)
	a, err := scorer.LoadArtifact(p, hex.EncodeToString(sum[:]))
	if err != nil {
		t.Fatal(err)
	}
	m, err := scorer.NewModel(a)
	if err != nil {
		t.Fatal(err)
	}
	return m, incident.ModelRef{ArtifactSHA256: a.SHA256, ParamsSHA256: "p", K: 1, Anchor: a.Anchor}
}

func synthPlant(m *scorer.Model, frames int) Plant {
	idx, mean, std, pmean, comps, scale := m.Basis()
	return Plant{ID: "p1", Source: source.NewSynth(source.Synth{
		Plant: "p1", Start: 1_600_000_000_000, Frames: frames, Seed: 1, AttackFrom: 10, AttackEvery: 40,
		AttackLen: 10, Offset: 12, Noise: 0.3,
		Basis: source.Basis{NInput: len(m.InputTags()), Idx: idx, Mean: mean, Std: std, PMean: pmean, Comps: comps,
			Scale: scale},
	})}
}

func quietLog() *slog.Logger { return slog.New(slog.NewTextHandler(io.Discard, nil)) }

// TestStoreFailureStopsPipeline: after a failed commit nothing later is written, so no checkpoint can move
// past the lost events, and Run reports the failure.
func TestStoreFailureStopsPipeline(t *testing.T) {
	ctx := context.Background()
	m, ref := fixtureModel(t)
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	fs := &flakyStore{Store: st, failAt: 3, failTo: 5} // one commit and both its retries; the disk then works again
	cfg := Config{Model: m, ModelRef: ref, Params: incident.Parity(m.Anchor), QueueFrames: 4, Overflow: OverflowBlock,
		CheckpointEvery: 5, WriteBatch: 1}
	p := New(cfg, fs, nil, NewHub(nil), metrics.New(), quietLog())
	err = p.Run(ctx, []Plant{synthPlant(m, 400)})
	if !errors.Is(err, ErrStore) {
		t.Fatalf("Run returned %v, want ErrStore", err)
	}
	if len(fs.written) != 2 {
		t.Fatalf("checkpoints after the failure were written: %v", fs.written)
	}
	if status, ready := p.Status(); ready || status["p1"] != "failed: store" {
		t.Fatalf("status %v ready %v", status, ready)
	}
}

// TestModelChangeRetiresOpenIncident: a checkpoint written under another model closes its open incident with
// reason model_changed instead of carrying it on under new numbers.
func TestModelChangeRetiresOpenIncident(t *testing.T) {
	ctx := context.Background()
	m, ref := fixtureModel(t)
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	cfg := Config{Model: m, ModelRef: ref, Params: incident.Parity(m.Anchor), QueueFrames: 4, Overflow: OverflowBlock,
		CheckpointEvery: 5, WriteBatch: 8}
	// 15 s: the attack starting at second 10 is still open when the stream ends.
	if err := New(cfg, st, nil, NewHub(nil), metrics.New(), quietLog()).Run(ctx, []Plant{synthPlant(m, 15)}); err != nil {
		t.Fatal(err)
	}
	open, _, _ := st.List(ctx, store.Filter{Status: store.StatusOpen})
	if len(open) != 1 {
		t.Fatalf("want one open incident before the change, got %d", len(open))
	}
	// The new model sees no new frames (the same 15 s), as if it crashed before its first checkpoint: the
	// retire must still have moved the checkpoint to the new model.
	cfg.ModelRef.ParamsSHA256 = "a different frozen file"
	if err := New(cfg, st, nil, NewHub(nil), metrics.New(), quietLog()).Run(ctx, []Plant{synthPlant(m, 15)}); err != nil {
		t.Fatal(err)
	}
	inc, err := st.Get(ctx, open[0].ID)
	if err != nil || inc.Status != store.StatusCleared || inc.EndReason != incident.ReasonModelChanged {
		t.Fatalf("old incident after the model change: %+v %v", inc, err)
	}
	cp, _, err := st.LoadCheckpoint(ctx, "p1")
	if err != nil || !strings.Contains(string(cp.State), "a different frozen file") {
		t.Fatalf("checkpoint after the retire is not the new model's: %s %v", cp.State, err)
	}
	// Rolling the config back is another model change, not a resume of the old open incident.
	cfg.ModelRef = ref
	if err := New(cfg, st, nil, NewHub(nil), metrics.New(), quietLog()).Run(ctx, []Plant{synthPlant(m, 20)}); err != nil {
		t.Fatal(err)
	}
	inc, err = st.Get(ctx, open[0].ID)
	if err != nil || inc.Status != store.StatusCleared || len(inc.Events) != 2 {
		t.Fatalf("old incident after the rollback: %+v %v", inc, err)
	}
}

// TestPlantsWhileRunning: the API reads plant status while workers write it, including a worker resumed from a
// checkpoint with an open incident. Run under -race.
func TestPlantsWhileRunning(t *testing.T) {
	ctx := context.Background()
	m, ref := fixtureModel(t)
	st, err := store.Open(ctx, filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = st.Close() }()
	cfg := Config{Model: m, ModelRef: ref, Params: incident.Parity(m.Anchor), QueueFrames: 4, Overflow: OverflowBlock,
		CheckpointEvery: 5, WriteBatch: 1, HistoryS: 3600}
	for _, n := range []int{15, 400} { // 15 s ends with the attack open; the second run resumes it
		p := New(cfg, st, nil, NewHub(nil), metrics.New(), quietLog())
		done := make(chan struct{})
		var wg sync.WaitGroup
		wg.Go(func() {
			for {
				select {
				case <-done:
					return
				default:
					_ = p.Plants()
					_ = p.History("p1").Newest()
				}
			}
		})
		err := p.Run(ctx, []Plant{synthPlant(m, n)})
		close(done)
		wg.Wait()
		if err != nil {
			t.Fatal(err)
		}
		ps := p.Plants()
		if ps["p1"].LastFrameTS == 0 || ps["p1"].Frames == 0 {
			t.Fatalf("run of %d s: plant status not updated: %+v", n, ps)
		}
		// Every second this run scored is held, and nothing from before the restart.
		h := p.History("p1").Read(history.Query{To: ps["p1"].LastFrameTS, MaxPoints: 2})
		if h.Newest != ps["p1"].LastFrameTS || (h.Newest-h.Oldest)/1000+1 != ps["p1"].Frames {
			t.Fatalf("run of %d s: history %+v for %+v", n, h, ps["p1"])
		}
	}
}

// testPipeline is a pipeline over the fixture model and an empty store.
func testPipeline(t *testing.T, fs *flakyStore) (*Pipeline, *scorer.Model) {
	t.Helper()
	m, ref := fixtureModel(t)
	st, err := store.Open(context.Background(), filepath.Join(t.TempDir(), "a.db"), nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = st.Close() })
	fs.Store = st
	cfg := Config{Model: m, ModelRef: ref, Params: incident.Parity(m.Anchor), QueueFrames: 4, Overflow: OverflowBlock,
		CheckpointEvery: 5, WriteBatch: 1, HistoryS: 3600}
	return New(cfg, fs, nil, NewHub(nil), metrics.New(), quietLog()), m
}

// TestOneBusyCommitIsRetried: a commit that loses to a concurrent writer once does not stop monitoring.
func TestOneBusyCommitIsRetried(t *testing.T) {
	p, m := testPipeline(t, &flakyStore{failAt: 2, failTo: 2})
	if err := p.Run(context.Background(), []Plant{synthPlant(m, 100)}); err != nil {
		t.Fatal(err)
	}
}

// feed is a source made of a function.
type feed func(ctx context.Context, emit source.Emit) error

func (f feed) Run(ctx context.Context, _ int64, emit source.Emit) error { return f(ctx, emit) }

// normal is a frame at every tag's mean; with off, its first used tag is far from it.
func normal(m *scorer.Model, ts int64, off bool) frame.Frame {
	idx, mean, std, _, _, _ := m.Basis()
	v := make([]float64, len(m.InputTags()))
	for i, j := range idx {
		v[j] = mean[i]
	}
	if off {
		v[idx[0]] += 1000 * std[0]
	}
	return frame.Frame{TS: ts, Values: v}
}

// TestStoreFailureStopsALiveFeed: a feed that never ends is stopped too, so a supervisor can restart the service.
func TestStoreFailureStopsALiveFeed(t *testing.T) {
	p, m := testPipeline(t, &flakyStore{failAt: 1})
	endless := feed(func(ctx context.Context, emit source.Emit) error {
		for ts := int64(1000); ; ts += 1000 {
			if err := emit(ctx, normal(m, ts, false)); err != nil {
				return err
			}
		}
	})
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	if err := p.Run(ctx, []Plant{{ID: "p1", Source: endless}}); !errors.Is(err, ErrStore) || ctx.Err() != nil {
		t.Fatalf("Run returned %v, its context %v", err, ctx.Err())
	}
}

// TestScoresDoNotCrossAGap: seconds from before an outage never count towards the score after it.
func TestScoresDoNotCrossAGap(t *testing.T) {
	p, m := testPipeline(t, &flakyStore{failAt: 1 << 30})
	src := feed(func(ctx context.Context, emit source.Emit) error {
		return errors.Join(emit(ctx, normal(m, 10_000, true)), emit(ctx, normal(m, 20_000, false)))
	})
	if err := p.Run(context.Background(), []Plant{{ID: "p1", Source: src}}); err != nil {
		t.Fatal(err)
	}
	want, _ := m.Raw(normal(m, 0, false).Values, 0)
	got := p.History("p1").Read(history.Query{From: 20_000, To: 20_000, MaxPoints: 2}).Score.Max
	if len(got) != 1 || got[0] != float32(want) {
		t.Fatalf("score after the gap %v, want %v", got, want)
	}
}

// TestAFrameFromTheFutureDoesNotBlindThePlant: without the check, every real frame after it is an old duplicate.
func TestAFrameFromTheFutureDoesNotBlindThePlant(t *testing.T) {
	p, m := testPipeline(t, &flakyStore{failAt: 1 << 30})
	now := time.UnixMilli(1_700_000_000_000)
	src := feed(func(ctx context.Context, emit source.Emit) error {
		var errs []error
		for i, ts := range []int64{now.UnixMilli(), 4_102_444_800_000, now.UnixMilli() + 1000} {
			f := normal(m, ts, false)
			f.Ingested = now.Add(time.Duration(i) * time.Second)
			errs = append(errs, emit(ctx, f))
		}
		return errors.Join(errs...)
	})
	if err := p.Run(context.Background(), []Plant{{ID: "p1", Source: src}}); err != nil {
		t.Fatal(err)
	}
	st := p.Plants()["p1"]
	if st.Frames != 2 || st.LastFrameTS != now.UnixMilli()+1000 {
		t.Fatalf("%d frames scored, last at %d", st.Frames, st.LastFrameTS)
	}
	if got := testutil.ToFloat64(p.m.FramesFuture.WithLabelValues("p1")); got != 1 {
		t.Fatalf("%v frames refused, want 1", got)
	}
}

// TestEngineChangeRetiresOpenIncident: an incident opened under one engine config does not continue under another.
func TestEngineChangeRetiresOpenIncident(t *testing.T) {
	ctx := context.Background()
	fs := &flakyStore{failAt: 1 << 30}
	p, m := testPipeline(t, fs)
	if err := p.Run(ctx, []Plant{synthPlant(m, 15)}); err != nil {
		t.Fatal(err)
	}
	if p.Plants()["p1"].OpenIncident == "" {
		t.Fatal("setup: no incident is open after 15 s")
	}
	if cp, ok, err := fs.LoadCheckpoint(ctx, "p1"); err != nil || !ok || cp.LastTS != 1_600_000_014_000 {
		t.Fatalf("final checkpoint %v %v %v, want the last frame", cp.LastTS, ok, err)
	}
	cfg := p.cfg
	cfg.Params.ClearAfterS = 60
	again := New(cfg, fs, nil, NewHub(nil), metrics.New(), quietLog())
	if err := again.Run(ctx, []Plant{synthPlant(m, 15)}); err != nil {
		t.Fatal(err)
	}
	incs, _, err := fs.List(ctx, store.Filter{})
	if err != nil || len(incs) != 1 || incs[0].EndReason != incident.ReasonModelChanged {
		t.Fatalf("%+v, err %v", incs, err)
	}
	if id := again.Plants()["p1"].OpenIncident; id != "" {
		t.Fatalf("plant still reports %s open", id)
	}
}

// TestAPlantWhoseClockRunsAheadIsNotReady: refusing all of its frames must not look like watching it.
func TestAPlantWhoseClockRunsAheadIsNotReady(t *testing.T) {
	now := time.UnixMilli(1_700_000_000_000)
	for _, c := range []struct {
		name    string
		correct bool // the last frame has the right time
		ready   bool
	}{{"still ahead", false, false}, {"clock put right", true, true}} {
		t.Run(c.name, func(t *testing.T) {
			p, m := testPipeline(t, &flakyStore{failAt: 1 << 30})
			src := feed(func(ctx context.Context, emit source.Emit) error {
				for i := range int64(12) {
					f := normal(m, now.Add(6*time.Minute).UnixMilli()+i*1000, false)
					if c.correct && i == 11 {
						f.TS = now.UnixMilli()
					}
					f.Ingested = now
					if err := emit(ctx, f); err != nil {
						return err
					}
				}
				return nil
			})
			if err := p.Run(context.Background(), []Plant{{ID: "p1", Source: src}}); err != nil {
				t.Fatal(err)
			}
			if status, ready := p.Status(); ready != c.ready {
				t.Fatalf("ready %v, status %v", ready, status)
			}
		})
	}
}
