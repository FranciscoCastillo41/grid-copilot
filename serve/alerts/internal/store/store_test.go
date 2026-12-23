package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/franciscocastillo41/grid-copilot/serve/alerts/internal/incident"
)

func open(t *testing.T) *Store {
	t.Helper()
	clock := time.UnixMilli(1_700_000_000_000)
	s, err := Open(context.Background(), filepath.Join(t.TempDir(), "a.db"), func() time.Time { return clock })
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = s.Close() })
	return s
}

func ev(id string, kind incident.Kind, ts int64) incident.Event {
	e := incident.Event{
		Schema: incident.AlertSchema, IncidentID: id, Kind: kind, Plant: "p1", TS: ts, StartTS: 1000,
		Severity: incident.High, Peak: 3, Line: 1,
	}
	if kind == incident.Cleared {
		e.EndTS, e.Reason = ts-1000, incident.ReasonBelowLine
	}
	return e
}

func allRoutes(incident.Event) []string { return []string{"pager"} }

func TestApplyIsIdempotent(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	c := []Commit{{
		Events:     []incident.Event{ev("i1", incident.Opened, 2000)},
		Checkpoint: &Checkpoint{Plant: "p1", LastTS: 2000, State: json.RawMessage(`{"x":1}`)},
	}}
	first, err := s.Apply(ctx, c, allRoutes)
	if err != nil || len(first) != 1 {
		t.Fatalf("first apply: %v %v", first, err)
	}
	again, err := s.Apply(ctx, c, allRoutes) // the replay after a crash
	if err != nil || len(again) != 0 {
		t.Fatalf("replayed apply wrote %v (%v)", again, err)
	}
	counts, err := s.OutboxCounts(ctx)
	if err != nil || counts["pending"] != 1 {
		t.Fatalf("outbox %v %v", counts, err)
	}
	cp, ok, err := s.LoadCheckpoint(ctx, "p1")
	if err != nil || !ok || cp.LastTS != 2000 || string(cp.State) != `{"x":1}` {
		t.Fatalf("checkpoint %+v %v %v", cp, ok, err)
	}
}

func TestCheckpointNeverMovesBack(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	for _, ts := range []int64{5000, 3000} {
		if _, err := s.Apply(ctx, []Commit{{Checkpoint: &Checkpoint{Plant: "p1", LastTS: ts, State: json.RawMessage(`{}`)}}}, nil); err != nil {
			t.Fatal(err)
		}
	}
	cp, _, _ := s.LoadCheckpoint(ctx, "p1")
	if cp.LastTS != 5000 {
		t.Fatalf("checkpoint moved back to %d", cp.LastTS)
	}
}

func TestLogIsAppendOnly(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Opened, 2000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	if _, err := s.db.ExecContext(ctx, `UPDATE incident_events SET plant = 'x'`); err == nil {
		t.Fatal("update allowed")
	}
	if _, err := s.db.ExecContext(ctx, `DELETE FROM incident_events`); err == nil {
		t.Fatal("delete allowed")
	}
}

func TestAcknowledgeOnceAndFold(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Opened, 2000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.Record(ctx, "nope", Action{Kind: incident.Acknowledged, Operator: "op", Note: "", Verdict: ""}); !errors.Is(err, ErrNotFound) {
		t.Fatalf("ack of unknown incident: %v", err)
	}
	a, created, err := s.Record(ctx, "i1", Action{Kind: incident.Acknowledged, Operator: "dana", Note: "looking", Verdict: "real"})
	if err != nil || !created {
		t.Fatalf("ack: %v %v", created, err)
	}
	b, created, err := s.Record(ctx, "i1", Action{Kind: incident.Acknowledged, Operator: "sam", Note: "", Verdict: "false_alarm"})
	if err != nil || created || b.Seq != a.Seq || b.Event.Operator != "dana" {
		t.Fatalf("second ack: %+v %v %v", b, created, err)
	}
	inc, err := s.Get(ctx, "i1")
	if err != nil || inc.Status != StatusAcknowledged || inc.AckedBy != "dana" || len(inc.Events) != 2 {
		t.Fatalf("get: %+v %v", inc, err)
	}
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Cleared, 9000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	for status, want := range map[string]int{"": 1, StatusCleared: 1, StatusOpen: 0, StatusAcknowledged: 0} {
		got, _, err := s.List(ctx, Filter{Status: status})
		if err != nil || len(got) != want {
			t.Errorf("list status=%q: %d (%v), want %d", status, len(got), err, want)
		}
	}
	since, err := s.EventsSince(ctx, a.Seq, 10)
	if err != nil || len(since) != 1 || since[0].Event.Kind != incident.Cleared {
		t.Fatalf("since: %+v %v", since, err)
	}
}

