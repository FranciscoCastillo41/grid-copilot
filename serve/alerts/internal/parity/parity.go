// Package parity proves that live and offline agree: it streams a split through the service's own scorer and
// incident engine (parity mode) and compares scores and alarm runs with the Python reference.
package parity

import (
	"context"
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"strconv"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/source"
)

// Row is one reference second: the Python smoothed score and its alarm flag at each line.
type Row struct {
	TS     int64
	Score  float64
	Alarms []bool // one per alarm column, in file order
}

// Reference is a Python reference file: timestamp_ms, score, then one 0/1 column per alarm line.
type Reference struct {
	AlarmColumns []string
	Rows         []Row
}

// ReadReference reads the CSV written by model/tests/test_export.py (or the full-HAI exporter).
func ReadReference(path string) (*Reference, error) {
	f, err := os.Open(path) //nolint:gosec // test/CLI input
	if err != nil {
		return nil, fmt.Errorf("opening reference: %w", err)
	}
	defer func() { _ = f.Close() }()
	r := csv.NewReader(f)
	head, err := r.Read()
	if err != nil {
		return nil, fmt.Errorf("reading reference header: %w", err)
	}
	if len(head) < 3 || head[0] != "timestamp_ms" || head[1] != "score" {
		return nil, fmt.Errorf("reference header %v: want timestamp_ms, score, then alarm columns", head)
	}
	ref := &Reference{AlarmColumns: head[2:]}
	for {
		rec, err := r.Read()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return nil, fmt.Errorf("reading reference: %w", err)
		}
		ts, err := strconv.ParseInt(rec[0], 10, 64)
		if err != nil {
			return nil, fmt.Errorf("reference timestamp %q: %w", rec[0], err)
		}
		score, err := strconv.ParseFloat(rec[1], 64)
		if err != nil {
			return nil, fmt.Errorf("reference score %q: %w", rec[1], err)
		}
		row := Row{TS: ts, Score: score}
		for _, a := range rec[2:] {
			row.Alarms = append(row.Alarms, a == "1")
		}
		ref.Rows = append(ref.Rows, row)
	}
	return ref, nil
}

// Scored is one second as the service scored it.
type Scored struct {
	TS    int64
	Score float64
}

// Score streams a source through the model and smoother exactly as the pipeline does.
func Score(ctx context.Context, m *scorer.Model, src source.Source) ([]Scored, error) {
	sm := scorer.NewSmoother(m.Smooth)
	var out []Scored
	var last int64
	err := src.Run(ctx, math.MinInt64, func(_ context.Context, f frame.Frame) error {
		if len(out) > 0 && f.TS-last != frame.StepMS {
			sm.Reset()
		}
		raw, _ := m.Raw(f.Values, 0)
		out = append(out, Scored{TS: f.TS, Score: sm.Push(raw)})
		last = f.TS
		return nil
	})
	if err != nil {
		return nil, fmt.Errorf("scoring: %w", err)
	}
	return out, nil
}

// Span is one incident or alarm run, [Start, End] in UTC ms. End is the last second seen if still open.
type Span struct{ Start, End int64 }

// Incidents runs the engine in parity mode at `line` and returns the incidents it produced.
func Incidents(scored []Scored, line float64) ([]Span, error) {
	e, err := incident.New("parity", incident.Parity(line), incident.ModelRef{}, nil)
	if err != nil {
		return nil, fmt.Errorf("parity engine: %w", err)
	}
	var spans []Span
	open := -1
	for _, s := range scored {
		evs, _ := e.Step(incident.Sample{TS: s.TS, Score: s.Score})
		for _, ev := range evs {
			switch ev.Kind {
			case incident.Opened:
				spans = append(spans, Span{Start: ev.StartTS, End: ev.TS})
				open = len(spans) - 1
			case incident.Cleared:
				spans[open].End = ev.EndTS
				open = -1
			case incident.Escalated, incident.Acknowledged:
			}
		}
		if open >= 0 && s.Score > line {
			spans[open].End = s.TS
		}
	}
	return spans, nil
}

// Runs are the reference alarm runs of one alarm column, split where the timestamps jump (track edges).
func Runs(ref *Reference, col int) []Span {
	var spans []Span
	in := false
	var last int64
	for i, r := range ref.Rows {
		if in && i > 0 && r.TS-last != frame.StepMS {
			in = false
		}
		if r.Alarms[col] {
			if !in {
				spans = append(spans, Span{Start: r.TS})
				in = true
			}
			spans[len(spans)-1].End = r.TS
		} else {
			in = false
		}
		last = r.TS
	}
	return spans
}

// Report is the outcome of a comparison.
type Report struct {
	Seconds     int
	MaxAbsDiff  float64
	MaxRelDiff  float64
	ScoreOK     bool
	SpansOK     []bool // per alarm column
	GoSpans     [][]Span
	PythonSpans [][]Span
}

// Compare checks scores (relative tolerance) and, per alarm line, that the engine's incidents equal the
// reference alarm runs exactly.
func Compare(scored []Scored, ref *Reference, lines []float64, relTol float64) (*Report, error) {
	if len(lines) != len(ref.AlarmColumns) {
		return nil, fmt.Errorf("%d lines for %d alarm columns", len(lines), len(ref.AlarmColumns))
	}
	if len(scored) != len(ref.Rows) {
		return nil, fmt.Errorf("service scored %d seconds, reference has %d", len(scored), len(ref.Rows))
	}
	rep := &Report{Seconds: len(scored), ScoreOK: true}
	for i, s := range scored {
		r := ref.Rows[i]
		if s.TS != r.TS {
			return nil, fmt.Errorf("second %d: timestamp %d vs reference %d", i, s.TS, r.TS)
		}
		if math.IsNaN(s.Score) != math.IsNaN(r.Score) {
			rep.ScoreOK = false
			continue
		}
		if math.IsNaN(s.Score) {
			continue
		}
		d := math.Abs(s.Score - r.Score)
		rel := d / max(math.Abs(r.Score), 1e-12)
		rep.MaxAbsDiff, rep.MaxRelDiff = max(rep.MaxAbsDiff, d), max(rep.MaxRelDiff, rel)
		if rel > relTol {
			rep.ScoreOK = false
		}
	}
	for c, line := range lines {
		got, err := Incidents(scored, line)
		if err != nil {
			return nil, err
		}
		want := Runs(ref, c)
		rep.GoSpans, rep.PythonSpans = append(rep.GoSpans, got), append(rep.PythonSpans, want)
		rep.SpansOK = append(rep.SpansOK, equal(got, want))
	}
	return rep, nil
}

func equal(a, b []Span) bool {
	if len(a) != len(b) {
		return false
	}
	for i := range a {
		if a[i] != b[i] {
			return false
		}
	}
	return true
}

// OK is true when every check passed.
func (r *Report) OK() bool {
	if !r.ScoreOK {
		return false
	}
	for _, ok := range r.SpansOK {
		if !ok {
			return false
		}
	}
	return true
}
