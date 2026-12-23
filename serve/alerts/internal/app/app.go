// Package app assembles the service from a config: load and pin the champion, open the store, start the
// pipeline, router and HTTP server, and shut them down in order.
package app

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"math/rand/v2"
	"net"
	"net/http"
	"os"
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
	Model scorer.Detector
	Line  float64
	Ref   incident.ModelRef
	// HoldS is how long the frozen alarm rule keeps an alarm on after the last second above the line. Nil: the
	// rule has none (PCA), and the engine config decides when an incident opens and clears.
	HoldS *int
}

// Params is the engine config at this champion's line. A frozen rule with a hold was tested as a whole, so it
// replaces the config's debounce, hysteresis and parity mode: an incident lasts as long as the alarm that was tested.
// A second without a score is not a quiet one, so it never counts towards clearing.
func (ch *Champion) Params(e config.Engine) incident.Params {
	p := e.Params(ch.Line)
	if ch.HoldS != nil {
		p.OpenAfterS, p.ClearRatio, p.ClearAfterS, p.HoldOnNaN = 1, 1, *ch.HoldS+1, true
	}
	return p
}

// LoadPlantChampion loads one calibration (the global champion or a plant's own), e.g. for `alerts parity`.
func LoadPlantChampion(cc config.Champion) (*Champion, error) { return loadChampion(cc) }

// loadChampion loads both pinned files of one calibration and checks they belong together.
func loadChampion(cc config.Champion) (*Champion, error) {
	schema, err := scorer.PinnedSchema(cc.Artifact.Path, cc.Artifact.SHA256)
	if err != nil {
		return nil, fmt.Errorf("loading artifact: %w", err)
	}
	if schema == scorer.CheckSchemaVersion {
		return loadChecks(cc)
	}
	return loadPCA(cc)
}

func loadChecks(cc config.Champion) (*Champion, error) {
	art, err := scorer.LoadCheckArtifact(cc.Artifact.Path, cc.Artifact.SHA256)
	if err != nil {
		return nil, fmt.Errorf("loading artifact: %w", err)
	}
	fz, err := scorer.LoadChecksFrozen(cc.Frozen.Path, cc.Frozen.SHA256)
	if err != nil {
		return nil, fmt.Errorf("loading frozen params: %w", err)
	}
	if v := art.DatasetVersion(); v != cc.DatasetVersion {
		return nil, fmt.Errorf("artifact was fitted on HAI %q, config says %s", v, cc.DatasetVersion)
	}
	if v := art.ChecksSHA256(); v != fz.ChecksSHA256 {
		return nil, fmt.Errorf("the alarm line was chosen for checks %s, the artifact holds %q", fz.ChecksSHA256, v)
	}
	return &Champion{
		Model: scorer.NewCheckModel(art, fz.Line), Line: fz.Line, HoldS: &fz.HoldS,
		Ref: incident.ModelRef{
			ArtifactSHA256: art.SHA256, ParamsSHA256: fz.FileSHA256, FrozenRunID: fz.SourceRunID,
			DatasetVersion: cc.DatasetVersion, K: fz.Line, Anchor: 1, // scores are already in largest normal errors
		},
	}, nil
}

func loadPCA(cc config.Champion) (*Champion, error) {
	art, err := scorer.LoadArtifact(cc.Artifact.Path, cc.Artifact.SHA256)
	if err != nil {
		return nil, fmt.Errorf("loading artifact: %w", err)
	}
	fz, err := scorer.LoadFrozen(cc.Frozen.Path, cc.Frozen.SHA256)
	if err != nil {
		return nil, fmt.Errorf("loading frozen params: %w", err)
	}
	if v := art.DatasetVersion(); v != "" && v != cc.DatasetVersion {
		return nil, fmt.Errorf("artifact was fitted on HAI %s, config says %s", v, cc.DatasetVersion)
	}
	m, err := scorer.NewModel(art)
	if err != nil {
		return nil, fmt.Errorf("building model: %w", err)
	}
	line := fz.K * art.Anchor
	return &Champion{
		Model: m, Line: line,
		Ref: incident.ModelRef{
			ArtifactSHA256: art.SHA256, ParamsSHA256: fz.ParamsSHA256, FrozenRunID: fz.SourceRunID,
			DatasetVersion: cc.DatasetVersion, K: fz.K, Anchor: art.Anchor,
		},
	}, nil
}

