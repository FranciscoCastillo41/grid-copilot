package source

import (
	"context"
	"math/rand/v2"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/frame"
)

// Synth is a deterministic synthetic plant for load and chaos tests. Normal seconds lie on the PCA subspace
// (residual ~ Noise), so they score low; during an attack one tag is pushed `Offset` residual-scales off it.
// Same seed, same frames: a restarted run reproduces exactly the frames it lost.
type Synth struct {
	Plant       string
	Basis       Basis
	Start       int64 // first timestamp, UTC ms
	Frames      int   // total seconds; 0 means forever
	Speed       float64
	Seed        uint64
	AttackFrom  int // attack i covers seconds [AttackFrom + i*AttackEvery, + AttackLen)
	AttackEvery int
	AttackLen   int
	Offset      float64
	Noise       float64
	Now         func() time.Time
	Sleep       func(ctx context.Context, d time.Duration) error

	targets []int // tags an attack can push off the PCA subspace (set by NewSynth)
}

// Basis is what Synth needs from the model to build realistic frames (see scorer.Model.Basis).
type Basis struct {
	NInput int
	Idx    []int // used tag -> input position
	Mean   []float64
	Std    []float64
	PMean  []float64
	Comps  [][]float64
	Scale  []float64
}

// Attacking reports whether second i (from Start) is inside an injected attack.
func (s *Synth) Attacking(i int) bool {
	if s.AttackEvery <= 0 || i < s.AttackFrom {
		return false
	}
	return (i-s.AttackFrom)%s.AttackEvery < s.AttackLen
}

// FrameAt builds second i. It depends only on (Seed, i), so it can be regenerated after a restart.
func (s *Synth) FrameAt(i int) []float64 {
	rng := rand.New(rand.NewPCG(s.Seed, uint64(i))) //nolint:gosec // test data, not security
	b := s.Basis
	n := len(b.Idx)
	z := make([]float64, n)
	copy(z, b.PMean)
	for _, comp := range b.Comps {
		w := rng.NormFloat64()
		for k := range n {
			z[k] += w * comp[k]
		}
	}
	for k := range n {
		z[k] += s.Noise * b.Scale[k] * rng.NormFloat64()
	}
	if s.Attacking(i) {
		k := s.targets[((i-s.AttackFrom)/s.AttackEvery)%len(s.targets)]
		z[k] += s.Offset * b.Scale[k]
	}
	values := make([]float64, b.NInput)
	for k, j := range b.Idx {
		values[j] = z[k]*b.Std[k] + b.Mean[k]
	}
	return values
}

// Run emits seconds after the checkpoint, paced by Speed (0 = as fast as possible).
func (s *Synth) Run(ctx context.Context, after int64, emit Emit) error {
	first := 0
	if after >= s.Start {
		first = int((after-s.Start)/frame.StepMS) + 1
	}
	start := s.Now()
	for i := first; s.Frames == 0 || i < s.Frames; i++ {
		if s.Speed > 0 {
			due := start.Add(time.Duration(float64(i-first) * float64(time.Second) / s.Speed))
			if err := s.Sleep(ctx, due.Sub(s.Now())); err != nil {
				return err
			}
		} else if err := ctx.Err(); err != nil {
			return err
		}
		f := frame.Frame{Plant: s.Plant, TS: s.Start + int64(i)*frame.StepMS, Values: s.FrameAt(i), Ingested: s.Now()}
		if err := emit(ctx, f); err != nil {
			return err
		}
	}
	return nil
}

// NewSynth fills the clock defaults.
func NewSynth(s Synth) *Synth {
	if s.Now == nil {
		s.Now = time.Now
	}
	if s.Sleep == nil {
		s.Sleep = sleepCtx
	}
	s.targets = detectable(s.Basis)
	return &s
}

// detectable lists the tags whose unit vector keeps at least half its length outside the PCA subspace, so an
// offset on them shows up in the residual (a tag the components explain well would hide most of an attack).
func detectable(b Basis) []int {
	var out []int
	best, bestRes := 0, -1.0
	for k := range b.Idx {
		var proj float64
		for _, c := range b.Comps {
			proj += c[k] * c[k]
		}
		res := 1 - proj
		if res >= 0.25 {
			out = append(out, k)
		}
		if res > bestRes {
			best, bestRes = k, res
		}
	}
	if len(out) == 0 {
		out = []int{best}
	}
	return out
}
