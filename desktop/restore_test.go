package main

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestListSlotBackups(t *testing.T) {
	root := t.TempDir()
	mk := func(folder, name, body string, saved time.Time) {
		d := filepath.Join(root, folder)
		os.MkdirAll(d, 0o755)
		for _, n := range []string{name, "mf_" + name} {
			p := filepath.Join(d, n)
			os.WriteFile(p, []byte(body), 0o644)
			os.Chtimes(p, saved, saved)
		}
	}
	t0 := time.Now().Add(-time.Hour)
	mk("20261229-100000_save3", "save3.hg", "AAAA", t0)
	mk("20261229-100001_save4", "save4.hg", "AAAA", t0.Add(time.Second)) // same save, twin of one write
	mk("20261229-110000_save3", "save3.hg", "BBBBBB", t0.Add(time.Minute))
	mk("20261229-110000-2_save4", "save4.hg", "CCCCCC", t0.Add(30*time.Second)) // a different autosave
	mk("20261229-120000_save5", "save5.hg", "DDDD", t0)                        // another slot
	os.MkdirAll(filepath.Join(root, "not a backup"), 0o755)
	got := listSlotBackups(root, 2)
	if len(got) != 3 {
		t.Fatalf("want 3 backups of slot 2, got %d: %+v", len(got), got)
	}
	if got[0].Folder != "20261229-110000_save3" || got[1].Folder != "20261229-110000-2_save4" {
		t.Errorf("not newest first: %+v", got)
	}
	if got[2].Folder != "20261229-100001_save4" {
		t.Errorf("the twin copy should leave only the newer one: %+v", got[2])
	}
	if got[0].Meta == "" || got[0].Replaced == 0 {
		t.Errorf("meta or stamp missing: %+v", got[0])
	}
	if saveNum("save.hg") != 1 || saveNum("mf_save12.hg") != 12 || slotPair(1) != 1 || slotPair(2) != 1 || slotPair(4) != 2 || saveNum("x.hg") != 0 {
		t.Error("slot numbers")
	}
}