// champions loads every distinct calibration once: the global one and each plant's own.
func champions(c *config.Config) (map[config.Champion]*Champion, error) {
	out := map[config.Champion]*Champion{}
	for _, cc := range append([]config.Champion{c.ChampionFor(config.Plant{})}, plantChampions(c)...) {
		if _, ok := out[cc]; ok {
			continue
		}
		ch, err := loadChampion(cc)
		if err != nil {
			return nil, err
		}
		out[cc] = ch
	}
	return out, nil
}

func plantChampions(c *config.Config) []config.Champion {
	out := make([]config.Champion, 0, len(c.Plants))
	for _, p := range c.Plants {
		out = append(out, c.ChampionFor(p))
	}
	return out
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
	chs, err := champions(c)
	if err != nil {
		return err
	}
	ch := chs[c.ChampionFor(config.Plant{})]
	for cc, x := range chs {
		log.Info("champion loaded", "dataset_version", cc.DatasetVersion, "artifact_sha256", x.Ref.ArtifactSHA256,
			"params_sha256", x.Ref.ParamsSHA256, "frozen_run_id", x.Ref.FrozenRunID, "k", x.Ref.K,
			"anchor", x.Ref.Anchor, "line", x.Line)
	}
	plants, err := buildPlants(c, chs)
	if err != nil {
		return err
	}
	st, err := store.Open(ctx, c.StorePath, nil)
	if err != nil {
		return err
	}
	defer func() { _ = st.Close() }()

	m := metrics.New()
	hub := pipeline.NewHub(func(n int) { m.SSESubscribers.Set(float64(n)) })
	routes := make([]route.Route, 0, len(c.Routes))
	byName := map[string]route.Route{}
	for _, r := range c.Routes {
		rt := route.Route{Name: r.Name, URL: r.URL, Severities: r.Severities, Kinds: r.Kinds,
			Timeout: time.Duration(r.Timeout), MaxAttempts: r.MaxAttempts}
		routes = append(routes, rt)
		byName[r.Name] = rt
	}
	pl := pipeline.New(pipeline.Config{
		Model: ch.Model, ModelRef: ch.Ref, Params: ch.Params(c.Engine), QueueFrames: c.QueueFrames,
		Overflow: c.Overflow, ShedAfter: time.Duration(c.ShedAfter), CheckpointEvery: c.CheckpointEvery,
		TopTags: c.Engine.TopTags, WriteBatch: c.WriteBatch, HistoryS: c.HistoryS,
	}, st, route.RoutesFor(routes), hub, m, log)

	tokens := make([]api.Token, 0, len(c.Auth.Tokens))
	for _, t := range c.Auth.Tokens {
		tokens = append(tokens, api.Token{Name: t.Name, SHA256: t.SHA256, Scope: t.Scope})
	}
	if len(tokens) == 0 {
		log.Warn("no API tokens configured: the API is unauthenticated (allowed on loopback only)")
	}
	tagInfo, err := loadTagDictionary(c.TagDictionary)
	if err != nil {
		return err
	}
	srv := &api.Server{Store: st, Hub: hub, Pipeline: pl, Metrics: m, Log: log, Heartbeat: 15 * time.Second,
		StreamTimeout: 5 * time.Second,
		Info:          modelInfo(c, chs), Tokens: tokens, Models: plantModels(c, chs), TagInfo: tagInfo, Now: time.Now}
	ln, err := (&net.ListenConfig{}).Listen(ctx, "tcp", c.HTTPAddr)
	if err != nil {
		return fmt.Errorf("listening on %s: %w", c.HTTPAddr, err)
	}
	// Request contexts derive from httpCtx, cancelled when shutdown starts, so long-lived streams end promptly
	// instead of holding Shutdown for its whole grace period.
	httpCtx, cancelHTTP := context.WithCancel(context.WithoutCancel(ctx))
	defer cancelHTTP()
	fresh := newConns{conns: map[net.Conn]bool{}}
	httpSrv := &http.Server{
		Handler: srv.Handler(), ReadHeaderTimeout: 5 * time.Second,
		BaseContext: func(net.Listener) context.Context { return httpCtx },
		ConnState:   fresh.track,
	}
	// Shutdown counts a connection that has not sent a request as idle only after 5 s; clients open spare ones.
	httpSrv.RegisterOnShutdown(fresh.closeAll)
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
		Outbox: st, Routes: byName, Client: route.NewClient(), Log: log, Metrics: m, Now: time.Now,
		Rand:     rand.New(rand.NewPCG(uint64(time.Now().UnixNano()), 0)), //nolint:gosec // jitter only
		BaseWait: time.Duration(c.RetryBase), MaxWait: time.Duration(c.RetryMax), Poll: time.Second,
		Wake: pl.Wake(),
	}
	routerCtx, stopRouter := context.WithCancel(context.WithoutCancel(ctx))
	routerDone := make(chan struct{})
	go func() {
		defer close(routerDone)
		router.Run(routerCtx)
	}()
	if started != nil {
		started(svc)
	}

	pipeErr := make(chan error, 1)
	go func() { pipeErr <- pl.Run(runCtx, plants) }()

	var runErr error
	var stopBy time.Time // one shutdown budget for draining the pipeline and closing connections together
	select {
	case runErr = <-pipeErr:
		// Every source ended (replay), or the store failed. After a clean replay keep serving the API; after a
		// failure exit, so a supervisor restarts from the last durable checkpoint. A plant that fails alone does not
		// get here: the others keep running and /readyz reports it.
		if runErr == nil && !c.ExitWhenDone {
			select {
			case <-ctx.Done():
			case err := <-httpErr:
				runErr = fmt.Errorf("http server: %w", err)
			}
		}
	case <-ctx.Done():
		stopBy = time.Now().Add(ShutdownGrace)
		runErr = waitDrain(pipeErr, stopBy, log)
	case err := <-httpErr:
		cancelRun()
		stopBy = time.Now().Add(ShutdownGrace)
		if perr := waitDrain(pipeErr, stopBy, log); perr != nil {
			log.Error("pipeline after http failure", "err", perr)
		}
		runErr = fmt.Errorf("http server: %w", err)
	}
	if c.ExitWhenDone && runErr == nil {
		drainOutbox(ctx, st, pl)
	}
	// Stop accepting and end streams, then stop the router; the store closes (deferred) after both.
	cancelHTTP()
	hub.Close()
	if stopBy.IsZero() {
		stopBy = time.Now().Add(ShutdownGrace)
	}
	shutdownCtx, cancel := context.WithDeadline(context.WithoutCancel(ctx), stopBy)
	defer cancel()
	if err := httpSrv.Shutdown(shutdownCtx); err != nil {
		log.Warn("http shutdown", "err", err)
	}
	wg.Wait()
	stopRouter()
	<-routerDone
	log.Info("stopped")
	return runErr
}

