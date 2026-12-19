// Package app assembles the service from a config: load and pin the champion, open the store, start the
// pipeline, router and HTTP server, and shut them down in order.
package app

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"math/rand/v2"
	"net"
	"net/http"
	"sync"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/api"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/config"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/metrics"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/pipeline"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/route"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/source"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/store"
)

// ShutdownGrace is the standard's graceful-shutdown budget.
const ShutdownGrace = 10 * time.Second

// Champion is the loaded, pinned model and its alarm line.
type Champion struct {
	Model    *scorer.Model
	Artifact *scorer.Artifact
	Frozen   *scorer.Frozen
	Line     float64
	Ref      incident.ModelRef
}

// LoadChampion loads both pinned files and checks they belong together.
func LoadChampion(c *config.Config) (*Champion, error) {
	art, err := scorer.LoadArtifact(c.Artifact.Path, c.Artifact.SHA256)
	if err != nil {
		return nil, fmt.Errorf("loading artifact: %w", err)
	}
	fz, err := scorer.LoadFrozen(c.Frozen.Path, c.Frozen.SHA256)
	if err != nil {
		return nil, fmt.Errorf("loading frozen params: %w", err)
	}
	if v := art.DatasetVersion(); v != "" && v != c.DatasetVersion {
		return nil, fmt.Errorf("artifact was fitted on HAI %s, config says %s", v, c.DatasetVersion)
	}
	m, err := scorer.NewModel(art)
	if err != nil {
		return nil, fmt.Errorf("building model: %w", err)
	}
	line := fz.K * art.Anchor
	return &Champion{
		Model: m, Artifact: art, Frozen: fz, Line: line,
		Ref: incident.ModelRef{
			ArtifactSHA256: art.SHA256, ParamsSHA256: fz.ParamsSHA256, FrozenRunID: fz.SourceRunID,
			DatasetVersion: c.DatasetVersion, K: fz.K, Anchor: art.Anchor,
		},
	}, nil
}

// Service is a running instance (exposed for in-process tests).
type Service struct {
	Store    *store.Store
	Hub      *pipeline.Hub
	Pipeline *pipeline.Pipeline
	Metrics  *metrics.Metrics
	Addr     net.Addr // the bound HTTP address
	Champion *Champion
}

