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
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/history"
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

// maxClockSkew is how far a frame's own time may run ahead of its arrival before the frame is refused.
const maxClockSkew = 5 * time.Minute

// A plant whose clock itself runs ahead sends nothing else, so after maxAhead refusals in a row it is not monitored
// and says so: /readyz turns 503 until a frame is accepted.
const (
	maxAhead   = 10
	clockAhead = "failed: every frame is stamped more than 5 min in the future; check the plant's clock"
)

// Plant is one monitored stream.
type Plant struct {
	ID      string
	Source  source.Source
	Windows []incident.Window
	// Site calibration: this plant's own scorer, provenance and alarm line. Nil Model uses Config's.
	Model    scorer.Detector
	ModelRef incident.ModelRef
	Params   incident.Params
}

// champion returns the plant's model, provenance and engine parameters.
func (p *Pipeline) champion(pl Plant) (scorer.Detector, incident.ModelRef, incident.Params) {
	if pl.Model != nil {
		return pl.Model, pl.ModelRef, pl.Params
	}
	return p.cfg.Model, p.cfg.ModelRef, p.cfg.Params
}

// Config holds the pipeline settings.
type Config struct {
	Model           scorer.Detector
	ModelRef        incident.ModelRef
	Params          incident.Params
	QueueFrames     int
	Overflow        string
	ShedAfter       time.Duration
	CheckpointEvery int // frames between checkpoints when nothing happens
	TopTags         int // tags attached as evidence
	WriteBatch      int // commits coalesced per transaction
	HistoryS        int // seconds of readings each plant keeps in memory for charts; 0 keeps none
}

// Store is what the pipeline needs from the store.
type Store interface {
	Apply(ctx context.Context, commits []store.Commit, routes store.RouteFor) ([]store.Stored, error)
	LoadCheckpoint(ctx context.Context, plant string) (store.Checkpoint, bool, error)
}

// ErrStore means a commit failed after retries. The pipeline stops rather than let a later checkpoint move
// past events that were never written; a restart replays from the last durable checkpoint.
var ErrStore = errors.New("store commit failed; pipeline stopped")

// Pipeline runs plants. Create with New, then call Run once.
type Pipeline struct {
	cfg     Config
	store   Store
	routes  store.RouteFor
	hub     *Hub
	m       *metrics.Metrics
	log     *slog.Logger
	wake    chan struct{}
	now     func() time.Time
	mu      sync.Mutex
	status  map[string]string // plant -> starting | running | done | failed: <err>
	live    map[string]*plantLive
	started bool
	done    chan struct{}
}

