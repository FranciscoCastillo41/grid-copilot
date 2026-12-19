package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

// TestParityCommand runs `alerts parity` on the fixture: the same check the Mac runs on full HAI files.
func TestParityCommand(t *testing.T) {
	abs := func(p string) string { a, _ := filepath.Abs(p); return a }
	pin := func(p string) map[string]string {
		b, err := os.ReadFile(p)
		if err != nil {
			t.Fatal(err)
		}
		s := sha256.Sum256(b)
		return map[string]string{"path": abs(p), "sha256": hex.EncodeToString(s[:])}
	}
	cfg := map[string]any{
		"dataset_version": "21.03", "artifact": pin(golden + "pca_scorer.json"),
		"frozen": pin(golden + "frozen_params.json"), "store_path": filepath.Join(t.TempDir(), "x.db"),
		"plants": []map[string]any{{"id": "test1", "source": map[string]any{
			"kind": "parquet", "split_dir": abs("../../../../contracts/fixtures/sensor_frame/21.03/test1")}}},
	}
	b, _ := json.Marshal(cfg)
	path := filepath.Join(t.TempDir(), "c.json")
	if err := os.WriteFile(path, b, 0o600); err != nil {
		t.Fatal(err)
	}
	ref := golden + "test1_reference.csv"
	if err := runParity([]string{"-config", path, "-plant", "test1", "-reference", ref, "-line", "2.9530205080727576", "-line", "200"}); err != nil {
		t.Fatal(err)
	}
	// A wrong line must fail: the check is not vacuous.
	if err := runParity([]string{"-config", path, "-plant", "test1", "-reference", ref, "-line", "2.95", "-line", "190"}); err == nil {
		t.Fatal("parity passed at the wrong line")
	}
}
