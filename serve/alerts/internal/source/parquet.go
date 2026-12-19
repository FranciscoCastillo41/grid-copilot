// Package source produces frames: a replay of sensor_frame.v1 Parquet, or a synthetic plant for load tests.
// A live OPC UA / MQTT / historian adapter would implement the same Source interface.
package source

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/parquet-go/parquet-go"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
)

// SchemaVersion is the input contract (contracts/sensor_frame).
const SchemaVersion = "sensor_frame.v1"

// ErrManifest means the split on disk does not match what its manifest promises.
var ErrManifest = errors.New("sensor_frame manifest check failed")

// Emit hands one frame downstream. It blocks for backpressure and returns ctx.Err() on shutdown.
type Emit func(ctx context.Context, f frame.Frame) error

// Source streams one plant's frames in time order, skipping every frame at or before `after` (ms; the
// checkpoint), and returns nil when the stream ends.
type Source interface {
	Run(ctx context.Context, after int64, emit Emit) error
}

type manifest struct {
	SchemaVersion  string   `json:"schema_version"`
	DatasetVersion string   `json:"dataset_version"`
	Split          string   `json:"split"`
	Tags           []string `json:"tags"`
	Outputs        []struct {
		Path   string `json:"path"`
		SHA256 string `json:"sha256"`
		Bytes  int64  `json:"bytes"`
	} `json:"outputs"`
}

// Replay streams a sensor_frame.v1 split. Speed 1 is real time, 100 is 100x, 0 is as fast as possible.
type Replay struct {
	Plant     string
	Files     []string // verified feature files, in order
	Columns   []string // input tags, the frame layout
	Speed     float64
	ManifestH string // sha256 of manifest.json
	Now       func() time.Time
	Sleep     func(ctx context.Context, d time.Duration) error
}

// OpenReplay verifies a split directory like the Python consumer does (versions, every output's size and
// sha256, no unlisted Parquet, no path outside the split) and checks it carries every input tag.
func OpenReplay(plant, splitDir, datasetVersion string, inputTags []string, speed float64) (*Replay, error) {
	mb, err := os.ReadFile(filepath.Join(splitDir, "manifest.json")) //nolint:gosec // operator config
	if err != nil {
		return nil, fmt.Errorf("%s: no manifest, refusing data without one: %w", splitDir, ErrManifest)
	}
	var m manifest
	if err := json.Unmarshal(mb, &m); err != nil {
		return nil, fmt.Errorf("decoding %s manifest: %w", splitDir, err)
	}
	if m.SchemaVersion != SchemaVersion || m.DatasetVersion != datasetVersion {
		return nil, fmt.Errorf("%s: schema %q dataset %q, want %q %q: %w", splitDir, m.SchemaVersion,
			m.DatasetVersion, SchemaVersion, datasetVersion, ErrManifest)
	}
	listed := map[string]bool{}
	var files []string
	for _, o := range m.Outputs {
		clean := filepath.ToSlash(filepath.Clean(o.Path))
		if !strings.HasPrefix(clean, "features/") && !strings.HasPrefix(clean, "labels/") {
			return nil, fmt.Errorf("%s: output %q outside features/ and labels/: %w", splitDir, o.Path, ErrManifest)
		}
		p := filepath.Join(splitDir, clean)
		b, err := os.ReadFile(p) //nolint:gosec // confined to the split dir above
		if err != nil {
			return nil, fmt.Errorf("%s: output %s missing: %w", splitDir, o.Path, ErrManifest)
		}
		sum := sha256.Sum256(b)
		if int64(len(b)) != o.Bytes || hex.EncodeToString(sum[:]) != o.SHA256 {
			return nil, fmt.Errorf("%s: output %s does not match its size/sha256: %w", splitDir, o.Path, ErrManifest)
		}
		listed[clean] = true
		if strings.HasPrefix(clean, "features/") {
			files = append(files, p)
		}
	}
	onDisk, _ := filepath.Glob(filepath.Join(splitDir, "features", "*.parquet"))
	for _, p := range onDisk {
		rel, _ := filepath.Rel(splitDir, p)
		if !listed[filepath.ToSlash(rel)] {
			return nil, fmt.Errorf("%s: %s is not listed in the manifest: %w", splitDir, rel, ErrManifest)
		}
	}
	if len(files) == 0 {
		return nil, fmt.Errorf("%s: manifest lists no feature files: %w", splitDir, ErrManifest)
	}
	sort.Strings(files)
	have := map[string]bool{}
	for _, t := range m.Tags {
		have[t] = true
	}
	for _, t := range inputTags {
		if !have[t] {
			return nil, fmt.Errorf("%s: input tag %q not in the split: %w", splitDir, t, ErrManifest)
		}
	}
	mh := sha256.Sum256(mb)
	return &Replay{
		Plant: plant, Files: files, Columns: inputTags, Speed: speed, ManifestH: hex.EncodeToString(mh[:]),
		Now: time.Now, Sleep: sleepCtx,
	}, nil
}

