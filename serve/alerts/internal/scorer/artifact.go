// Package scorer loads the frozen Phase 3 champion (pca_scorer.v1 + frozen params) and scores frames.
package scorer

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"strings"
)

// SchemaVersion is the contract this package consumes (contracts/pca_scorer).
const SchemaVersion = "pca_scorer.v1"

// ErrHashMismatch means a file on disk is not the one the config pins.
var ErrHashMismatch = errors.New("sha256 does not match the pinned value")

// Artifact is a pca_scorer.v1 file: everything needed to reproduce the Python PCA score.
type Artifact struct {
	SchemaVersion   string   `json:"schema_version"`
	ContractVersion string   `json:"contract_version"`
	Detector        string   `json:"detector"`
	InputTags       []string `json:"input_tags"`
	Tags            []string `json:"tags"`
	Normaliser      struct {
		Mean []float64 `json:"mean"`
		Std  []float64 `json:"std"`
	} `json:"normaliser"`
	PCA struct {
		Mean       []float64   `json:"mean"`
		Components [][]float64 `json:"components"`
	} `json:"pca"`
	ResidualScale []float64      `json:"residual_scale"`
	SmoothSeconds int            `json:"smooth_seconds"`
	Anchor        float64        `json:"anchor"`
	Provenance    map[string]any `json:"provenance"`

	// SHA256 of the file bytes, set by LoadArtifact.
	SHA256 string `json:"-"`
}

// readPinned reads a file and refuses it unless its sha256 equals want (hex). An empty want is refused too:
// the service never runs a model nobody pinned.
func readPinned(path, want string) ([]byte, string, error) {
	b, err := os.ReadFile(path) //nolint:gosec // the path comes from the operator's config
	if err != nil {
		return nil, "", fmt.Errorf("reading %s: %w", path, err)
	}
	sum := sha256.Sum256(b)
	got := hex.EncodeToString(sum[:])
	if want == "" || !strings.EqualFold(got, want) {
		return nil, got, fmt.Errorf("%s: got %s, config pins %q: %w", path, got, want, ErrHashMismatch)
	}
	return b, got, nil
}

// LoadArtifact reads, pins and validates a pca_scorer.v1 file.
func LoadArtifact(path, wantSHA256 string) (*Artifact, error) {
	b, sum, err := readPinned(path, wantSHA256)
	if err != nil {
		return nil, err
	}
	var a Artifact
	dec := json.NewDecoder(strings.NewReader(string(b)))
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

func (a *Artifact) validate() error {
	if a.SchemaVersion != SchemaVersion {
		return fmt.Errorf("schema_version %q, want %q", a.SchemaVersion, SchemaVersion)
	}
	if !strings.HasPrefix(a.ContractVersion, "1.") {
		return fmt.Errorf("contract_version %q: this build reads 1.x", a.ContractVersion)
	}
	if a.Detector != "pca" {
		return fmt.Errorf("detector %q, want pca", a.Detector)
	}
	n := len(a.Tags)
	if n == 0 {
		return errors.New("no tags")
	}
	input := make(map[string]bool, len(a.InputTags))
	for _, t := range a.InputTags {
		input[t] = true
	}
	for _, t := range a.Tags {
		if !input[t] {
			return fmt.Errorf("tag %q is not an input tag", t)
		}
	}
	for name, v := range map[string][]float64{
		"normaliser.mean": a.Normaliser.Mean, "normaliser.std": a.Normaliser.Std,
		"pca.mean": a.PCA.Mean, "residual_scale": a.ResidualScale,
	} {
		if len(v) != n {
			return fmt.Errorf("%s has %d values for %d tags", name, len(v), n)
		}
		if err := finite(name, v); err != nil {
			return err
		}
	}
	for i := range n {
		if a.Normaliser.Std[i] <= 0 || a.ResidualScale[i] <= 0 {
			return fmt.Errorf("tag %q: std and residual_scale must be > 0", a.Tags[i])
		}
	}
	if len(a.PCA.Components) == 0 {
		return errors.New("no PCA components")
	}
	for j, c := range a.PCA.Components {
		if len(c) != n {
			return fmt.Errorf("component %d has %d values for %d tags", j, len(c), n)
		}
		if err := finite(fmt.Sprintf("component %d", j), c); err != nil {
			return err
		}
	}
	if a.SmoothSeconds < 1 {
		return fmt.Errorf("smooth_seconds %d < 1", a.SmoothSeconds)
	}
	if !(a.Anchor > 0) || math.IsInf(a.Anchor, 0) {
		return fmt.Errorf("anchor %v must be a positive finite number", a.Anchor)
	}
	return nil
}

func finite(name string, v []float64) error {
	for i, x := range v {
		if math.IsNaN(x) || math.IsInf(x, 0) {
			return fmt.Errorf("%s[%d] is not finite", name, i)
		}
	}
	return nil
}

// DatasetVersion is the HAI release the artifact was fitted on ("" if the producer did not record it).
func (a *Artifact) DatasetVersion() string {
	v, _ := a.Provenance["dataset_version"].(string)
	return v
}
