package api

import (
	"math"
	"net/http"
	"strconv"
	"strings"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/history"
	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/scorer"
)

// Limits of GET /plants/{id}/history. A chart is rarely wider than 2,000 pixels, nor readable with more tags.
const (
	minHistoryPoints     = 2 // one point cannot be both on the grid and steady while the range slides
	maxHistoryPoints     = 2000
	defaultHistoryPoints = 600
	maxHistoryTags       = 16
	defaultHistoryMS     = 600_000
)

// Readings encodes one value per step, null where there was none (JSON has no NaN).
type Readings []float32

// MarshalJSON writes the shortest decimal that reads back as the same float32.
func (r Readings) MarshalJSON() ([]byte, error) {
	b := make([]byte, 0, 2+8*len(r))
	b = append(b, '[')
	for i, v := range r {
		if i > 0 {
			b = append(b, ',')
		}
		if f := float64(v); math.IsNaN(f) || math.IsInf(f, 0) {
			b = append(b, "null"...)
		} else {
			b = strconv.AppendFloat(b, f, 'g', -1, 32)
		}
	}
	return append(b, ']'), nil
}

// Extremes is one line on the chart: its lowest and highest reading in each step.
type Extremes struct {
	Min Readings `json:"min"`
	Max Readings `json:"max"`
}

// TagHistory is one tag's readings.
type TagHistory struct {
	Tag string `json:"tag"`
	Extremes
}

// HistoryView is GET /plants/{id}/history. Point i covers the step_s seconds from start_ts_ms + i*step_s.
type HistoryView struct {
	Plant    string       `json:"plant"`
	OldestTS *int64       `json:"oldest_ts_ms"` // first second held; null, like newest, when nothing is
	NewestTS *int64       `json:"newest_ts_ms"`
	StartTS  *int64       `json:"start_ts_ms"` // null when nothing is held in the range
	StepS    int64        `json:"step_s"`
	Line     float64      `json:"line"`
	Score    Extremes     `json:"score"`
	Tags     []TagHistory `json:"tags"`
}

// history serves a plant's recent readings for charts: read-only, from memory, reduced to a bounded number of
// points (ADR 0024).
func (s *Server) history(w http.ResponseWriter, r *http.Request) {
	id := r.PathValue("id")
	m, ok := s.Models[id]
	if !ok {
		problem(w, r, http.StatusNotFound, "plant_not_found", "no plant has this id; see GET /plants")
		return
	}
	names, cols, bad, ok := tagColumns(m.Tags, r.URL.Query().Get("tags"))
	if !ok {
		problem(w, r, http.StatusBadRequest, "unknown_tag", "no input tag is named "+strconv.Quote(bad)+
			"; see GET /plants/{id}/tags")
		return
	}
	if len(names) > maxHistoryTags {
		problem(w, r, http.StatusBadRequest, "too_many_tags", "at most "+strconv.Itoa(maxHistoryTags)+" tags per request")
		return
	}
	points, ok := intParam(r, "max_points", minHistoryPoints, maxHistoryPoints)
	if !ok {
		problem(w, r, http.StatusBadRequest, "invalid_max_points",
			"max_points must be an integer in "+strconv.Itoa(minHistoryPoints)+".."+strconv.Itoa(maxHistoryPoints))
		return
	}
	if points == 0 {
		points = defaultHistoryPoints
	}
	win := s.Pipeline.History(id)
	from, to, ok := historyRange(r, win.Newest())
	if !ok {
		problem(w, r, http.StatusBadRequest, "invalid_time",
			"from_ts_ms and to_ts_ms must be UTC epoch milliseconds, from_ts_ms not after to_ts_ms")
		return
	}
	view := HistoryView{Plant: id, StepS: 1, Line: m.Line, Tags: make([]TagHistory, len(names)),
		Score: Extremes{Min: Readings{}, Max: Readings{}}}
	for i, name := range names {
		view.Tags[i] = TagHistory{Tag: name, Extremes: Extremes{Min: Readings{}, Max: Readings{}}}
	}
	res := win.Read(history.Query{From: from, To: to, Tags: cols, MaxPoints: int(points)})
	if res.Newest > 0 {
		view.OldestTS, view.NewestTS = &res.Oldest, &res.Newest
	}
	if len(res.Score.Min) > 0 {
		view.StartTS, view.StepS = &res.StartTS, res.StepS
		view.Score = Extremes{Min: res.Score.Min, Max: res.Score.Max}
		for i, e := range res.Tags {
			view.Tags[i].Extremes = Extremes{Min: e.Min, Max: e.Max}
		}
	}
	writeJSON(w, http.StatusOK, view)
}

// tagColumns finds each comma-separated tag's position in the frame; bad is the first name that is not a tag
// (an empty one too: a stray comma must not silently drop the rest).
func tagColumns(tags []scorer.Normal, param string) (names []string, cols []int, bad string, ok bool) {
	if param == "" {
		return nil, nil, "", true
	}
	at := make(map[string]int, len(tags))
	for i, t := range tags {
		at[t.Tag] = i
	}
	for name := range strings.SplitSeq(param, ",") {
		i, ok := at[name]
		if !ok {
			return nil, nil, name, false
		}
		names, cols = append(names, name), append(cols, i)
	}
	return names, cols, "", true
}

// historyRange reads the asked range. Without one it is the ten minutes up to the newest reading.
func historyRange(r *http.Request, newest int64) (from, to int64, ok bool) {
	from, ok1 := intParam(r, "from_ts_ms", 0, 1<<53)
	to, ok2 := intParam(r, "to_ts_ms", 0, 1<<53)
	if !r.URL.Query().Has("to_ts_ms") {
		to = max(newest, from)
	}
	if !r.URL.Query().Has("from_ts_ms") {
		from = max(to-defaultHistoryMS+1000, 0)
	}
	return from, to, ok1 && ok2 && from <= to
}
