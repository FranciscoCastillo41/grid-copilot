// Package config reads the service's JSON config. Every file the service trusts (model artifact, frozen
// params) is pinned by sha256 here, so what runs is exactly what was reviewed.
package config

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
)

// Duration is a time.Duration written as "5s" in JSON.
type Duration time.Duration

// UnmarshalJSON parses a Go duration string.
func (d *Duration) UnmarshalJSON(b []byte) error {
	var s string
	if err := json.Unmarshal(b, &s); err != nil {
		return fmt.Errorf("duration must be a string like \"5s\": %w", err)
	}
	v, err := time.ParseDuration(s)
	if err != nil {
		return fmt.Errorf("parsing duration %q: %w", s, err)
	}
	*d = Duration(v)
	return nil
}

// Pinned is a file and its expected sha256.
type Pinned struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

// Engine is the incident engine's operator-facing knobs (see incident.Params). The line itself comes from the
// frozen champion and the artifact, never from here.
type Engine struct {
	OpenAfterS  int     `json:"open_after_s"`
	ClearRatio  float64 `json:"clear_ratio"`
	ClearAfterS int     `json:"clear_after_s"`
	HighRatio   float64 `json:"high_ratio"`
	EvidenceS   int     `json:"evidence_s"`
	TopTags     int     `json:"top_tags"`
	Parity      bool    `json:"parity"` // reproduce Phase 3's raw alarm runs (ignores the knobs above)
}

// Source is where a plant's frames come from.
type Source struct {
	Kind     string  `json:"kind"` // parquet | synth
	SplitDir string  `json:"split_dir"`
	Speed    float64 `json:"speed"` // 1 = real time, 0 = as fast as possible
	// synth only
	Frames      int     `json:"frames"`
	Seed        uint64  `json:"seed"`
	StartMS     int64   `json:"start_ts_ms"`
	AttackFrom  int     `json:"attack_from"`
	AttackEvery int     `json:"attack_every"`
	AttackLen   int     `json:"attack_len"`
	Offset      float64 `json:"offset"`
	Noise       float64 `json:"noise"`
}

// Maintenance is a suppression window in RFC 3339.
type Maintenance struct {
	Start  time.Time `json:"start"`
	End    time.Time `json:"end"`
	Reason string    `json:"reason"`
}

// Plant is one monitored stream.
type Plant struct {
	ID          string        `json:"id"`
	Source      Source        `json:"source"`
	Maintenance []Maintenance `json:"maintenance"`
}

// Route is a delivery destination.
type Route struct {
	Name        string          `json:"name"`
	URL         string          `json:"url"`
	Severities  []string        `json:"severities"`
	Kinds       []incident.Kind `json:"kinds"`
	Timeout     Duration        `json:"timeout"`
	MaxAttempts int             `json:"max_attempts"`
}

// Config is the whole file.
type Config struct {
	DatasetVersion  string   `json:"dataset_version"`
	Artifact        Pinned   `json:"artifact"`
	Frozen          Pinned   `json:"frozen"`
	StorePath       string   `json:"store_path"`
	HTTPAddr        string   `json:"http_addr"`
	Engine          Engine   `json:"engine"`
	QueueFrames     int      `json:"queue_frames"`
	Overflow        string   `json:"overflow"` // block | shed
	ShedAfter       Duration `json:"shed_after"`
	CheckpointEvery int      `json:"checkpoint_every"`
	WriteBatch      int      `json:"write_batch"`
	ExitWhenDone    bool     `json:"exit_when_done"` // batch replay: exit once every source has ended
	Plants          []Plant  `json:"plants"`
	Routes          []Route  `json:"routes"`
	RetryBase       Duration `json:"retry_base"`
	RetryMax        Duration `json:"retry_max"`
	LogLevel        string   `json:"log_level"`
}

// Load reads and validates a config file, filling defaults.
func Load(path string) (*Config, error) {
	b, err := os.ReadFile(path) //nolint:gosec // operator-supplied path
	if err != nil {
		return nil, fmt.Errorf("reading config: %w", err)
	}
	c := Config{
		HTTPAddr: "127.0.0.1:8080", QueueFrames: 1024, Overflow: "block", ShedAfter: Duration(5 * time.Second),
		CheckpointEvery: 30, WriteBatch: 64, RetryBase: Duration(time.Second), RetryMax: Duration(5 * time.Minute),
		Engine: Engine{OpenAfterS: 5, ClearRatio: 0.8, ClearAfterS: 120, HighRatio: 2, EvidenceS: 60, TopTags: 5},
	}
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&c); err != nil {
		return nil, fmt.Errorf("decoding config %s: %w", path, err)
	}
	if err := c.validate(); err != nil {
		return nil, fmt.Errorf("config %s: %w", path, err)
	}
	return &c, nil
}

func (c *Config) validate() error {
	var errs []error
	if c.DatasetVersion == "" {
		errs = append(errs, errors.New("dataset_version is required"))
	}
	if c.Artifact.Path == "" || c.Artifact.SHA256 == "" || c.Frozen.Path == "" || c.Frozen.SHA256 == "" {
		errs = append(errs, errors.New("artifact and frozen need path and sha256"))
	}
	if c.StorePath == "" {
		errs = append(errs, errors.New("store_path is required"))
	}
	if c.Overflow != "block" && c.Overflow != "shed" {
		errs = append(errs, errors.New("overflow must be block or shed"))
	}
	if c.QueueFrames < 1 || c.CheckpointEvery < 1 || c.WriteBatch < 1 {
		errs = append(errs, errors.New("queue_frames, checkpoint_every and write_batch must be >= 1"))
	}
	if len(c.Plants) == 0 {
		errs = append(errs, errors.New("no plants"))
	}
	seen := map[string]bool{}
	for _, p := range c.Plants {
		if p.ID == "" || seen[p.ID] {
			errs = append(errs, fmt.Errorf("plant id %q is empty or repeated", p.ID))
		}
		seen[p.ID] = true
		switch p.Source.Kind {
		case "parquet":
			if p.Source.SplitDir == "" {
				errs = append(errs, fmt.Errorf("plant %s: parquet source needs split_dir", p.ID))
			}
		case "synth":
		default:
			errs = append(errs, fmt.Errorf("plant %s: source kind %q (parquet | synth)", p.ID, p.Source.Kind))
		}
		if p.Source.Speed < 0 {
			errs = append(errs, fmt.Errorf("plant %s: speed must be >= 0", p.ID))
		}
		for _, m := range p.Maintenance {
			if !m.End.After(m.Start) {
				errs = append(errs, fmt.Errorf("plant %s: maintenance window ends before it starts", p.ID))
			}
		}
	}
	names := map[string]bool{}
	for _, r := range c.Routes {
		if r.Name == "" || names[r.Name] || r.URL == "" || len(r.Severities) == 0 {
			errs = append(errs, fmt.Errorf("route %q needs a unique name, url and severities", r.Name))
		}
		names[r.Name] = true
		if r.Timeout <= 0 {
			errs = append(errs, fmt.Errorf("route %s: timeout must be > 0", r.Name))
		}
	}
	return errors.Join(errs...)
}

// Params turns the engine config into incident parameters at the given alarm line.
func (e Engine) Params(line float64) incident.Params {
	if e.Parity {
		return incident.Parity(line)
	}
	return incident.Params{
		Line: line, OpenAfterS: e.OpenAfterS, ClearRatio: e.ClearRatio, ClearAfterS: e.ClearAfterS,
		HighRatio: e.HighRatio, EvidenceS: e.EvidenceS,
	}
}
