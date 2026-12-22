package scorer

import (
	"encoding/json"
	"fmt"
	"math"
	"sort"
)

// Model is a ready-to-run PCA scorer: Python's PCADetector.score on Normaliser.transform output.
// It is read-only after construction and safe to share between goroutines.
type Model struct {
	idx      []int // position of each used tag in the input frame
	tags     []string
	mean     []float64
	std      []float64
	pmean    []float64
	comps    [][]float64 // k x n
	scale    []float64
	Smooth   int
	Anchor   float64
	nInput   int
	inputTag []string
	normals  []Normal
}

// NewModel binds an artifact to its input tag order.
func NewModel(a *Artifact) (*Model, error) {
	pos := make(map[string]int, len(a.InputTags))
	for i, t := range a.InputTags {
		if _, dup := pos[t]; dup {
			return nil, fmt.Errorf("input tag %q is listed twice", t)
		}
		pos[t] = i
	}
	idx := make([]int, len(a.Tags))
	for i, t := range a.Tags {
		idx[i] = pos[t] // validate() guarantees presence
	}
	normals := make([]Normal, len(a.InputTags))
	for j, t := range a.InputTags {
		normals[j].Tag = t
	}
	for i, j := range idx {
		normals[j].Used, normals[j].Mean, normals[j].Std = true, a.Normaliser.Mean[i], a.Normaliser.Std[i]
	}
	return &Model{
		idx: idx, tags: a.Tags, mean: a.Normaliser.Mean, std: a.Normaliser.Std, pmean: a.PCA.Mean,
		comps: a.PCA.Components, scale: a.ResidualScale, Smooth: a.SmoothSeconds, Anchor: a.Anchor,
		nInput: len(a.InputTags), inputTag: a.InputTags, normals: normals,
	}, nil
}

// InputTags is the frame layout the model expects.
func (m *Model) InputTags() []string { return m.inputTag }

// Normals is each input tag's training level.
func (m *Model) Normals() []Normal { return m.normals }

// NewStream starts scoring one plant.
func (m *Model) NewStream() Stream { return &pcaStream{m: m, sm: NewSmoother(m.Smooth)} }

// pcaStream is the PCA score, smoothed.
type pcaStream struct {
	m  *Model
	sm *Smoother
}

func (s *pcaStream) Push(values []float64, top int) Result {
	raw, tags := s.m.Raw(values, top)
	return Result{Score: s.sm.Push(raw), Top: tags}
}

func (s *pcaStream) Reset() { s.sm.Reset() }

func (s *pcaStream) State() (json.RawMessage, error) {
	b, err := json.Marshal(s.sm.State())
	if err != nil {
		return nil, fmt.Errorf("encoding smoother state: %w", err)
	}
	return b, nil
}

func (s *pcaStream) Restore(b json.RawMessage) error {
	var st SmootherState
	if err := json.Unmarshal(b, &st); err != nil {
		return fmt.Errorf("decoding smoother state: %w", err)
	}
	return s.sm.Restore(st)
}

// Contribution is one tag's normalised residual, the evidence for why a second scored high, with the raw
// reading and the tag's normal band (the training mean and standard deviation, in the tag's own unit), so a
// reader can say "FCV03 read 71.2 % against a normal 48.0 ± 3.1 %" without the raw data. The three are nil
// in a 1.0 event, which never carried them: absent, never a made-up 0.
type Contribution struct {
	Tag        string   `json:"tag"`
	Z          float64  `json:"z"`                     // |residual| / residual_scale
	Value      *float64 `json:"value,omitempty"`       // raw reading this second
	NormalMean *float64 `json:"normal_mean,omitempty"` // training mean
	NormalStd  *float64 `json:"normal_std,omitempty"`  // training standard deviation
}