func TestOutboxRetryAndDeliver(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Opened, 2000)}}}, allRoutes); err != nil {
		t.Fatal(err)
	}
	due, err := s.DueDeliveries(ctx, "", 10)
	if err != nil || len(due) != 1 || due[0].IdempotencyKey != "i1:opened:2000:pager" {
		t.Fatalf("due %+v %v", due, err)
	}
	if err := s.MarkRetry(ctx, due[0].ID, s.now().Add(time.Minute), false, "503"); err != nil {
		t.Fatal(err)
	}
	if due, _ := s.DueDeliveries(ctx, "pager", 10); len(due) != 0 {
		t.Fatalf("retry not deferred: %+v", due)
	}
	if err := s.MarkDelivered(ctx, 1); err != nil {
		t.Fatal(err)
	}
	counts, _ := s.OutboxCounts(ctx)
	if counts["delivered"] != 1 {
		t.Fatalf("counts %v", counts)
	}
}

func TestListPagesFiltersAndReopen(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	var commits []Commit
	for i := range 7 {
		id := fmt.Sprintf("i%d", i)
		e := ev(id, incident.Opened, int64(10_000+i*1000))
		e.Severity = incident.Low
		if i%2 == 0 {
			e.Severity = incident.High
		}
		commits = append(commits, Commit{Events: []incident.Event{e}})
	}
	// i6 clears and re-opens: still open. i5 clears for good.
	commits = append(commits, Commit{Events: []incident.Event{
		ev("i6", incident.Cleared, 20_000), ev("i6", incident.Reopened, 21_000), ev("i5", incident.Cleared, 22_000),
	}})
	if _, err := s.Apply(ctx, commits, nil); err != nil {
		t.Fatal(err)
	}
	for i := range 3 { // acknowledge the three oldest: an open-status page must still be full
		if _, _, err := s.Record(ctx, fmt.Sprintf("i%d", i), Action{Kind: incident.Acknowledged, Operator: "op"}); err != nil {
			t.Fatal(err)
		}
	}
	var seen []string
	cursor := ""
	for {
		page, next, err := s.List(ctx, Filter{Limit: 2, Cursor: cursor})
		if err != nil {
			t.Fatal(err)
		}
		for _, inc := range page {
			seen = append(seen, inc.ID)
		}
		if next == "" {
			break
		}
		cursor = next
	}
	if fmt.Sprint(seen) != "[i6 i5 i4 i3 i2 i1 i0]" {
		t.Fatalf("pages: %v", seen)
	}
	open, _, err := s.List(ctx, Filter{Status: StatusOpen, Limit: 2})
	if err != nil || len(open) != 2 || open[0].ID != "i6" || open[0].Reopens != 1 || open[1].ID != "i4" {
		t.Fatalf("open page: %+v %v", open, err)
	}
	high, _, _ := s.List(ctx, Filter{Severity: incident.High, Status: StatusAcknowledged})
	if len(high) != 2 { // i0, i2
		t.Fatalf("high acknowledged: %d", len(high))
	}
	since, _, _ := s.List(ctx, Filter{OpenedSince: 14_000, OpenedUntil: 16_000})
	if len(since) != 2 {
		t.Fatalf("opened window: %d", len(since))
	}
	if _, _, err := s.List(ctx, Filter{Cursor: "!!"}); !errors.Is(err, ErrBadCursor) {
		t.Fatalf("bad cursor: %v", err)
	}
	inc, _ := s.Get(ctx, "i5")
	sum := inc.Summarise()
	if sum.Status != StatusCleared || sum.End == "" || sum.PeakOverLine != 3 || sum.Start != "1970-01-01T00:00:01Z" ||
		sum.End != "1970-01-01T00:00:21Z" || sum.DurationS != 20 || sum.EndReason != incident.ReasonBelowLine {
		t.Fatalf("summary %+v", sum)
	}
}

