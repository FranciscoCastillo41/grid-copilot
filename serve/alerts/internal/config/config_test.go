package config

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func write(t *testing.T, body string) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "c.json")
	if err := os.WriteFile(p, []byte(body), 0o600); err != nil {
		t.Fatal(err)
	}
	return p
}

const valid = `{"dataset_version":"21.03","artifact":{"path":"a","sha256":"x"},"frozen":{"path":"f","sha256":"y"},
"store_path":"s.db","plants":[{"id":"p1","source":{"kind":"synth"}}],
"routes":[{"name":"pager","url":"http://x","severities":["high"],"timeout":"3s"}]}`

func TestLoadDefaultsAndExample(t *testing.T) {
	c, err := Load(write(t, valid))
	if err != nil {
		t.Fatal(err)
	}
	if c.Overflow != "block" || c.Engine.OpenAfterS != 5 || time.Duration(c.Routes[0].Timeout) != 3*time.Second {
		t.Fatalf("defaults: %+v", c)
	}
	if p := c.Engine.Params(2); p.Line != 2 || p.ClearAfterS != 120 {
		t.Fatalf("params %+v", p)
	}
	c.Engine.Parity = true
	if p := c.Engine.Params(2); p.ClearAfterS != 1 || p.OpenAfterS != 1 {
		t.Fatalf("parity params %+v", p)
	}
	if _, err := Load("../../configs/fixture.json"); err != nil {
		t.Fatalf("committed example config: %v", err)
	}
}

func TestLoadRefuses(t *testing.T) {
	cases := map[string]string{
		"unknown field":    strings.Replace(valid, `"store_path"`, `"surprise":1,"store_path"`, 1),
		"no pin":           strings.Replace(valid, `"sha256":"x"`, `"sha256":""`, 1),
		"bad overflow":     strings.Replace(valid, `"store_path"`, `"overflow":"drop","store_path"`, 1),
		"bad source":       strings.Replace(valid, `"kind":"synth"`, `"kind":"opcua"`, 1),
		"parquet no split": strings.Replace(valid, `"kind":"synth"`, `"kind":"parquet"`, 1),
		"bad duration":     strings.Replace(valid, `"3s"`, `"soon"`, 1),
		"route no timeout": strings.Replace(valid, `,"timeout":"3s"`, ``, 1),
		"duplicate plant":  strings.Replace(valid, `[{"id":"p1","source":{"kind":"synth"}}]`, `[{"id":"p1","source":{"kind":"synth"}},{"id":"p1","source":{"kind":"synth"}}]`, 1),
	}
	for name, body := range cases {
		if _, err := Load(write(t, body)); err == nil {
			t.Errorf("%s: accepted", name)
		}
	}
}
