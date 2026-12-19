package store

import (
	"context"
	"encoding/json"
	"errors"
	"path/filepath"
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
	return incident.Event{
		Schema: incident.AlertSchema, IncidentID: id, Kind: kind, Plant: "p1", TS: ts, StartTS: 1000,
		Severity: incident.High, Peak: 3, Line: 1,
	}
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
	if _, _, err := s.Acknowledge(ctx, "nope", "op", "", ""); !errors.Is(err, ErrNotFound) {
		t.Fatalf("ack of unknown incident: %v", err)
	}
	a, created, err := s.Acknowledge(ctx, "i1", "dana", "looking", "real")
	if err != nil || !created {
		t.Fatalf("ack: %v %v", created, err)
	}
	b, created, err := s.Acknowledge(ctx, "i1", "sam", "", "false_alarm")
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
		got, err := s.List(ctx, Filter{Status: status})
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
	due, err := s.DueDeliveries(ctx, 10)
	if err != nil || len(due) != 1 || due[0].IdempotencyKey != "i1:opened:2000:pager" {
		t.Fatalf("due %+v %v", due, err)
	}
	if err := s.MarkRetry(ctx, due[0].ID, s.now().Add(time.Minute), false, "503"); err != nil {
		t.Fatal(err)
	}
	if due, _ := s.DueDeliveries(ctx, 10); len(due) != 0 {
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