func sleepCtx(ctx context.Context, d time.Duration) error {
	if d <= 0 {
		return ctx.Err()
	}
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

// Run streams the split.
func (r *Replay) Run(ctx context.Context, after int64, emit Emit) error {
	var first int64 = math.MinInt64
	var start time.Time
	for _, path := range r.Files {
		err := readFeatures(path, r.Columns, func(ts int64, values []float64) error {
			if ts <= after {
				return nil
			}
			if r.Speed > 0 {
				if first == math.MinInt64 {
					first, start = ts, r.Now()
				}
				due := start.Add(time.Duration(float64(ts-first) / r.Speed * float64(time.Millisecond)))
				if err := r.Sleep(ctx, due.Sub(r.Now())); err != nil {
					return err
				}
			}
			return emit(ctx, frame.Frame{Plant: r.Plant, TS: ts, Values: values, Ingested: r.Now()})
		})
		if err != nil {
			return err
		}
	}
	return nil
}

// readFeatures calls fn for every row of one features file: timestamp (UTC ms) and the columns in order.
func readFeatures(path string, columns []string, fn func(ts int64, values []float64) error) error {
	b, err := os.ReadFile(path) //nolint:gosec // verified against the manifest
	if err != nil {
		return fmt.Errorf("reading %s: %w", path, err)
	}
	f, err := parquet.OpenFile(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		return fmt.Errorf("opening %s: %w", path, err)
	}
	leaf := map[string]int{}
	for i, col := range f.Schema().Columns() {
		leaf[strings.Join(col, ".")] = i
	}
	tsCol, ok := leaf["timestamp"]
	if !ok {
		return fmt.Errorf("%s: no timestamp column: %w", path, ErrManifest)
	}
	colPos := make(map[int]int, len(columns))
	for i, c := range columns {
		j, ok := leaf[c]
		if !ok {
			return fmt.Errorf("%s: no column %q: %w", path, c, ErrManifest)
		}
		colPos[j] = i
	}
	rows := make([]parquet.Row, 256)
	for _, rg := range f.RowGroups() {
		rr := rg.Rows()
		for {
			n, err := rr.ReadRows(rows)
			for _, row := range rows[:n] {
				values := make([]float64, len(columns))
				for i := range values {
					values[i] = math.NaN()
				}
				var ts int64
				seenTS := false
				for _, v := range row {
					c := v.Column()
					if c == tsCol {
						if v.IsNull() {
							break
						}
						ts, seenTS = v.Int64(), true
						continue
					}
					if p, ok := colPos[c]; ok && !v.IsNull() {
						values[p] = v.Double()
					}
				}
				if !seenTS {
					_ = rr.Close()
					return fmt.Errorf("%s: null timestamp: %w", path, ErrManifest)
				}
				if err := fn(ts, values); err != nil {
					_ = rr.Close()
					return err
				}
			}
			if errors.Is(err, io.EOF) {
				break
			}
			if err != nil {
				_ = rr.Close()
				return fmt.Errorf("reading rows of %s: %w", path, err)
			}
		}
		if err := rr.Close(); err != nil {
			return fmt.Errorf("closing rows of %s: %w", path, err)
		}
	}
	return nil
}