// Raw scores one frame: max over tags of |z - recon(z)| / scale. NaN if any used tag is missing.
// It also returns the top `top` tags by contribution (nil when top is 0).
func (m *Model) Raw(values []float64, top int) (float64, []Contribution) {
	if len(values) != m.nInput {
		return math.NaN(), nil
	}
	n := len(m.idx)
	c := make([]float64, n)
	z := make([]float64, n)
	for i, j := range m.idx {
		v := values[j]
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return math.NaN(), nil
		}
		z[i] = (v - m.mean[i]) / m.std[i]
		c[i] = z[i] - m.pmean[i]
	}
	// recon = (c . C^T) . C + pmean ; residual = z - recon
	recon := make([]float64, n)
	for _, comp := range m.comps {
		var t float64
		for i := range n {
			t += c[i] * comp[i]
		}
		for i := range n {
			recon[i] += t * comp[i]
		}
	}
	best := 0.0
	norm := make([]float64, n)
	for i := range n {
		r := math.Abs(z[i]-(recon[i]+m.pmean[i])) / m.scale[i]
		norm[i] = r
		best = max(best, r)
	}
	if math.IsInf(best, 0) || math.IsNaN(best) { // overflowing input: no score, never an unencodable +Inf
		return math.NaN(), nil
	}
	if top <= 0 {
		return best, nil
	}
	order := make([]int, n)
	for i := range order {
		order[i] = i
	}
	sort.SliceStable(order, func(a, b int) bool { return norm[order[a]] > norm[order[b]] })
	top = min(top, n)
	out := make([]Contribution, top)
	for k := range top {
		i := order[k]
		out[k] = Contribution{Tag: m.tags[i], Z: norm[i], Value: new(values[m.idx[i]]), NormalMean: new(m.mean[i]),
			NormalStd: new(m.std[i])}
	}
	return best, out
}

// Smoother is Python's causal_moving_average, one second at a time: the mean of the valid raw scores in the
// last W seconds, NaN when the current second has no score. Reset it at every stream gap (a new track).
type Smoother struct {
	buf  []float64 // ring of the last W raw scores, NaN for none
	next int
	n    int // seconds seen since the last reset, capped at W
}

// NewSmoother makes a smoother over w seconds.
func NewSmoother(w int) *Smoother {
	s := &Smoother{buf: make([]float64, w)}
	s.Reset()
	return s
}

// Reset starts a new track.
func (s *Smoother) Reset() {
	for i := range s.buf {
		s.buf[i] = math.NaN()
	}
	s.next, s.n = 0, 0
}

// Push adds one raw score and returns the smoothed score for this second.
func (s *Smoother) Push(raw float64) float64 {
	s.buf[s.next] = raw
	s.next = (s.next + 1) % len(s.buf)
	s.n = min(s.n+1, len(s.buf))
	if math.IsNaN(raw) {
		return math.NaN()
	}
	var sum float64
	var count int
	// Oldest first, as Python's cumulative sum adds them, to keep rounding close.
	for k := len(s.buf) - s.n; k < len(s.buf); k++ {
		v := s.buf[(s.next+k)%len(s.buf)]
		if !math.IsNaN(v) {
			sum += v
			count++
		}
	}
	if math.IsInf(sum, 0) { // readings near the largest float64: no score, never an unencodable +Inf
		return math.NaN()
	}
	return sum / float64(count)
}

// SmootherState is the checkpointed form of a Smoother. NaN is stored as null.
type SmootherState struct {
	Values []NullFloat `json:"values"` // oldest first, at most W
}

// State snapshots the smoother.
func (s *Smoother) State() SmootherState {
	out := make([]NullFloat, 0, s.n)
	for k := len(s.buf) - s.n; k < len(s.buf); k++ {
		out = append(out, NullFloat(s.buf[(s.next+k)%len(s.buf)]))
	}
	return SmootherState{Values: out}
}

// Restore loads a snapshot taken from a smoother of the same width.
func (s *Smoother) Restore(st SmootherState) error {
	if len(st.Values) > len(s.buf) {
		return fmt.Errorf("smoother state has %d values for width %d", len(st.Values), len(s.buf))
	}
	s.Reset()
	for _, v := range st.Values {
		s.buf[s.next] = float64(v)
		s.next = (s.next + 1) % len(s.buf)
		s.n++
	}
	return nil
}

// NullFloat is a float64 whose NaN round-trips through JSON as null.
type NullFloat float64

// MarshalJSON writes NaN and infinities as null.
func (f NullFloat) MarshalJSON() ([]byte, error) {
	v := float64(f)
	if math.IsNaN(v) || math.IsInf(v, 0) {
		return []byte("null"), nil
	}
	b, err := json.Marshal(v)
	if err != nil {
		return nil, fmt.Errorf("marshalling float: %w", err)
	}
	return b, nil
}

// UnmarshalJSON reads null as NaN.
func (f *NullFloat) UnmarshalJSON(b []byte) error {
	if string(b) == "null" {
		*f = NullFloat(math.NaN())
		return nil
	}
	var v float64
	if err := json.Unmarshal(b, &v); err != nil {
		return fmt.Errorf("unmarshalling float: %w", err)
	}
	*f = NullFloat(v)
	return nil
}

// Basis exposes the model's numbers for the synthetic source (load and chaos tests).
func (m *Model) Basis() (idx []int, mean, std, pmean []float64, comps [][]float64, scale []float64) {
	return m.idx, m.mean, m.std, m.pmean, m.comps, m.scale
}