// newConns tracks connections that have not sent a request yet, so shutdown can close them at once.
type newConns struct {
	mu    sync.Mutex
	conns map[net.Conn]bool
}

func (n *newConns) track(c net.Conn, st http.ConnState) {
	n.mu.Lock()
	defer n.mu.Unlock()
	if st == http.StateNew {
		n.conns[c] = true
	} else {
		delete(n.conns, c)
	}
}

func (n *newConns) closeAll() {
	n.mu.Lock()
	defer n.mu.Unlock()
	for c := range n.conns {
		_ = c.Close()
	}
}

// modelInfo is what /readyz shows: the default champion and each plant's, with its line.
func modelInfo(c *config.Config, chs map[config.Champion]*Champion) map[string]any {
	def := chs[c.ChampionFor(config.Plant{})]
	per := map[string]any{}
	for _, p := range c.Plants {
		ch := chs[c.ChampionFor(p)]
		per[p.ID] = map[string]any{"ref": ch.Ref, "line": ch.Line}
	}
	return map[string]any{"ref": def.Ref, "line": def.Line, "plants": per}
}

// plantModels is each plant's champion and its tags with their normal band (GET /plants, /plants/{id}/tags).
func plantModels(c *config.Config, chs map[config.Champion]*Champion) map[string]api.PlantModel {
	out := make(map[string]api.PlantModel, len(c.Plants))
	for _, p := range c.Plants {
		ch := chs[c.ChampionFor(p)]
		out[p.ID] = api.PlantModel{Ref: ch.Ref, Line: ch.Line, Tags: ch.Model.Normals(), TimeZone: p.TimeZone}
	}
	return out
}

