// Package pipeline wires the stages: per plant, a source goroutine feeds a bounded channel to a scoring
// goroutine (model, smoother, incident engine); one writer goroutine commits events and checkpoints to the
// store, then streams them and wakes the router.
//
//	source ──frames (bounded)──► score + engine ──commits (bounded)──► store writer ──► SSE hub, router
package pipeline

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"math"
	"sync"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/source"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// Overflow policies for a full frame queue.
const (
	OverflowBlock = "block" // backpressure: the source waits (replay)
	OverflowShed  = "shed"  // drop the frame after ShedAfter and count it (live feeds cannot wait)
)

// Plant is one monitored stream.
type Plant struct {
	ID      string
	Source  source.Source
	Windows []incident.Window
}

// Config holds the pipeline settings.
type Config struct {
	Model           *scorer.Model
	ModelRef        incident.ModelRef
	Params          incident.Params
	QueueFrames     int
	Overflow        string
	ShedAfter       time.Duration
	CheckpointEvery int // frames between checkpoints when nothing happens
	TopTags         int // tags attached as evidence
	WriteBatch      int // commits coalesced per transaction
}

// Pipeline runs plants. Create with New, then call Run once.
type Pipeline struct {
	cfg     Config
	store   *store.Store
	routes  store.RouteFor
	hub     *Hub
	m       *metrics.Metrics
	log     *slog.Logger
	wake    chan struct{}
	now     func() time.Time
	mu      sync.Mutex
	status  map[string]string // plant -> starting | running | done | failed: <err>
	started bool
	done    chan struct{}
}

// New builds a pipeline.
func New(cfg Config, st *store.Store, routes store.RouteFor, hub *Hub, m *metrics.Metrics,
	log *slog.Logger,
) *Pipeline {
	return &Pipeline{
		cfg: cfg, store: st, routes: routes, hub: hub, m: m, log: log, wake: make(chan struct{}, 1),
		now: time.Now, status: map[string]string{}, done: make(chan struct{}),
	}
}

// Wake is signalled after every commit that queued deliveries (the router listens).
func (p *Pipeline) Wake() <-chan struct{} { return p.wake }

// Done is closed when Run has returned: every source ended (or was cancelled) and every commit is written.
func (p *Pipeline) Done() <-chan struct{} { return p.done }

// Nudge wakes the router without blocking.
func (p *Pipeline) Nudge() {
	select {
	case p.wake <- struct{}{}:
	default:
	}
}

// Status reports each plant's state (readiness, /readyz).
func (p *Pipeline) Status() (map[string]string, bool) {
	p.mu.Lock()
	defer p.mu.Unlock()
	out := make(map[string]string, len(p.status))
	ready := p.started
	for k, v := range p.status {
		out[k] = v
		if v != "running" && v != "done" {
			ready = false
		}
	}
	return out, ready
}

func (p *Pipeline) setStatus(plant, s string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.status[plant] = s
}

type checkpointState struct {
	Engine   incident.State       `json:"engine"`
	Smoother scorer.SmootherState `json:"smoother"`
}

type commitReq struct {
	commit store.Commit
}

// Run processes every plant until their sources end or ctx is cancelled, then flushes the final checkpoints
// and returns. A source error is returned; cancellation is not an error.
func (p *Pipeline) Run(ctx context.Context, plants []Plant) error {
	defer close(p.done)
	commits := make(chan commitReq, max(p.cfg.QueueFrames, 1))
	writerDone := make(chan error, 1)
	go func() { writerDone <- p.writer(ctx, commits) }()

	var wg sync.WaitGroup
	errs := make(chan error, len(plants))
	for _, pl := range plants {
		p.setStatus(pl.ID, "starting")
		w, after, err := p.newWorker(ctx, pl)
		if err != nil {
			p.setStatus(pl.ID, "failed: "+err.Error())
			errs <- err
			continue
		}
		frames := make(chan frame.Frame, p.cfg.QueueFrames)
		wg.Add(2)
		go func() {
			defer wg.Done()
			defer close(frames)
			p.setStatus(pl.ID, "running")
			err := pl.Source.Run(ctx, after, p.emitter(pl.ID, frames))
			switch {
			case err == nil:
			case errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded):
			default:
				p.setStatus(pl.ID, "failed: "+err.Error())
				p.log.Error("source failed", "plant", pl.ID, "err", err)
				errs <- fmt.Errorf("plant %s: %w", pl.ID, err)
			}
		}()
		go func() {
			defer wg.Done()
			w.run(frames, commits)
			p.mu.Lock()
			if p.status[pl.ID] == "running" {
				p.status[pl.ID] = "done"
			}
			p.mu.Unlock()
		}()
	}
	p.mu.Lock()
	p.started = true
	p.mu.Unlock()
	wg.Wait()
	close(commits)
	werr := <-writerDone
	close(errs)
	var all []error
	for e := range errs {
		all = append(all, e)
	}
	if werr != nil {
		all = append(all, werr)
	}
	return errors.Join(all...)
}