// TestReopenNeedsANewAck: an incident acknowledged as a false alarm that comes back within merge_gap_s is open
// again (listed under status=open, routed by default) and can be acknowledged again.
func TestReopenNeedsANewAck(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Opened, 2000)}}}, allRoutes); err != nil {
		t.Fatal(err)
	}
	if _, created, err := s.Record(ctx, "i1", Action{Kind: incident.Acknowledged, Operator: "op", Note: "", Verdict: "false_alarm"}); err != nil || !created {
		t.Fatalf("first ack: %v %v", created, err)
	}
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Cleared, 9000),
		ev("i1", incident.Reopened, 20000)}}}, allRoutes); err != nil {
		t.Fatal(err)
	}
	inc, err := s.Get(ctx, "i1")
	if err != nil {
		t.Fatal(err)
	}
	if inc.Status != StatusOpen || inc.Acked || inc.Verdict != "" || inc.LastTS != 20000 {
		t.Fatalf("reopened incident: %+v", inc)
	}
	page, _, err := s.List(ctx, Filter{Status: StatusOpen})
	if err != nil || len(page) != 1 {
		t.Fatalf("status=open: %v %v", page, err)
	}
	st, created, err := s.Record(ctx, "i1", Action{Kind: incident.Acknowledged, Operator: "op2", Note: "", Verdict: "real"})
	if err != nil || !created || st.Event.Verdict != "real" {
		t.Fatalf("second ack: %+v %v %v", st, created, err)
	}
	if _, created, _ := s.Record(ctx, "i1", Action{Kind: incident.Acknowledged, Operator: "op3", Note: "", Verdict: "unsure"}); created {
		t.Fatal("a repeat ack of the same episode wrote twice")
	}
	page, _, err = s.List(ctx, Filter{Status: StatusAcknowledged})
	if err != nil || len(page) != 1 || page[0].Verdict != "real" {
		t.Fatalf("status=acknowledged: %+v %v", page, err)
	}
}

// TestVerdictsResolveAndExplain: a verdict can be revised (the latest wins, every one stays in the log), a
// resolution closes the incident in every view, and explanations always append. Reopening starts over.
func TestVerdictsResolveAndExplain(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Opened, 2000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	record := func(a Action) (Stored, bool) {
		t.Helper()
		st, created, err := s.Record(ctx, "i1", a)
		if err != nil {
			t.Fatal(err)
		}
		return st, created
	}
	record(Action{Kind: incident.Acknowledged, Operator: "dana", Verdict: "unsure", Client: "console"})
	if _, created := record(Action{Kind: incident.Verdict, Operator: "dana", Verdict: "unsure"}); created {
		t.Fatal("a verdict equal to the current one was written again")
	}
	v, created := record(Action{Kind: incident.Verdict, Operator: "sam", Verdict: "false_alarm", Client: "console"})
	if !created || v.Event.Client != "console" || v.Event.TraceID != incident.TraceID("i1", incident.Verdict, v.Event.TS) {
		t.Fatalf("revised verdict: %+v %v", v, created)
	}
	x1, _ := record(Action{Kind: incident.Explained, Client: "copilot", Explanation: json.RawMessage(`{"schema":"explanation.v1"}`)})
	// A retried request (same JSON, other whitespace) returns the first one and writes nothing.
	if again, created := record(Action{Kind: incident.Explained, Client: "copilot",
		Explanation: json.RawMessage("{ \"schema\": \"explanation.v1\" }")}); created || again.Seq != x1.Seq {
		t.Fatalf("a repeated explanation wrote twice: %+v %v", again, created)
	}
	x2, created := record(Action{Kind: incident.Explained, Client: "copilot",
		Explanation: json.RawMessage(`{"schema":"explanation.v1","summary":"more evidence"}`)})
	if !created || x2.Event.TS <= x1.Event.TS {
		t.Fatalf("second explanation: %+v %v", x2, created)
	}
	inc, err := s.Get(ctx, "i1")
	if err != nil || inc.Status != StatusAcknowledged || inc.Verdict != "false_alarm" || inc.VerdictBy != "sam" ||
		inc.Explanations != 2 || inc.LastTS != 2000 {
		t.Fatalf("after verdicts: %+v %v", inc, err)
	}
	// A live alarm cannot be resolved: it would leave the open views while it may still escalate.
	if _, _, err := s.Record(ctx, "i1", Action{Kind: incident.Resolved, Operator: "sam"}); !errors.Is(err, ErrStillActive) {
		t.Fatalf("resolve while in alarm: %v", err)
	}
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Cleared, 9000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	r, created := record(Action{Kind: incident.Resolved, Operator: "sam", Note: "sensor recalibrated"})
	if !created {
		t.Fatal("resolve not written")
	}
	if again, created := record(Action{Kind: incident.Resolved, Operator: "kim"}); created || again.Seq != r.Seq {
		t.Fatal("a repeat resolve wrote twice")
	}
	if _, created := record(Action{Kind: incident.Acknowledged, Operator: "kim"}); created {
		t.Fatal("an ack after a resolve wrote; resolving already acknowledges")
	}
	inc, _ = s.Get(ctx, "i1")
	if sum := inc.Summarise(); sum.Status != StatusResolved || sum.End == "" || sum.DurationS != 7 {
		t.Fatalf("summary of a resolved incident lost its end: %+v", sum)
	}
	for status, want := range map[string]int{StatusResolved: 1, StatusOpen: 0, StatusAcknowledged: 0, StatusCleared: 0} {
		page, _, err := s.List(ctx, Filter{Status: status})
		if err != nil || len(page) != want {
			t.Fatalf("status=%s: %d incidents (%v)", status, len(page), err)
		}
	}
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Reopened, 20000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	inc, _ = s.Get(ctx, "i1")
	if inc.Status != StatusOpen || inc.Resolved || inc.Verdict != "" || inc.Explanations != 2 {
		t.Fatalf("reopened after resolve: %+v", inc)
	}
	if _, _, err := s.Record(ctx, "i1", Action{Kind: incident.Opened}); !errors.Is(err, ErrBadAction) {
		t.Fatalf("engine kind through the API: %v", err)
	}
}

