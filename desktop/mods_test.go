package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestOtherMods(t *testing.T) {
	d := t.TempDir()
	mk := func(p string) {
		os.MkdirAll(filepath.Dir(filepath.Join(d, p)), 0o755)
		os.WriteFile(filepath.Join(d, p), []byte("x"), 0o644)
	}
	mk(cameraModName + "/GCCAMERAGLOBALS.GLOBAL.MBIN")
	mk(quietModName + "/quietparts.json")
	mk("FarCamera/GCDATA/GCCAMERAGLOBALS.GLOBAL.MBIN")
	mk("FarCamera/readme.txt")
	mk("betterclouds/a.mbin")
	mk("loose.mbin")
	got := otherMods(d)
	if len(got) != 3 || got[0].Name != "betterclouds" || got[1].Name != "FarCamera" || !got[1].Camera || got[1].Files != 2 || got[0].Camera || got[2].Name != "loose.mbin" {
		t.Fatalf("got %+v", got)
	}
	if len(otherMods(filepath.Join(d, "none"))) != 0 {
		t.Fatal("a missing folder should list nothing")
	}
}
