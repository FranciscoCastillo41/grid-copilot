// Package frame holds the unit that flows through the pipeline: one second of one plant's sensors.
package frame

import "time"

// StepMS is the HAI sampling period. A step of anything else between two frames is a stream gap.
const StepMS = 1000

// Frame is one row of sensor_frame.v1: a timestamp and every input tag, in the scorer's input order.
// NaN marks a missing value (no score is produced for that second).
type Frame struct {
	Plant  string
	TS     int64 // UTC milliseconds, the sensor's own time
	Values []float64
	// Ingested is the wall-clock time the frame entered the service. Used only for latency metrics; it never
	// influences scores or incidents, so replays stay deterministic.
	Ingested time.Time
}
