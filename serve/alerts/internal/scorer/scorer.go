package scorer

import "encoding/json"

// Detector is a pinned, read-only model, safe to share between plants.
type Detector interface {
	// InputTags is the frame layout the model expects.
	InputTags() []string
	// Normals is each input tag's training mean and standard deviation, in frame order.
	Normals() []Normal
	// NewStream starts scoring one plant. A stream is not safe for concurrent use.
	NewStream() Stream
}

// Stream scores one plant second by second. It remembers what the model needs from earlier seconds.
type Stream interface {
	// Push scores the next second. top is how many tags to name as evidence (0: none).
	Push(values []float64, top int) Result
	// Reset forgets earlier seconds; call it at every gap in the stream.
	Reset()
	// State and Restore checkpoint what the stream remembers.
	State() (json.RawMessage, error)
	Restore(json.RawMessage) error
}

// Result is one scored second.
type Result struct {
	Score  float64 // smoothed, NaN when the model has no score for this second
	Top    []Contribution
	Checks []CheckResult // control checks only
}

// Normal is one input tag and, when the model uses it, its training mean and standard deviation.
type Normal struct {
	Tag  string
	Used bool
	Mean float64
	Std  float64
}
