package scorer

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"slices"
	"sort"
	"strings"
)

// CheckSchemaVersion is the contract of the control checks (contracts/check_scorer, ADR 0030).
const CheckSchemaVersion = "check_scorer.v1"

// maxLagS bounds how much history an artifact can ask every plant to keep.
const maxLagS = 3600

// maxCheckResults is how many checks an alarm names: the worst one, and what else is off.
const maxCheckResults = 3

// CheckArtifact is a check_scorer.v1 file: linear checks on documented control relationships (ADR 0029).
type CheckArtifact struct {
	SchemaVersion   string          `json:"schema_version"`
	ContractVersion string          `json:"contract_version"`
	InputTags       []string        `json:"input_tags"`
	Normal          []TagStatistics `json:"normal"` // one per input tag
	LagsS           []int           `json:"lags_s"`
	SmoothSeconds   int             `json:"smooth_seconds"`
	Checks          []Check         `json:"checks"`
	Provenance      map[string]any  `json:"provenance"`

	// SHA256 of the file bytes, set by LoadCheckArtifact.
	SHA256 string `json:"-"`
}

// TagStatistics is a tag's level in training.
type TagStatistics struct {
	Mean float64 `json:"mean"`
	Std  float64 `json:"std"`
}

// Check predicts one tag from the tags that drive it.
type Check struct {
	Name    string       `json:"name"`
	Loop    string       `json:"loop"`
	Meaning string       `json:"meaning"` // what does not add up when it fails, in words
	Target  string       `json:"target"`
	ChangeS int          `json:"change_s"` // predict how far the target moves in this many seconds; 0: its level
	Inputs  []CheckInput `json:"inputs"`
	Offset  float64      `json:"offset"`
	Low     float64      `json:"low"` // the target's training range
	High    float64      `json:"high"`
	Limit   float64      `json:"limit"` // the largest error on normal days left out of the fit
}

// CheckInput is one driving tag: each lag adds weight x (reading - centre).
type CheckInput struct {
	Tag     string    `json:"tag"`
	Centre  float64   `json:"centre"`
	Weights []float64 `json:"weights"` // one per lag
}

// CheckResult is one check at one second.
type CheckResult struct {
	Check    string  `json:"check"`
	Loop     string  `json:"loop"`
	Meaning  string  `json:"meaning"`
	Ratio    float64 `json:"ratio"` // error over the check's largest normal error
	Tag      string  `json:"tag"`
	Value    float64 `json:"value"`    // the reading this second
	Expected float64 `json:"expected"` // what the check expected it to be
}

// LoadCheckArtifact reads, pins and validates a check_scorer.v1 file.
func LoadCheckArtifact(path, wantSHA256 string) (*CheckArtifact, error) {
	b, sum, err := readPinned(path, wantSHA256)
	if err != nil {
		return nil, err
	}
	var a CheckArtifact
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&a); err != nil {
		return nil, fmt.Errorf("decoding %s: %w", path, err)
	}
	a.SHA256 = sum
	if err := a.validate(); err != nil {
		return nil, fmt.Errorf("%s: %w", path, err)
	}
	return &a, nil
}

func (a *CheckArtifact) validate() error {
	if a.SchemaVersion != CheckSchemaVersion {
		return fmt.Errorf("schema_version %q, want %q", a.SchemaVersion, CheckSchemaVersion)
	}
	if !strings.HasPrefix(a.ContractVersion, "1.") {
		return fmt.Errorf("contract_version %q: this build reads 1.x", a.ContractVersion)
	}
	if len(a.Normal) != len(a.InputTags) {
		return fmt.Errorf("normal has %d entries for %d input tags", len(a.Normal), len(a.InputTags))
	}
	if len(a.LagsS) == 0 || a.SmoothSeconds < 1 || len(a.Checks) == 0 {
		return errors.New("needs lags_s, smooth_seconds >= 1 and at least one check")
	}
	for _, lag := range a.LagsS {
		if lag < 0 || lag > maxLagS {
			return fmt.Errorf("lag %d s is outside 0..%d", lag, maxLagS)
		}
	}
	input := make(map[string]bool, len(a.InputTags))
	for _, t := range a.InputTags {
		if input[t] {
			return fmt.Errorf("input tag %q is listed twice", t)
		}
		input[t] = true
	}
	for _, c := range a.Checks {
		if err := c.validate(input, len(a.LagsS)); err != nil {
			return fmt.Errorf("check %q: %w", c.Name, err)
		}
	}
	return nil
}