func TestExplanationCap(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Opened, 2000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	explain := func(n int) error {
		_, _, err := s.Record(ctx, "i1", Action{Kind: incident.Explained,
			Explanation: json.RawMessage(fmt.Sprintf(`{"schema":"explanation.v1","n":%d}`, n))})
		return err
	}
	for n := range MaxExplanations {
		if err := explain(n); err != nil {
			t.Fatalf("explanation %d: %v", n, err)
		}
	}
	if err := explain(MaxExplanations); !errors.Is(err, ErrExplanationLimit) {
		t.Fatalf("explanation past the cap: %v", err)
	}
	// A repeat of one already stored is still answered, not refused.
	if _, created, err := s.Record(ctx, "i1", Action{Kind: incident.Explained,
		Explanation: json.RawMessage(`{"schema":"explanation.v1","n":0}`)}); err != nil || created {
		t.Fatalf("repeat at the cap: %v %v", created, err)
	}
	// A reopened incident is a new episode with its own allowance.
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Cleared, 9000),
		ev("i1", incident.Reopened, 20000)}}}, nil); err != nil {
		t.Fatal(err)
	}
	if err := explain(MaxExplanations); err != nil {
		t.Fatalf("explanation after reopen: %v", err)
	}
}

// TestV10EventsReadBackAsV11: an event written before 1.1 (no trace_id, tag z-scores only) leaves the log,
// the stream and the outbox with a derived trace_id and without made-up tag readings.
func TestV10EventsReadBackAsV11(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	const v10 = `{"schema":"alert.v1","incident_id":"i1","kind":"opened","plant":"p1","ts_ms":2000,` +
		`"start_ts_ms":1000,"severity":"low","score":1.5,"peak_score":1.5,"line":1,` +
		`"evidence":{"top_tags":[{"tag":"P1_FT03","z":7.5}]},"model":{"artifact_sha256":"","params_sha256":"",` +
		`"frozen_run_id":"","dataset_version":"21.03","k":1,"anchor":1}}`
	if _, err := s.db.ExecContext(ctx, `INSERT INTO incident_events (incident_id, kind, plant, ts_ms, payload,
		recorded_at_ms) VALUES ('i1', 'opened', 'p1', 2000, ?, 2000)`, v10); err != nil {
		t.Fatal(err)
	}
	if _, err := s.db.ExecContext(ctx, `INSERT INTO outbox (event_seq, route, idempotency_key, next_at_ms)
		VALUES (1, 'pager', 'k1', 0)`); err != nil {
		t.Fatal(err)
	}
	want := incident.TraceID("i1", incident.Opened, 2000)
	check := func(where string, e incident.Event) {
		t.Helper()
		b, err := json.Marshal(e)
		if err != nil {
			t.Fatal(err)
		}
		if e.TraceID != want || strings.Contains(string(b), `"value"`) || strings.Contains(string(b), "normal_") {
			t.Fatalf("%s: %s", where, b)
		}
	}
	inc, err := s.Get(ctx, "i1")
	if err != nil {
		t.Fatal(err)
	}
	check("log", inc.Events[0].Event)
	if inc.TraceID != want {
		t.Fatalf("incident trace id %q", inc.TraceID)
	}
	since, err := s.EventsSince(ctx, 0, 10)
	if err != nil || len(since) != 1 {
		t.Fatalf("stream: %v %v", since, err)
	}
	check("stream", since[0].Event)
	due, err := s.DueDeliveries(ctx, "", 10)
	if err != nil || len(due) != 1 {
		t.Fatalf("outbox: %v %v", due, err)
	}
	check("outbox", due[0].Event)
}