// loadTagDictionary reads the optional tag dictionary ("" = none).
func loadTagDictionary(path string) (map[string]api.TagInfo, error) {
	if path == "" {
		return nil, nil
	}
	b, err := os.ReadFile(path) //nolint:gosec // operator-supplied path
	if err != nil {
		return nil, fmt.Errorf("reading tag dictionary: %w", err)
	}
	var doc struct {
		Tags map[string]api.TagInfo `json:"tags"`
	}
	if err := json.Unmarshal(b, &doc); err != nil {
		return nil, fmt.Errorf("decoding tag dictionary %s: %w", path, err)
	}
	if len(doc.Tags) == 0 {
		return nil, fmt.Errorf("tag dictionary %s has no tags", path)
	}
	return doc.Tags, nil
}

func buildPlants(c *config.Config, chs map[config.Champion]*Champion) ([]pipeline.Plant, error) {
	out := make([]pipeline.Plant, 0, len(c.Plants))
	for _, p := range c.Plants {
		cc := c.ChampionFor(p)
		ch := chs[cc]
		var src source.Source
		switch p.Source.Kind {
		case "parquet":
			r, err := source.OpenReplay(p.ID, p.Source.SplitDir, cc.DatasetVersion, ch.Model.InputTags(), p.Source.Speed)
			if err != nil {
				return nil, fmt.Errorf("plant %s: %w", p.ID, err)
			}
			src = r
		case "synth":
			pca, ok := ch.Model.(*scorer.Model)
			if !ok {
				return nil, fmt.Errorf("plant %s: a synthetic plant is generated from a PCA, so it needs a PCA champion", p.ID)
			}
			idx, mean, std, pmean, comps, scale := pca.Basis()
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
		out = append(out, pipeline.Plant{ID: p.ID, Source: src, Windows: windows, Model: ch.Model, ModelRef: ch.Ref,
			Params: ch.Params(c.Engine)})
	}
	return out, nil
}

// waitDrain waits for the pipeline to flush its final checkpoints, within the shutdown budget. If it runs
// over, the process exits anyway: whatever was not committed is replayed from the last checkpoint next start.
func waitDrain(pipeErr <-chan error, until time.Time, log *slog.Logger) error {
	select {
	case err := <-pipeErr:
		return err
	case <-time.After(time.Until(until)):
		log.Error("pipeline did not drain within the shutdown budget; exiting, restart replays from the checkpoint")
		return errors.New("pipeline drain exceeded the shutdown budget")
	}
}

// drainOutbox gives queued deliveries up to ShutdownGrace before a batch replay exits. Whatever is left stays
// pending in the outbox and is sent, with the same keys, by the next run.
func drainOutbox(ctx context.Context, st *store.Store, pl *pipeline.Pipeline) {
	deadline := time.Now().Add(ShutdownGrace)
	for time.Now().Before(deadline) && ctx.Err() == nil {
		due, err := st.DueDeliveries(ctx, "", 1)
		if err != nil || len(due) == 0 {
			return
		}
		pl.Nudge()
		time.Sleep(20 * time.Millisecond)
	}
}