func (c *Check) validate(input map[string]bool, lags int) error {
	if c.Name == "" || c.Loop == "" || c.Meaning == "" {
		return errors.New("needs a name, a loop and a meaning")
	}
	if !input[c.Target] {
		return fmt.Errorf("target %q is not an input tag", c.Target)
	}
	if c.ChangeS < 0 || c.ChangeS > maxLagS {
		return fmt.Errorf("change_s %d is outside 0..%d", c.ChangeS, maxLagS)
	}
	if !(c.Limit > 0) || !(c.Low <= c.High) {
		return errors.New("needs limit > 0 and low <= high")
	}
	if len(c.Inputs) == 0 {
		return errors.New("no inputs")
	}
	for _, in := range c.Inputs {
		if !input[in.Tag] {
			return fmt.Errorf("input %q is not an input tag", in.Tag)
		}
		if len(in.Weights) != lags {
			return fmt.Errorf("input %q has %d weights for %d lags", in.Tag, len(in.Weights), lags)
		}
	}
	return nil // JSON cannot carry NaN or infinity, so every number is finite
}

// DatasetVersion is the release the checks were fitted on ("" if the producer did not record it).
func (a *CheckArtifact) DatasetVersion() string { return a.text("dataset_version") }

// ChecksSHA256 is the hash of the list of checks the artifact was fitted from.
func (a *CheckArtifact) ChecksSHA256() string { return a.text("checks_sha256") }

func (a *CheckArtifact) text(key string) string {
	v, _ := a.Provenance[key].(string)
	return v
}

// ChecksFrozen is the alarm rule of the control checks (evals/frozen/hai-checks.json, ADR 0029).
type ChecksFrozen struct {
	SourceRunID  string  `json:"source_run_id"`
	GitSHA       string  `json:"git_sha"`
	ChecksSHA256 string  `json:"checks_sha256"` // of the list of checks the line was chosen for
	Line         float64 `json:"line"`          // alarm above this many times a check's largest normal error
	HoldS        int     `json:"hold_s"`        // the alarm stays on this long after the last second above the line

	FileSHA256 string `json:"-"`
}

// LoadChecksFrozen reads and pins the alarm rule.
func LoadChecksFrozen(path, wantSHA256 string) (*ChecksFrozen, error) {
	b, sum, err := readPinned(path, wantSHA256)
	if err != nil {
		return nil, err
	}
	var f ChecksFrozen
	dec := json.NewDecoder(bytes.NewReader(b))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&f); err != nil {
		return nil, fmt.Errorf("decoding %s: %w", path, err)
	}
	if !(f.Line > 0) || f.HoldS < 0 || f.ChecksSHA256 == "" {
		return nil, fmt.Errorf("%s: needs line > 0, hold_s >= 0 and checks_sha256", path)
	}
	f.FileSHA256 = sum
	return &f, nil
}

// PinnedSchema returns the schema_version of a pinned artifact, to tell which model it holds.
func PinnedSchema(path, wantSHA256 string) (string, error) {
	b, _, err := readPinned(path, wantSHA256)
	if err != nil {
		return "", err
	}
	var head struct {
		SchemaVersion string `json:"schema_version"`
	}
	if err := json.Unmarshal(b, &head); err != nil {
		return "", fmt.Errorf("decoding %s: %w", path, err)
	}
	return head.SchemaVersion, nil
}

// CheckModel is a ready-to-run set of control checks: Python's CheckSet.ratios, one second at a time.
type CheckModel struct {
	inputTags []string
	normals   []Normal
	used      []int // frame position of each tag the checks read
	checks    []boundCheck
	lags      []int
	smooth    int
	span      int     // seconds of readings a prediction reaches back over, this one included
	line      float64 // a check has failed above this many times its largest normal error
}

// boundCheck is a check with its tags looked up as positions in CheckModel.used.
type boundCheck struct {
	Check

	target int
	inputs []int
}