// New builds a pipeline.
func New(cfg Config, st Store, routes store.RouteFor, hub *Hub, m *metrics.Metrics,
	log *slog.Logger,
) *Pipeline {
	return &Pipeline{
		cfg: cfg, store: st, routes: routes, hub: hub, m: m, log: log, wake: make(chan struct{}, 1),
		now: time.Now, status: map[string]string{}, live: map[string]*plantLive{}, done: make(chan struct{}),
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

// PlantStatus is one plant's live state: how fresh its data is and whether an incident is open.
type PlantStatus struct {
	State        string    `json:"state"`                   // starting | running | done | failed: <reason>
	LastFrameTS  int64     `json:"last_frame_ts_ms"`        // sensor time of the last frame scored; 0 = none
	LastFrameAt  time.Time `json:"-"`                       // wall time it arrived; zero = none
	Frames       int64     `json:"frames"`                  // frames scored since start
	Unscored     int64     `json:"frames_unscored"`         // of those, seconds with no score (a missing tag)
	Shed         int64     `json:"frames_shed"`             // frames dropped by overflow=shed
	OpenIncident string    `json:"open_incident,omitempty"` // id of the incident in alarm, if any
}

// plantLive is updated by the plant's own goroutines and read by the API.
type plantLive struct {
	mu      sync.Mutex
	st      PlantStatus
	history *history.Window // has its own lock
}

func (p *Pipeline) plantLive(plant string) *plantLive {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.live == nil { // a Pipeline built without New (tests)
		p.live = map[string]*plantLive{}
	}
	l, ok := p.live[plant]
	if !ok {
		l = &plantLive{history: history.New(p.cfg.HistoryS)}
		p.live[plant] = l
	}
	return l
}

// History is a plant's recent readings (GET /plants/{id}/history).
func (p *Pipeline) History(plant string) *history.Window { return p.plantLive(plant).history }

// Plants reports every plant's state and freshness (GET /plants).
func (p *Pipeline) Plants() map[string]PlantStatus {
	p.mu.Lock()
	defer p.mu.Unlock()
	out := make(map[string]PlantStatus, len(p.status))
	for plant, state := range p.status {
		var st PlantStatus
		if l := p.live[plant]; l != nil {
			l.mu.Lock()
			st = l.st
			l.mu.Unlock()
		}
		st.State = state
		out[plant] = st
	}
	return out
}

func (p *Pipeline) setStatus(plant, s string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.status[plant] = s
}

// replaceStatus changes a plant's status only if it is still from, so it never hides another failure.
func (p *Pipeline) replaceStatus(plant, from, to string) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.status[plant] == from {
		p.status[plant] = to
	}
}

type checkpointState struct {
	// Model and Params are what produced the state. A restart under a different model or engine config
	// retires the old open incident instead of carrying it on under new numbers.
	Model  incident.ModelRef `json:"model"`
	Params incident.Params   `json:"params"`
	Engine incident.State    `json:"engine"`
	Scorer json.RawMessage   `json:"smoother"` // what the model remembers; named after its first form
}

type commitReq struct {
	commit store.Commit
}

// Run processes every plant until their sources end or ctx is cancelled, then flushes the final checkpoints
// and returns. A source error is returned; cancellation is not an error.
func (p *Pipeline) Run(parent context.Context, plants []Plant) error {
	defer close(p.done)
	ctx, stop := context.WithCancel(parent)
	defer stop()
	commits := make(chan commitReq, max(p.cfg.QueueFrames, 1))
	writerDone := make(chan error, 1)
	go func() { writerDone <- p.writer(ctx, stop, commits) }()

	var wg sync.WaitGroup
	errs := make(chan error, len(plants))
	for _, pl := range plants {
		p.setStatus(pl.ID, "starting")
		w, after, retired, err := p.newWorker(ctx, pl)
		if err != nil {
			// The other plants stay monitored; /readyz answers 503 until someone fixes this one and restarts.
			p.setStatus(pl.ID, "failed: "+err.Error())
			p.log.Error("plant not started", "plant", pl.ID, "err", err)
			errs <- err
			continue
		}
		if len(retired) > 0 {
			// The retire lands with a checkpoint of the new champion's clean state, so a crash right after it
			// (or a config rolled back to the old model) cannot resume the old engine with the incident open.
			commits <- commitReq{commit: store.Commit{Events: retired, Checkpoint: w.cleanCheckpoint(after)}}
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
			p.replaceStatus(pl.ID, "running", "done")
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
	live := p.plantLive(plant)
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
			live.mu.Lock()
			live.st.Shed++
			live.mu.Unlock()
			return nil
		case <-ctx.Done():
			return ctx.Err()
		}
	}
}

type worker struct {
	p       *Pipeline
	plant   string
	ref     incident.ModelRef
	params  incident.Params
	eng     *incident.Engine
	stream  scorer.Stream
	sinceCP int
	ahead   int // frames refused in a row for being stamped in the future
	live    *plantLive
	m       struct {
		frames, dup, future, unscored, suppressed interface{ Inc() }
		lag, score, open                          interface{ Set(float64) }
	}
}

// newWorker restores a plant from its checkpoint. If the checkpoint was written under another model or engine
// config, the old open incident is closed (reason model_changed, returned as `retired`) and the new engine
// starts clean after the checkpoint.
func (p *Pipeline) newWorker(ctx context.Context, pl Plant) (w *worker, after int64, retired []incident.Event,
	err error,
) {
	model, ref, params := p.champion(pl)
	eng, err := incident.New(pl.ID, params, ref, pl.Windows)
	if err != nil {
		return nil, 0, nil, fmt.Errorf("plant %s: %w", pl.ID, err)
	}
	w = &worker{p: p, plant: pl.ID, ref: ref, params: params, eng: eng,
		stream: model.NewStream(), live: p.plantLive(pl.ID)}
	w.m.frames = p.m.Frames.WithLabelValues(pl.ID)
	w.m.dup = p.m.FramesDuplicate.WithLabelValues(pl.ID)
	w.m.future = p.m.FramesFuture.WithLabelValues(pl.ID)
	w.m.unscored = p.m.FramesUnscored.WithLabelValues(pl.ID)
	w.m.suppressed = p.m.Suppressed.WithLabelValues(pl.ID)
	w.m.lag = p.m.Lag.WithLabelValues(pl.ID)
	w.m.score = p.m.Score.WithLabelValues(pl.ID)
	w.m.open = p.m.OpenIncidents.WithLabelValues(pl.ID)
	after = int64(math.MinInt64)
	cp, ok, err := p.store.LoadCheckpoint(ctx, pl.ID)
	if err != nil {
		return nil, 0, nil, fmt.Errorf("plant %s: loading checkpoint: %w", pl.ID, err)
	}
	if ok {
		var st checkpointState
		if err := json.Unmarshal(cp.State, &st); err != nil {
			return nil, 0, nil, fmt.Errorf("plant %s: decoding checkpoint: %w", pl.ID, err)
		}
		after = cp.LastTS
		if st.Model != ref || st.Params != params {
			old, err := incident.New(pl.ID, st.Params, st.Model, pl.Windows)
			if err != nil { // the old params no longer validate: retire under the current ones, old model ref
				p.log.Error("old engine params invalid; retiring under the current params", "plant", pl.ID, "err", err)
				if old, err = incident.New(pl.ID, params, st.Model, pl.Windows); err != nil {
					return nil, 0, nil, fmt.Errorf("plant %s: retiring the old model's incident: %w", pl.ID, err)
				}
			}
			old.Restore(st.Engine)
			retired = old.Retire()
			p.log.Warn("checkpoint was written by another model or engine config; starting clean",
				"plant", pl.ID, "last_ts_ms", cp.LastTS, "old_params_sha256", st.Model.ParamsSHA256,
				"old_artifact_sha256", st.Model.ArtifactSHA256, "retired_incidents", len(retired))
		} else {
			eng.Restore(st.Engine)
			if err := w.stream.Restore(st.Scorer); err != nil {
				return nil, 0, nil, fmt.Errorf("plant %s: %w", pl.ID, err)
			}
			p.log.Info("resuming from checkpoint", "plant", pl.ID, "last_ts_ms", cp.LastTS)
		}
	}
	open := ""
	if st := eng.State(); st.Open != nil {
		w.m.open.Set(1)
		open = st.Open.ID
	}
	w.live.mu.Lock() // the API reads it while a restarted worker is built
	w.live.st.OpenIncident = open
	w.live.mu.Unlock()
	return w, after, retired, nil
}

func (w *worker) run(frames <-chan frame.Frame, commits chan<- commitReq) {
	for f := range frames {
		w.step(f, commits)
	}
	if w.sinceCP > 0 { // shutdown or end of stream: save where we are
		w.checkpoint(nil, commits)
	}
}

func (w *worker) refuseFuture(f frame.Frame) {
	w.m.future.Inc()
	w.ahead++
	switch w.ahead {
	case 1:
		w.p.log.Warn("frame from the future ignored", "plant", w.plant, "ts_ms", f.TS, "arrived_ms", f.Ingested.UnixMilli())
	case maxAhead:
		w.p.log.Error("plant not monitored", "plant", w.plant, "err", clockAhead)
		w.p.replaceStatus(w.plant, "running", clockAhead)
	}
}

func (w *worker) step(f frame.Frame, commits chan<- commitReq) {
	last, has := w.eng.LastTS()
	if has && f.TS <= last {
		w.m.dup.Inc()
		return
	}
	// One frame stamped in the future would make every real frame after it look like a duplicate.
	if !f.Ingested.IsZero() && f.TS > f.Ingested.Add(maxClockSkew).UnixMilli() {
		w.refuseFuture(f)
		return
	}
	if w.ahead >= maxAhead {
		w.p.replaceStatus(w.plant, clockAhead, "running")
	}
	w.ahead = 0
	if has && f.TS-last != frame.StepMS {
		w.stream.Reset()
	}
	scored := w.stream.Push(f.Values, w.p.cfg.TopTags)
	score := scored.Score
	if math.IsNaN(score) {
		w.m.unscored.Inc()
	}
	w.live.history.Append(f.TS, score, f.Values)
	evs, suppressed := w.eng.Step(incident.Sample{TS: f.TS, Score: score, Top: scored.Top, Checks: scored.Checks})
	w.m.frames.Inc()
	w.m.lag.Set(w.p.now().Sub(f.Ingested).Seconds())
	if !math.IsNaN(score) {
		w.m.score.Set(score)
	}
	if suppressed {
		w.m.suppressed.Inc()
	}
	w.live.mu.Lock()
	w.live.st.LastFrameTS, w.live.st.LastFrameAt = f.TS, f.Ingested
	w.live.st.Frames++
	if math.IsNaN(score) {
		w.live.st.Unscored++
	}
	for _, e := range evs {
		switch e.Kind {
		case incident.Opened, incident.Reopened:
			w.live.st.OpenIncident = e.IncidentID
		case incident.Cleared:
			w.live.st.OpenIncident = ""
		case incident.Escalated, incident.Acknowledged, incident.Verdict, incident.Resolved, incident.Explained:
		}
	}
	w.live.mu.Unlock()
	for i := range evs {
		evs[i].Ingested = f.Ingested
		switch evs[i].Kind {
		case incident.Opened, incident.Reopened:
			w.m.open.Set(1)
		case incident.Cleared:
			w.m.open.Set(0)
		case incident.Escalated, incident.Acknowledged, incident.Verdict, incident.Resolved, incident.Explained:
		}
	}
	w.sinceCP++
	if len(evs) > 0 || w.sinceCP >= w.p.cfg.CheckpointEvery {
		w.checkpoint(evs, commits)
	}
}

// state encodes everything a restart needs to continue this plant.
func (w *worker) state() (json.RawMessage, error) {
	remembered, err := w.stream.State()
	if err != nil {
		return nil, fmt.Errorf("plant %s: %w", w.plant, err)
	}
	b, err := json.Marshal(checkpointState{Model: w.ref, Params: w.params, Engine: w.eng.State(), Scorer: remembered})
	if err != nil {
		return nil, fmt.Errorf("plant %s: encoding checkpoint: %w", w.plant, err)
	}
	return b, nil
}

// cleanCheckpoint is the checkpoint of a fresh engine and smoother under this worker's champion, at lastTS.
func (w *worker) cleanCheckpoint(lastTS int64) *store.Checkpoint {
	state, err := w.state()
	if err != nil { // cannot happen for these types
		w.p.log.Error("encoding checkpoint", "plant", w.plant, "err", err)
		return nil
	}
	return &store.Checkpoint{Plant: w.plant, LastTS: lastTS, State: state}
}

func (w *worker) checkpoint(evs []incident.Event, commits chan<- commitReq) {
	last, has := w.eng.LastTS()
	if !has {
		return
	}
	state, err := w.state()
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
// checkpoints of a graceful shutdown land; each transaction still has a deadline. On a failed commit it stops
// the pipeline and discards everything after it: nothing later may be written, or a later checkpoint would
// skip the lost events. A restart replays them from the last durable checkpoint.
func (p *Pipeline) writer(ctx context.Context, stop context.CancelFunc, commits <-chan commitReq) error {
	base := context.WithoutCancel(ctx)
	batch := make([]store.Commit, 0, p.cfg.WriteBatch)
	var firstErr error
	for c := range commits {
		if firstErr != nil {
			continue // drain so workers can exit
		}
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
			p.log.Error("store commit failed; stopping the pipeline", "err", err)
			firstErr = fmt.Errorf("%w: %w", ErrStore, err)
			p.mu.Lock()
			for plant := range p.status {
				p.status[plant] = "failed: store"
			}
			p.mu.Unlock()
			stop()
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
