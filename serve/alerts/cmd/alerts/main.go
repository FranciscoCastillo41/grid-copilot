// Command alerts is the Phase 4 alert service.
//
//	alerts serve  -config alerts.json            run the service
//	alerts parity -config alerts.json -plant ID -reference ref.csv [-line X ...]
//	                                             live-vs-offline check of one plant's replay against Python
//	alerts healthcheck -url http://127.0.0.1:8080/readyz
//	                                             exit 0 if the URL answers 200 (container health check; the
//	                                             distroless image has no curl)
package main

import (
	"context"
	"flag"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/app"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/config"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/parity"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/source"
)

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: alerts serve|parity|healthcheck [flags]")
		os.Exit(2)
	}
	var err error
	switch os.Args[1] {
	case "serve":
		err = serve(os.Args[2:])
	case "parity":
		err = runParity(os.Args[2:])
	case "healthcheck":
		err = healthcheck(os.Args[2:])
	default:
		err = fmt.Errorf("unknown command %q", os.Args[1])
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "alerts:", err)
		os.Exit(1)
	}
}

func logger(level string) *slog.Logger {
	var l slog.Level
	if err := l.UnmarshalText([]byte(level)); err != nil {
		l = slog.LevelInfo
	}
	return slog.New(slog.NewJSONHandler(os.Stderr, &slog.HandlerOptions{Level: l}))
}

func serve(args []string) error {
	fs := flag.NewFlagSet("serve", flag.ContinueOnError)
	path := fs.String("config", "alerts.json", "config file")
	if err := fs.Parse(args); err != nil {
		return fmt.Errorf("parsing flags: %w", err)
	}
	c, err := config.Load(*path)
	if err != nil {
		return err
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	return app.Run(ctx, c, logger(c.LogLevel), nil)
}

type floats []float64

func (f *floats) String() string { return fmt.Sprint(*f) }
func (f *floats) Set(s string) error {
	v, err := strconv.ParseFloat(s, 64)
	if err != nil {
		return fmt.Errorf("line %q: %w", s, err)
	}
	*f = append(*f, v)
	return nil
}

func runParity(args []string) error {
	fs := flag.NewFlagSet("parity", flag.ContinueOnError)
	path := fs.String("config", "alerts.json", "config file (artifact, frozen params, plants)")
	plant := fs.String("plant", "", "plant whose parquet source to replay")
	ref := fs.String("reference", "", "Python reference CSV: timestamp_ms,score,alarm...")
	tol := fs.Float64("rel-tol", 1e-9, "relative score tolerance")
	var lines floats
	fs.Var(&lines, "line", "alarm line per reference alarm column; default: the frozen line for the first column")
	if err := fs.Parse(args); err != nil {
		return fmt.Errorf("parsing flags: %w", err)
	}
	c, err := config.Load(*path)
	if err != nil {
		return err
	}
	var target *config.Plant
	for i, p := range c.Plants {
		if p.ID == *plant && p.Source.Kind == "parquet" {
			target = &c.Plants[i]
		}
	}
	if target == nil {
		return fmt.Errorf("no parquet plant %q in the config", *plant)
	}
	cc := c.ChampionFor(*target)
	ch, err := app.LoadPlantChampion(cc)
	if err != nil {
		return err
	}
	src, err := source.OpenReplay(*plant, target.Source.SplitDir, cc.DatasetVersion, ch.Model.InputTags(), 0)
	if err != nil {
		return err
	}
	reference, err := parity.ReadReference(*ref)
	if err != nil {
		return err
	}
	if len(lines) == 0 {
		lines = floats{ch.Line}
	}
	scored, err := parity.Score(context.Background(), ch.Model, src)
	if err != nil {
		return err
	}
	rep, err := parity.Compare(scored, reference, lines, *tol)
	if err != nil {
		return err
	}
	fmt.Printf("seconds=%d max_abs_diff=%.3g max_rel_diff=%.3g scores_ok=%v\n", rep.Seconds, rep.MaxAbsDiff,
		rep.MaxRelDiff, rep.ScoreOK)
	for i, ok := range rep.SpansOK {
		fmt.Printf("line=%v column=%s incidents_go=%d runs_python=%d identical=%v\n", lines[i],
			reference.AlarmColumns[i], len(rep.GoSpans[i]), len(rep.PythonSpans[i]), ok)
	}
	if !rep.OK() {
		return fmt.Errorf("parity failed (%s)", strings.Join(reference.AlarmColumns, ","))
	}
	return nil
}

func healthcheck(args []string) error {
	fs := flag.NewFlagSet("healthcheck", flag.ContinueOnError)
	url := fs.String("url", "http://127.0.0.1:8080/readyz", "URL that must answer 200")
	if err := fs.Parse(args); err != nil {
		return fmt.Errorf("parsing flags: %w", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, *url, nil)
	if err != nil {
		return fmt.Errorf("building request: %w", err)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return fmt.Errorf("health check: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("health check: %s answered %d", *url, resp.StatusCode)
	}
	return nil
}