// NewCheckModel binds an artifact to its input tag order. line is the frozen alarm line: it decides which checks an
// alarm names, never the score.
func NewCheckModel(a *CheckArtifact, line float64) *CheckModel {
	m := &CheckModel{inputTags: a.InputTags, lags: a.LagsS, smooth: a.SmoothSeconds, span: slices.Max(a.LagsS) + 1,
		line: line}
	slot := map[string]int{}
	bind := func(tag string) int {
		if i, ok := slot[tag]; ok {
			return i
		}
		slot[tag] = len(m.used)
		m.used = append(m.used, slices.Index(a.InputTags, tag)) // validate() guarantees presence
		return slot[tag]
	}
	for _, c := range a.Checks {
		b := boundCheck{Check: c, target: bind(c.Target)}
		for _, in := range c.Inputs {
			b.inputs = append(b.inputs, bind(in.Tag))
		}
		m.checks = append(m.checks, b)
		m.span = max(m.span, c.ChangeS+1)
	}
	for i, t := range a.InputTags {
		_, used := slot[t]
		m.normals = append(m.normals, Normal{Tag: t, Used: used, Mean: a.Normal[i].Mean, Std: a.Normal[i].Std})
	}
	return m
}

// InputTags is the frame layout the model expects.
func (m *CheckModel) InputTags() []string { return m.inputTags }

// Normals is each input tag's training level.
func (m *CheckModel) Normals() []Normal { return m.normals }

// NewStream starts scoring one plant.
func (m *CheckModel) NewStream() Stream {
	return &checkStream{
		m: m, ring: make([]float64, m.span*len(m.used)), errs: make([]float64, m.smooth*len(m.checks)),
		expected: make([]float64, len(m.checks)), ratios: make([]float64, len(m.checks)),
	}
}

// checkStream keeps the readings the predictions reach back over and the last few errors of every check.
type checkStream struct {
	m        *CheckModel
	ring     []float64 // span rows of used tags
	row      int       // where the next second goes
	seen     int       // seconds since the last reset
	errs     []float64 // smooth rows of signed errors
	errRow   int
	errSeen  int
	expected []float64
	ratios   []float64
}

// Reset starts a new track.
func (s *checkStream) Reset() { s.row, s.seen, s.errRow, s.errSeen = 0, 0, 0, 0 }

// at is the reading of a used tag `lag` seconds ago.
func (s *checkStream) at(lag, tag int) float64 {
	return s.ring[((s.row-1-lag+2*s.m.span)%s.m.span)*len(s.m.used)+tag]
}

// Push scores one second: the largest error over any check's own limit. There is no score (NaN) until the
// readings reach far enough back, nor when a tag the checks read is missing. A missing second leaves a hole in the
// history, so scoring starts over after it.
func (s *checkStream) Push(values []float64, top int) Result {
	m := s.m
	if len(values) != len(m.inputTags) {
		s.Reset()
		return Result{Score: math.NaN()}
	}
	for i, j := range m.used {
		v := values[j]
		if math.IsNaN(v) || math.IsInf(v, 0) {
			s.Reset()
			return Result{Score: math.NaN()}
		}
		s.ring[s.row*len(m.used)+i] = v
	}
	s.row = (s.row + 1) % m.span
	if s.seen++; s.seen < m.span {
		return Result{Score: math.NaN()}
	}
	for i := range m.checks {
		s.expected[i] = s.expect(&m.checks[i])
		s.errs[s.errRow*len(m.checks)+i] = s.at(0, m.checks[i].target) - s.expected[i]
	}
	s.errRow = (s.errRow + 1) % m.smooth
	// Python leaves out the first smooth_seconds errors of a track; so does this.
	if s.errSeen++; s.errSeen <= m.smooth {
		return Result{Score: math.NaN()}
	}
	best := 0.0
	for i := range m.checks {
		var sum float64
		for r := range m.smooth { // oldest first, so a restored stream rounds the same way
			sum += s.errs[(s.errRow+r)%m.smooth*len(m.checks)+i]
		}
		s.ratios[i] = math.Abs(sum/float64(m.smooth)) / m.checks[i].Limit
		best = max(best, s.ratios[i])
	}
	if math.IsNaN(best) || math.IsInf(best, 0) { // overflowing input: no score, never an unencodable +Inf
		s.Reset()
		return Result{Score: math.NaN()}
	}
	if top <= 0 {
		return Result{Score: best}
	}
	return s.explain(best, top)
}

