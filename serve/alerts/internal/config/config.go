// Package config reads the service's JSON config. Every file the service trusts (model artifact, frozen
// params) is pinned by sha256 here, so what runs is exactly what was reviewed.
package config

import (
	"bytes"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net"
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
	MergeGapS   int     `json:"merge_gap_s"`
	HoldOnNaN   bool    `json:"hold_on_nan"`
	Parity      bool    `json:"parity"` // reproduce Phase 3's raw alarm runs (ignores the knobs above)
}

// Token is an API credential: a name, the sha256 (hex) of the bearer token, and its scope. SHA256Env names an
// environment variable that holds the hash instead, so a committed config carries no credential.
type Token struct {
	Name      string `json:"name"`
	SHA256    string `json:"sha256"`
	SHA256Env string `json:"sha256_env"`
	Scope     string `json:"scope"` // read | ack | annotate
}

// Auth lists the API tokens. Empty means no authentication, which is only allowed on a loopback address.
type Auth struct {
	Tokens []Token `json:"tokens"`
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

// Champion is a calibrated model: scorer artifact and frozen params (whose k sets the alarm line), each
// pinned by sha256, for one HAI release or one site.
type Champion struct {
	DatasetVersion string `json:"dataset_version"`
	Artifact       Pinned `json:"artifact"`
	Frozen         Pinned `json:"frozen"`
}

// Plant is one monitored stream.
type Plant struct {
	ID string `json:"id"`
	// TimeZone is the plant's own IANA time zone ("Asia/Seoul"), shown by GET /plants. Optional.
	TimeZone    string        `json:"time_zone"`
	Source      Source        `json:"source"`
	Maintenance []Maintenance `json:"maintenance"`
	// Champion calibrates this site: its own scorer, frozen params and line. Omitted: the global champion.
	Champion *Champion `json:"champion,omitempty"`
}

// ChampionFor returns the champion that scores a plant.
func (c *Config) ChampionFor(p Plant) Champion {
	if p.Champion != nil {
		return *p.Champion
	}
	return Champion{DatasetVersion: c.DatasetVersion, Artifact: c.Artifact, Frozen: c.Frozen}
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
	Auth            Auth     `json:"auth"`
	// HistoryS is how many seconds of readings each plant keeps in memory for charts (about 1.2 MB per
	// plant-hour for 79 tags, doubled by the garbage collector: see ADR 0024 before raising it); 0 keeps none.
	HistoryS int `json:"history_s"`
	// TagDictionary is a JSON file describing each tag (what it measures, unit, range), served on
	// GET /plants/{id}/tags. Optional: without it tags carry only the model's normal band.
	TagDictionary string `json:"tag_dictionary"`
}

// maxTopTags keeps an alarm short enough to read.
const maxTopTags = 20

// maxHistoryS is two days: longer history belongs in a historian, not in this process's memory.
const maxHistoryS = 48 * 3600

// Load reads and validates a config file, filling defaults.
func Load(path string) (*Config, error) {
	b, err := os.ReadFile(path) //nolint:gosec // operator-supplied path
	if err != nil {
		return nil, fmt.Errorf("reading config: %w", err)
	}
	c := Config{
		HTTPAddr: "127.0.0.1:8080", QueueFrames: 1024, Overflow: "block", ShedAfter: Duration(5 * time.Second),
		CheckpointEvery: 30, WriteBatch: 64, RetryBase: Duration(time.Second), RetryMax: Duration(5 * time.Minute),
		HistoryS: 4 * 3600,
		Engine: Engine{OpenAfterS: 5, ClearRatio: 0.8, ClearAfterS: 120, HighRatio: 2, EvidenceS: 60, TopTags: 5,
			MergeGapS: 300, HoldOnNaN: true},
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
	if c.Overflow == "shed" && c.ShedAfter <= 0 {
		errs = append(errs, errors.New("shed_after must be > 0 with overflow shed"))
	}
	if c.RetryBase <= 0 || c.RetryMax < c.RetryBase {
		errs = append(errs, errors.New("need 0 < retry_base <= retry_max"))
	}
	if err := c.Engine.Params(1).Validate(); err != nil && !c.Engine.Parity {
		errs = append(errs, fmt.Errorf("engine: %w", err))
	}
	errs = append(errs, c.validateAuth()...)
	if c.QueueFrames < 1 || c.CheckpointEvery < 1 || c.WriteBatch < 1 {
		errs = append(errs, errors.New("queue_frames, checkpoint_every and write_batch must be >= 1"))
	}
	if c.Engine.TopTags < 1 || c.Engine.TopTags > maxTopTags { // an alarm that names nothing cannot be explained
		errs = append(errs, fmt.Errorf("top_tags must be in 1..%d", maxTopTags))
	}
	if c.HistoryS < 0 || c.HistoryS > maxHistoryS {
		errs = append(errs, fmt.Errorf("history_s must be in 0..%d", maxHistoryS))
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
		// "Local" would name this server's zone, which means nothing to a client.
		if _, err := time.LoadLocation(p.TimeZone); err != nil || p.TimeZone == "Local" {
			errs = append(errs, fmt.Errorf("plant %s: time_zone %q is not an IANA name", p.ID, p.TimeZone))
		}
		if p.Source.Speed < 0 {
			errs = append(errs, fmt.Errorf("plant %s: speed must be >= 0", p.ID))
		}
		if ch := p.Champion; ch != nil && (ch.DatasetVersion == "" || ch.Artifact.Path == "" ||
			ch.Artifact.SHA256 == "" || ch.Frozen.Path == "" || ch.Frozen.SHA256 == "") {
			errs = append(errs, fmt.Errorf("plant %s: champion needs dataset_version and pinned artifact and frozen", p.ID))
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
		for _, sev := range r.Severities {
			if sev != incident.Low && sev != incident.High {
				errs = append(errs, fmt.Errorf("route %s: severity %q (low | high)", r.Name, sev))
			}
		}
		for _, k := range r.Kinds {
			switch k {
			case incident.Opened, incident.Reopened, incident.Escalated, incident.Cleared:
			default: // acknowledgements are operator actions, never routed
				errs = append(errs, fmt.Errorf("route %s: kind %q (opened | reopened | escalated | cleared)", r.Name, k))
			}
		}
	}
	return errors.Join(errs...)
}

func (c *Config) validateAuth() []error {
	var errs []error
	if len(c.Auth.Tokens) == 0 {
		host, _, err := net.SplitHostPort(c.HTTPAddr)
		ip := net.ParseIP(host)
		if err != nil || (host != "localhost" && (ip == nil || !ip.IsLoopback())) {
			errs = append(errs, fmt.Errorf("http_addr %q is not loopback: configure auth.tokens", c.HTTPAddr))
		}
	}
	names := map[string]bool{}
	for i := range c.Auth.Tokens {
		t := &c.Auth.Tokens[i]
		if t.SHA256Env != "" {
			if t.SHA256 != "" {
				errs = append(errs, fmt.Errorf("token %s: sha256 or sha256_env, not both", t.Name))
				continue
			}
			if t.SHA256 = os.Getenv(t.SHA256Env); t.SHA256 == "" {
				errs = append(errs, fmt.Errorf("token %s: %s is not set", t.Name, t.SHA256Env))
				continue
			}
		}
		if t.Name == "" || names[t.Name] {
			errs = append(errs, fmt.Errorf("token name %q is empty or repeated", t.Name))
		}
		names[t.Name] = true
		if b, err := hex.DecodeString(t.SHA256); err != nil || len(b) != 32 {
			errs = append(errs, fmt.Errorf("token %s: sha256 must be 64 hex characters (the hash, never the token)", t.Name))
		}
		if t.Scope != "read" && t.Scope != "ack" && t.Scope != "annotate" {
			errs = append(errs, fmt.Errorf("token %s: scope %q (read | ack | annotate)", t.Name, t.Scope))
		}
	}
	return errs
}

// Params turns the engine config into incident parameters at the given alarm line.
func (e Engine) Params(line float64) incident.Params {
	if e.Parity {
		return incident.Parity(line)
	}
	return incident.Params{
		Line: line, OpenAfterS: e.OpenAfterS, ClearRatio: e.ClearRatio, ClearAfterS: e.ClearAfterS,
		HighRatio: e.HighRatio, EvidenceS: e.EvidenceS, MergeGapS: e.MergeGapS, HoldOnNaN: e.HoldOnNaN,
	}
}