// Run starts everything and blocks until ctx is cancelled (or, with exit_when_done, every source ends).
// started, if not nil, is called once the HTTP listener is bound.
func Run(ctx context.Context, c *config.Config, log *slog.Logger, started func(*Service)) error {
	ch, err := LoadChampion(c)
	if err != nil {
		return err
	}
	log.Info("champion loaded", "artifact_sha256", ch.Ref.ArtifactSHA256, "params_sha256", ch.Ref.ParamsSHA256,
		"frozen_run_id", ch.Ref.FrozenRunID, "k", ch.Ref.K, "anchor", ch.Ref.Anchor, "line", ch.Line)
	plants, err := buildPlants(c, ch)
	if err != nil {
		return err
	}
	st, err := store.Open(ctx, c.StorePath, nil)
	if err != nil {
		return err
	}
	defer func() { _ = st.Close() }()

	m := metrics.New()
	hub := pipeline.NewHub(m.SSEDropped.Inc, func(n int) { m.SSESubscribers.Set(float64(n)) })
	routes := make([]route.Route, 0, len(c.Routes))
	byName := map[string]route.Route{}
	for _, r := range c.Routes {
		rt := route.Route{Name: r.Name, URL: r.URL, Severities: r.Severities, Kinds: r.Kinds,
			Timeout: time.Duration(r.Timeout), MaxAttempts: r.MaxAttempts}
		routes = append(routes, rt)
		byName[r.Name] = rt
	}
	pl := pipeline.New(pipeline.Config{
		Model: ch.Model, ModelRef: ch.Ref, Params: c.Engine.Params(ch.Line), QueueFrames: c.QueueFrames,
		Overflow: c.Overflow, ShedAfter: time.Duration(c.ShedAfter), CheckpointEvery: c.CheckpointEvery,
		TopTags: c.Engine.TopTags, WriteBatch: c.WriteBatch,
	}, st, route.RoutesFor(routes), hub, m, log)

	srv := &api.Server{Store: st, Hub: hub, Pipeline: pl, Metrics: m, Log: log, Heartbeat: 15 * time.Second,
		Info: map[string]any{"ref": ch.Ref, "line": ch.Line}}
	ln, err := (&net.ListenConfig{}).Listen(ctx, "tcp", c.HTTPAddr)
	if err != nil {
		return fmt.Errorf("listening on %s: %w", c.HTTPAddr, err)
	}
	httpSrv := &http.Server{Handler: srv.Handler(), ReadHeaderTimeout: 5 * time.Second}
	svc := &Service{Store: st, Hub: hub, Pipeline: pl, Metrics: m, Addr: ln.Addr(), Champion: ch}
	log.Info("listening", "addr", ln.Addr().String())

	runCtx, cancelRun := context.WithCancel(ctx)
	defer cancelRun()
	var wg sync.WaitGroup
	httpErr := make(chan error, 1)
	wg.Go(func() {
		if err := httpSrv.Serve(ln); err != nil && !errors.Is(err, http.ErrServerClosed) {
			httpErr <- err
		}
	})
	router := &route.Router{
		Outbox: st, Routes: byName, Client: &http.Client{}, Log: log, Metrics: m, Now: time.Now,
		Rand:     rand.New(rand.NewPCG(uint64(time.Now().UnixNano()), 0)), //nolint:gosec // jitter only
		BaseWait: time.Duration(c.RetryBase), MaxWait: time.Duration(c.RetryMax), Poll: time.Second,
		Wake: pl.Wake(),
	}
	routerCtx, stopRouter := context.WithCancel(context.WithoutCancel(ctx))
	routerDone := make(chan struct{})
	go func() {
		defer close(routerDone)
		_ = router.Run(routerCtx)
	}()
	if started != nil {
		started(svc)
	}

	pipeErr := make(chan error, 1)
	go func() { pipeErr <- pl.Run(runCtx, plants) }()

	var runErr error
	select {
	case runErr = <-pipeErr:
		if !c.ExitWhenDone {
			<-ctx.Done() // keep serving the API after a replay ends
		}
	case <-ctx.Done():
		runErr = <-pipeErr // sources stop, workers flush final checkpoints, writer drains
	case err := <-httpErr:
		cancelRun()
		if perr := <-pipeErr; perr != nil {
			log.Error("pipeline after http failure", "err", perr)
		}
		runErr = fmt.Errorf("http server: %w", err)
	}
	if c.ExitWhenDone && runErr == nil {
		drainOutbox(ctx, st, pl)
	}
	stopRouter()
	<-routerDone
	shutdownCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), ShutdownGrace)
	defer cancel()
	if err := httpSrv.Shutdown(shutdownCtx); err != nil {
		log.Warn("http shutdown", "err", err)
	}
	wg.Wait()
	log.Info("stopped")
	return runErr
}

func buildPlants(c *config.Config, ch *Champion) ([]pipeline.Plant, error) {
	out := make([]pipeline.Plant, 0, len(c.Plants))
	for _, p := range c.Plants {
		var src source.Source
		switch p.Source.Kind {
		case "parquet":
			r, err := source.OpenReplay(p.ID, p.Source.SplitDir, c.DatasetVersion, ch.Model.InputTags(), p.Source.Speed)
			if err != nil {
				return nil, fmt.Errorf("plant %s: %w", p.ID, err)
			}
			src = r
		case "synth":
			idx, mean, std, pmean, comps, scale := ch.Model.Basis()
			s := p.Source
			src = source.NewSynth(source.Synth{
				Plant: p.ID, Start: s.StartMS, Frames: s.Frames, Speed: s.Speed, Seed: s.Seed,
				AttackFrom: s.AttackFrom, AttackEvery: s.AttackEvery, AttackLen: s.AttackLen, Offset: s.Offset,
				Noise: s.Noise,
				Basis: source.Basis{NInput: len(ch.Model.InputTags()), Idx: idx, Mean: mean, Std: std, PMean: pmean,
					Comps: comps, Scale: scale},
			})
		}
		windows := make([]incident.Window, 0, len(p.Maintenance))
		for _, w := range p.Maintenance {
			windows = append(windows, incident.Window{Start: w.Start.UnixMilli(), End: w.End.UnixMilli(), Reason: w.Reason})
		}
		out = append(out, pipeline.Plant{ID: p.ID, Source: src, Windows: windows})
	}
	return out, nil
}

// drainOutbox gives queued deliveries up to ShutdownGrace before a batch replay exits. Whatever is left stays
// pending in the outbox and is sent, with the same keys, by the next run.
func drainOutbox(ctx context.Context, st *store.Store, pl *pipeline.Pipeline) {
	deadline := time.Now().Add(ShutdownGrace)
	for time.Now().Before(deadline) && ctx.Err() == nil {
		due, err := st.DueDeliveries(ctx, 1)
		if err != nil || len(due) == 0 {
			return
		}
		pl.Nudge()
		time.Sleep(20 * time.Millisecond)
	}
}