// TestListFilters: the lists an operator works from hold exactly the incidents they name.
func TestListFilters(t *testing.T) {
	ctx := context.Background()
	s := open(t)
	low := func(id string, kind incident.Kind, ts int64) incident.Event {
		e := ev(id, kind, ts)
		e.Severity = incident.Low
		return e
	}
	apply := func(evs ...incident.Event) {
		if _, err := s.Apply(ctx, []Commit{{Events: evs}}, nil); err != nil {
			t.Fatal(err)
		}
	}
	record := func(id string, kind incident.Kind, operator string) {
		if _, _, err := s.Record(ctx, id, Action{Kind: kind, Operator: operator}); err != nil {
			t.Fatal(err)
		}
	}
	apply(ev("back", incident.Opened, 1000), ev("back", incident.Cleared, 2000))
	record("back", incident.Resolved, "dana")
	apply(ev("back", incident.Reopened, 3000))
	apply(low("quiet", incident.Opened, 4000))
	apply(low("worse", incident.Opened, 5000), ev("worse", incident.Escalated, 6000))
	apply(ev("done", incident.Opened, 7000))
	record("done", incident.Acknowledged, "dana")
	apply(ev("done", incident.Cleared, 8000))
	record("done", incident.Resolved, "sam")

	for _, c := range []struct {
		name string
		f    Filter
		want string // newest first
	}{
		{"a resolved incident that came back is open again", Filter{Status: StatusOpen}, "worse quiet back"},
		{"and no longer resolved", Filter{Status: StatusResolved}, "done"},
		{"an escalated incident is high", Filter{Severity: incident.High}, "done worse back"},
		{"and not low", Filter{Severity: incident.Low}, "quiet"},
	} {
		incs, _, err := s.List(ctx, c.f)
		if err != nil {
			t.Fatal(err)
		}
		ids := make([]string, len(incs))
		for i, inc := range incs {
			ids[i] = inc.ID
		}
		if got := strings.Join(ids, " "); got != c.want {
			t.Errorf("%s: got %q, want %q", c.name, got, c.want)
		}
	}
	if _, next, err := s.List(ctx, Filter{Limit: 4}); err != nil || next != "" {
		t.Errorf("a full last page has cursor %q, err %v", next, err)
	}
	if inc, err := s.Get(ctx, "done"); err != nil || inc.AckedBy != "dana" {
		t.Errorf("acknowledged by %q after sam resolved it, err %v", inc.AckedBy, err)
	}
}

// TestReadersDoNotHoldUpCommits: with every read connection busy, an alarm still commits at once.
func TestReadersDoNotHoldUpCommits(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	s := open(t)
	for range s.db.Stats().MaxOpenConnections {
		c, err := s.db.Conn(ctx)
		if err != nil {
			t.Fatal(err)
		}
		defer func() { _ = c.Close() }()
	}
	if _, err := s.Apply(ctx, []Commit{{Events: []incident.Event{ev("i1", incident.Opened, 2000)}}}, allRoutes); err != nil {
		t.Fatal(err)
	}
	if err := s.MarkDelivered(ctx, 1); err != nil {
		t.Fatal(err)
	}
}

// TestListsReadOnlyIndexes: the console asks for these lists on every load, over a log that only grows, so finding
// a page must neither sort the log nor read its events.
func TestListsReadOnlyIndexes(t *testing.T) {
	s := open(t)
	for _, status := range []string{"", StatusOpen, StatusAcknowledged, StatusCleared, StatusResolved} {
		q, args, err := listQuery(Filter{Status: status, Limit: 50})
		if err != nil {
			t.Fatal(err)
		}
		rows, err := s.db.QueryContext(context.Background(), "EXPLAIN QUERY PLAN "+q, args...)
		if err != nil {
			t.Fatal(err)
		}
		for rows.Next() {
			var id, parent, unused int
			var step string
			if err := rows.Scan(&id, &parent, &unused, &step); err != nil {
				t.Fatal(err)
			}
			if strings.Contains(step, "TEMP B-TREE") || strings.Contains(step, " INDEX ") && !strings.Contains(step, "COVERING INDEX") {
				t.Errorf("status %q: %s", status, step)
			}
		}
		_ = rows.Close()
		if err := rows.Err(); err != nil {
			t.Fatal(err)
		}
	}
}