// emitter applies the overflow policy between a source and its scoring goroutine.
func (p *Pipeline) emitter(plant string, frames chan<- frame.Frame) source.Emit {
	shed := p.m.FramesShed.WithLabelValues(plant)
	return func(ctx context.Context, f frame.Frame) error {
		select {
		case frames <- f:
			return nil
		default:
		}
		if p.cfg.Overflow != OverflowShed {
			select {
			case frames <- f:
				return nil
			case <-ctx.Done():
				return ctx.Err()
			}
		}
		t := time.NewTimer(p.cfg.ShedAfter)
		defer t.Stop()
		select {
		case frames <- f:
			return nil
		case <-t.C:
			shed.Inc()
			return nil
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}

type worker struct {
	p       *Pipeline
	plant   string
	eng     *incident.Engine
	sm      *scorer.Smoother
	sinceCP int
	m       struct {
		frames, dup, unscored, suppressed interface{ Inc() }
		lag, score, open                  interface{ Set(float64) }
	}
}

func (p *Pipeline) newWorker(ctx context.Context, pl Plant) (*worker, int64, error) {
	eng, err := incident.New(pl.ID, p.cfg.Params, p.cfg.ModelRef, pl.Windows)
	if err != nil {
		return nil, 0, fmt.Errorf("plant %s: %w", pl.ID, err)
	}
	w := &worker{p: p, plant: pl.ID, eng: eng, sm: scorer.NewSmoother(p.cfg.Model.Smooth)}
	w.m.frames = p.m.Frames.WithLabelValues(pl.ID)
	w.m.dup = p.m.FramesDuplicate.WithLabelValues(pl.ID)
	w.m.unscored = p.m.FramesUnscored.WithLabelValues(pl.ID)
	w.m.suppressed = p.m.Suppressed.WithLabelValues(pl.ID)
	w.m.lag = p.m.Lag.WithLabelValues(pl.ID)
	w.m.score = p.m.Score.WithLabelValues(pl.ID)
	w.m.open = p.m.OpenIncidents.WithLabelValues(pl.ID)
	after := int64(math.MinInt64)
	cp, ok, err := p.store.LoadCheckpoint(ctx, pl.ID)
	if err != nil {
		return nil, 0, err
	}
	if ok {
		var st checkpointState
		if err := json.Unmarshal(cp.State, &st); err != nil {
			return nil, 0, fmt.Errorf("plant %s: decoding checkpoint: %w", pl.ID, err)
		}
		eng.Restore(st.Engine)
		if err := w.sm.Restore(st.Smoother); err != nil {
			return nil, 0, fmt.Errorf("plant %s: %w", pl.ID, err)
		}
		after = cp.LastTS
		p.log.Info("resuming from checkpoint", "plant", pl.ID, "last_ts_ms", cp.LastTS)
	}
	if st := eng.State(); st.Open != nil {
		w.m.open.Set(1)
	}
	return w, after, nil
}

func (w *worker) run(frames <-chan frame.Frame, commits chan<- commitReq) {
	for f := range frames {
		w.step(f, commits)
	}
	if w.sinceCP > 0 { // shutdown or end of stream: save where we are
		w.checkpoint(nil, commits)
	}
}

func (w *worker) step(f frame.Frame, commits chan<- commitReq) {
	last, has := w.eng.LastTS()
	if has && f.TS <= last {
		w.m.dup.Inc()
		return
	}
	if has && f.TS-last != frame.StepMS {
		w.sm.Reset()
	}
	raw, top := w.p.cfg.Model.Raw(f.Values, w.p.cfg.TopTags)
	if math.IsNaN(raw) {
		w.m.unscored.Inc()
	}
	score := w.sm.Push(raw)
	evs, suppressed := w.eng.Step(incident.Sample{TS: f.TS, Score: score, Top: top})
	w.m.frames.Inc()
	w.m.lag.Set(w.p.now().Sub(f.Ingested).Seconds())
	if !math.IsNaN(score) {
		w.m.score.Set(score)
	}
	if suppressed {
		w.m.suppressed.Inc()
	}
	for i := range evs {
		evs[i].Ingested = f.Ingested
		switch evs[i].Kind {
		case incident.Opened:
			w.m.open.Set(1)
		case incident.Cleared:
			w.m.open.Set(0)
		case incident.Escalated, incident.Acknowledged:
		}
	}
	w.sinceCP++
	if len(evs) > 0 || w.sinceCP >= w.p.cfg.CheckpointEvery {
		w.checkpoint(evs, commits)
	}
}

func (w *worker) checkpoint(evs []incident.Event, commits chan<- commitReq) {
	last, has := w.eng.LastTS()
	if !has {
		return
	}
	state, err := json.Marshal(checkpointState{Engine: w.eng.State(), Smoother: w.sm.State()})
	if err != nil { // cannot happen for these types; never lose the events over it
		w.p.log.Error("encoding checkpoint", "plant", w.plant, "err", err)
		state = nil
	}
	c := store.Commit{Events: evs}
	if state != nil {
		c.Checkpoint = &store.Checkpoint{Plant: w.plant, LastTS: last, State: state}
	}
	commits <- commitReq{commit: c}
	w.sinceCP = 0
}

// writer commits batches until commits is closed. It keeps writing after ctx is cancelled, so the final
// checkpoints of a graceful shutdown land; each transaction still has a deadline.
func (p *Pipeline) writer(ctx context.Context, commits <-chan commitReq) error {
	base := context.WithoutCancel(ctx)
	batch := make([]store.Commit, 0, p.cfg.WriteBatch)
	var firstErr error
	for c := range commits {
		batch = append(batch[:0], c.commit)
	fill:
		for len(batch) < p.cfg.WriteBatch {
			select {
			case more, ok := <-commits:
				if !ok {
					break fill
				}
				batch = append(batch, more.commit)
			default:
				break fill
			}
		}
		if err := p.apply(base, batch); err != nil {
			p.log.Error("store commit failed", "err", err)
			if firstErr == nil {
				firstErr = err
			}
		}
	}
	return firstErr
}

func (p *Pipeline) apply(ctx context.Context, batch []store.Commit) error {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	start := p.now()
	var stored []store.Stored
	var err error
	for attempt := range 3 { // SQLITE_BUSY from a concurrent ack is transient
		stored, err = p.store.Apply(ctx, batch, p.routes)
		if err == nil {
			break
		}
		time.Sleep(time.Duration(attempt+1) * 50 * time.Millisecond)
	}
	if err != nil {
		return fmt.Errorf("applying %d commits: %w", len(batch), err)
	}
	now := p.now()
	p.m.CommitSeconds.Observe(now.Sub(start).Seconds())
	if len(stored) == 0 {
		return nil
	}
	p.hub.Publish(stored...)
	visible := p.now()
	for _, s := range stored {
		e := s.Event
		p.m.Events.WithLabelValues(e.Plant, string(e.Kind), e.Severity).Inc()
		if !e.Ingested.IsZero() {
			p.m.SensorToVisible.Observe(visible.Sub(e.Ingested).Seconds())
		}
		p.log.Info("incident event", "incident", e.IncidentID, "kind", e.Kind, "plant", e.Plant,
			"severity", e.Severity, "ts_ms", e.TS, "seq", s.Seq)
	}
	p.Nudge()
	return nil
}