// expect is what the check says its target should read this second. A valve at its stop cannot follow the
// formula any further, so nothing is expected beyond the training range unless the target itself went there.
func (s *checkStream) expect(c *boundCheck) float64 {
	out := c.Offset
	if c.ChangeS > 0 {
		out += s.at(c.ChangeS, c.target)
	}
	for k, in := range c.Inputs {
		for l, lag := range s.m.lags {
			out += in.Weights[l] * (s.at(lag, c.inputs[k]) - in.Centre)
		}
	}
	observed := s.at(0, c.target)
	return min(max(out, min(c.Low, observed)), max(c.High, observed))
}

// explain names the worst check and any others above the line, and the tags they compare.
func (s *checkStream) explain(best float64, top int) Result {
	order := make([]int, len(s.m.checks))
	for i := range order {
		order[i] = i
	}
	sort.SliceStable(order, func(a, b int) bool { return s.ratios[order[a]] > s.ratios[order[b]] })
	out := Result{Score: best}
	named := map[int]bool{}
	for _, i := range order {
		if s.ratios[i] <= s.m.line && len(out.Checks) > 0 {
			break
		}
		c := &s.m.checks[i]
		if len(out.Checks) < maxCheckResults {
			out.Checks = append(out.Checks, CheckResult{Check: c.Name, Loop: c.Loop, Meaning: c.Meaning,
				Ratio: s.ratios[i], Tag: c.Target, Value: s.at(0, c.target), Expected: s.expected[i]})
		}
		for _, tag := range append([]int{c.target}, c.inputs...) {
			if len(out.Top) == top || named[tag] {
				continue
			}
			named[tag] = true
			n := s.m.normals[s.m.used[tag]]
			out.Top = append(out.Top, Contribution{Tag: n.Tag, Z: s.ratios[i], Value: new(s.at(0, tag)),
				NormalMean: new(n.Mean), NormalStd: new(n.Std)})
		}
	}
	return out
}

// checkState is the checkpointed form of a stream, oldest second first.
type checkState struct {
	Readings [][]float64 `json:"readings"` // up to span seconds of the used tags
	Errors   [][]float64 `json:"errors"`   // up to smooth seconds of every check's signed error
	Scoring  bool        `json:"scoring"`  // past the first smooth seconds of errors
}

// State snapshots the stream.
func (s *checkStream) State() (json.RawMessage, error) {
	st := checkState{
		Readings: tail(s.ring, len(s.m.used), s.row, min(s.seen, s.m.span)),
		Errors:   tail(s.errs, len(s.m.checks), s.errRow, min(s.errSeen, s.m.smooth)),
		Scoring:  s.errSeen > s.m.smooth,
	}
	b, err := json.Marshal(st)
	if err != nil {
		return nil, fmt.Errorf("encoding check state: %w", err)
	}
	return b, nil
}

// tail is the last n rows of a ring whose next row goes to `next`, oldest first.
func tail(ring []float64, width, next, n int) [][]float64 {
	rows := len(ring) / width
	out := make([][]float64, n)
	for i := range out {
		r := (next - n + i + rows) % rows
		out[i] = ring[r*width : (r+1)*width]
	}
	return out
}

// Restore loads a snapshot taken from a stream of the same model.
func (s *checkStream) Restore(b json.RawMessage) error {
	var st checkState
	if err := json.Unmarshal(b, &st); err != nil {
		return fmt.Errorf("decoding check state: %w", err)
	}
	if len(st.Readings) > s.m.span || len(st.Errors) > s.m.smooth || (st.Scoring && len(st.Errors) < s.m.smooth) {
		return fmt.Errorf("check state has %d readings and %d errors for a model of %d and %d", len(st.Readings),
			len(st.Errors), s.m.span, s.m.smooth)
	}
	s.Reset()
	for i, r := range st.Readings {
		if len(r) != len(s.m.used) {
			return fmt.Errorf("check state has %d tags, the model reads %d", len(r), len(s.m.used))
		}
		copy(s.ring[i*len(r):], r)
	}
	for i, r := range st.Errors {
		if len(r) != len(s.m.checks) {
			return fmt.Errorf("check state has %d checks, the model has %d", len(r), len(s.m.checks))
		}
		copy(s.errs[i*len(r):], r)
	}
	s.seen, s.row = len(st.Readings), len(st.Readings)%s.m.span
	s.errSeen, s.errRow = len(st.Errors), len(st.Errors)%s.m.smooth
	if st.Scoring {
		s.errSeen++
	}
	return nil
}
